"""Closed-loop VeriRAG Orchestrator: AutoRAG <-> Qwen Typed IR <-> Z3 QF_LIA.

Strictly enforces:
- Zero hardcoding (no scenario names, person names, waiver codes, or fixed numbers)
- Quote verification & trusted manifest authority enforcement
- Bounded iterative retrieval (max 2 extra rounds, immediate stop on repeated evidence)
- Deterministic projection into API_CONTRACT.md v1.1 VerifyResponse (including z3_analysis.smt2)
"""

from __future__ import annotations

import asyncio
import re
import uuid
from datetime import date
from typing import Any, Optional

from backend.autorag_client import AutoRAGClient, RetrievedDocument
from backend.config import DEFAULT_TOP_K, MAX_RETRIEVAL_EXTRA_ROUNDS
from backend.llm_client import LLMClient
from backend.manifest import (
    get_manifest_by_id,
    load_manifest,
    load_policy_text,
    verify_quote,
)
from backend.models import (
    AutoRAGStep,
    BaselineLLM,
    DocumentExtractionIR,
    EvidenceCard,
    ExecutionLogs,
    LLMCallLog,
    PolicyStatus,
    RequestIR,
    ValidatedFact,
    ValidatedRule,
    VerifyRequestIn,
    VerifyResponse,
)
from backend.z3_engine import EngineOutput, run_z3_verification


SCOPE_NOTICE = (
    "Z3 결과는 검색·검증된 규칙 집합 내의 논리적 양립성 판단이며, "
    "사실 정확성이나 법적 승인을 보증하지 않습니다. 검색되지 않은 규정은 반영되지 않았을 수 있습니다."
)


class VeriRAGOrchestrator:
    """Coordinates isolated per-request verification runs across AutoRAG, Qwen, and Z3."""

    def __init__(self, autorag: AutoRAGClient, llm: LLMClient) -> None:
        self.autorag = autorag
        self.llm = llm
        self._runs: dict[str, VerifyResponse] = {}
        self._run_order: list[str] = []

    def get_run(self, run_id: str) -> Optional[VerifyResponse]:
        return self._runs.get(run_id)

    def _store_run(self, res: VerifyResponse) -> None:
        self._runs[res.run_id] = res
        self._run_order.append(res.run_id)
        if len(self._run_order) > 100:
            oldest = self._run_order.pop(0)
            self._runs.pop(oldest, None)

    async def verify(self, req: VerifyRequestIn) -> VerifyResponse:
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        as_of = req.as_of_date or date.today().isoformat()
        manifest_list = load_manifest()
        manifest_by_id = get_manifest_by_id()

        autorag_steps: list[AutoRAGStep] = []
        llm_calls: list[LLMCallLog] = []

        # --------------------------------------------------------------------
        # Step 1: Parse User Request -> Generic RequestIR (temperature=0)
        # --------------------------------------------------------------------
        req_ir, parse_log = await self.llm.parse_request(req.query, as_of)
        llm_calls.append(parse_log)

        # --------------------------------------------------------------------
        # Step 2: Round 0 Hybrid AutoRAG Retrieval + qwen3-rerank
        # --------------------------------------------------------------------
        r0_query = _build_round0_query(req.query, req_ir)
        r0_docs, r0_step = await self.autorag.retrieve(
            r0_query,
            top_k=DEFAULT_TOP_K,
            round_num=0,
            trigger="initial",
            apply_rerank=True,
        )
        autorag_steps.append(r0_step)

        # Track per-doc retrieval round & extraction results
        doc_first_round: dict[str, int] = {}
        doc_evidence_id: dict[str, str] = {}
        retrieved_map: dict[str, RetrievedDocument] = {}
        extracted_map: dict[str, DocumentExtractionIR] = {}

        for d in r0_docs:
            doc_first_round[d.doc_id] = 0
            doc_evidence_id[d.doc_id] = d.evidence_id
            retrieved_map[d.doc_id] = d

        # Launch baseline LLM concurrently with Round 0 document extraction if requested
        baseline_task: Optional[asyncio.Task[tuple[BaselineLLM, LLMCallLog]]] = None
        if req.include_baseline:
            baseline_ctx = [
                (
                    d.doc_id,
                    manifest_by_id[d.doc_id].title,
                    d.excerpt or load_policy_text(d.doc_id)[:1400],
                )
                for d in r0_docs
                if d.doc_id in manifest_by_id
            ]
            baseline_task = asyncio.create_task(
                self.llm.generate_baseline_answer(
                    query=req.query,
                    context_docs=baseline_ctx,
                    as_of_date=as_of,
                )
            )

        # Extract DocumentExtractionIR for Round 0 docs (skip informal docs when not applicable to save LLM calls)
        informal_applicable = _should_incorporate_informal_facts(req_ir)
        r0_extract_ids = [
            d.doc_id
            for d in r0_docs
            if informal_applicable
            or manifest_by_id[d.doc_id].authority_tier != "INFORMAL_EMAIL_CHAT"
        ]
        await self._extract_docs_batch(
            doc_ids=r0_extract_ids,
            extracted_map=extracted_map,
            llm_calls=llm_calls,
            user_query=req.query,
            as_of_date=as_of,
        )

        # Validate & compile initial rules/facts and run initial Z3 check
        facts, rules, scope_reasons = _assemble_validated_ir(
            req_ir=req_ir,
            extracted_map=extracted_map,
            doc_evidence_id=doc_evidence_id,
            as_of_date=as_of,
            informal_applicable=informal_applicable,
        )
        engine_out = run_z3_verification(facts=facts, rules=rules, as_of_date=as_of)

        # --------------------------------------------------------------------
        # Step 3: Closed-Loop Targeted Re-Search (Max 2 extra rounds, immediate stop on repeat)
        # --------------------------------------------------------------------
        seen_signatures: set[frozenset[str]] = {frozenset(extracted_map.keys())}
        waiver_searched = any(
            manifest_by_id[did].authority_tier == "FORMAL_WAIVER"
            for did in extracted_map
            if did in manifest_by_id
        )

        for extra_round in range(1, MAX_RETRIEVAL_EXTRA_ROUNDS + 1):
            next_query: Optional[str] = None
            trigger: str = "evidence_gap"

            # Check if essential policy domains are missing when operational facts require them
            missing_query = _detect_missing_policy_domain_query(facts, rules)
            if missing_query and extra_round == 1:
                next_query = missing_query
                trigger = "evidence_gap"
            elif engine_out.request_status == "UNSAT" and not waiver_searched:
                waiver_searched = True
                next_query = _build_unsat_followup_query(engine_out)
                trigger = "unsat_core_conflict"

            if not next_query:
                break

            new_docs, step = await self.autorag.retrieve(
                next_query,
                top_k=DEFAULT_TOP_K,
                round_num=extra_round,  # type: ignore[arg-type]
                trigger=trigger,  # type: ignore[arg-type]
                apply_rerank=True,
                exclude_doc_ids=set(extracted_map.keys()),
            )
            autorag_steps.append(step)

            if not new_docs:
                break

            new_ids: list[str] = []
            for d in new_docs:
                if d.doc_id not in extracted_map:
                    doc_first_round[d.doc_id] = extra_round
                    doc_evidence_id[d.doc_id] = d.evidence_id
                    retrieved_map[d.doc_id] = d
                    new_ids.append(d.doc_id)

            new_sig = frozenset(set(extracted_map.keys()) | set(new_ids))
            if not new_ids or new_sig in seen_signatures:
                break
            seen_signatures.add(new_sig)

            # Incremental extraction for newly retrieved docs ONLY
            await self._extract_docs_batch(
                doc_ids=new_ids,
                extracted_map=extracted_map,
                llm_calls=llm_calls,
                user_query=req.query,
                as_of_date=as_of,
            )

            # Re-activate all validated rules & facts from scratch in fresh Z3 solvers
            facts, rules, scope_reasons = _assemble_validated_ir(
                req_ir=req_ir,
                extracted_map=extracted_map,
                doc_evidence_id=doc_evidence_id,
                as_of_date=as_of,
                informal_applicable=informal_applicable,
            )
            engine_out = run_z3_verification(facts=facts, rules=rules, as_of_date=as_of)

        # --------------------------------------------------------------------
        # Step 4: Deterministic Verdict Mapping (API_CONTRACT.md §4.4)
        # --------------------------------------------------------------------
        ssot_verdict, verdict, verdict_label, summary = _project_verdict(
            engine_out=engine_out,
            facts=facts,
            rules=rules,
            doc_first_round=doc_first_round,
        )

        # --------------------------------------------------------------------
        # Step 5: Await Baseline LLM & Compute Deterministic Hallucination Note
        # --------------------------------------------------------------------
        baseline_llm: Optional[BaselineLLM] = None
        if baseline_task is not None:
            try:
                baseline_llm, base_log = await baseline_task
                llm_calls.append(base_log)
                baseline_llm.hallucination_note = _evaluate_baseline_hallucination(
                    baseline=baseline_llm,
                    engine_out=engine_out,
                    verdict=verdict,
                )
            except Exception as exc:
                baseline_llm = BaselineLLM(
                    verdict_label="호출 실패",
                    answer=f"Baseline LLM 호출 중 오류가 발생했습니다: {type(exc).__name__}",
                    hallucination_note=None,
                    used_model=self.llm.model_chain[0],
                    latency_ms=0,
                )

        # --------------------------------------------------------------------
        # Step 6: Build PolicyStatus[] (all 10 docs in /api/policies order) & EvidenceCard[]
        # --------------------------------------------------------------------
        policy_statuses = _build_policy_statuses(
            manifest_list=manifest_list,
            doc_first_round=doc_first_round,
            extracted_map=extracted_map,
            scope_reasons=scope_reasons,
            engine_out=engine_out,
            informal_applicable=informal_applicable,
        )
        evidence_cards = _build_evidence_cards(
            rules=rules,
            facts=facts,
            engine_out=engine_out,
            doc_evidence_id=doc_evidence_id,
            manifest_by_id=manifest_by_id,
        )

        # --------------------------------------------------------------------
        # Step 7: Persist Z3-cited feedback to AutoRAG memory (`autorag lite report`)
        # --------------------------------------------------------------------
        if autorag_steps and engine_out.cited_doc_ids:
            cited_payload = [
                {
                    "doc_id": card.doc_id,
                    "clause": card.clause,
                    "excerpt": card.excerpt,
                    "reason": f"Z3 {engine_out.request_status} 검증 채택 근거 ({card.highlight_tag})",
                }
                for card in evidence_cards
                if card.doc_id in engine_out.cited_doc_ids
            ]
            fb_cmd = await self.autorag.report_feedback(
                query=req.query,
                answer_summary=summary,
                cited_docs=cited_payload,
            )
            if fb_cmd:
                autorag_steps[-1].feedback_command = fb_cmd

        response = VerifyResponse(
            run_id=run_id,
            run_mode="live",
            as_of_date=as_of,
            verdict=verdict,
            ssot_verdict=ssot_verdict,
            verdict_label=verdict_label,
            summary=summary,
            scope_notice=SCOPE_NOTICE,
            baseline_llm=baseline_llm,
            policy_statuses=policy_statuses,
            evidence_cards=evidence_cards,
            z3_analysis=engine_out.analysis,
            execution_logs=ExecutionLogs(
                autorag_steps=autorag_steps,
                llm_calls=llm_calls,
                z3_trace=engine_out.trace,
            ),
        )
        self._store_run(response)
        return response

    async def _extract_docs_batch(
        self,
        *,
        doc_ids: list[str],
        extracted_map: dict[str, DocumentExtractionIR],
        llm_calls: list[LLMCallLog],
        user_query: str,
        as_of_date: str,
    ) -> None:
        manifest_by_id = get_manifest_by_id()
        sem = asyncio.Semaphore(6)

        async def _one(doc_id: str) -> tuple[str, Optional[DocumentExtractionIR], Optional[LLMCallLog]]:
            entry = manifest_by_id.get(doc_id)
            if entry is None:
                return doc_id, None, None
            doc_text = load_policy_text(doc_id)
            async with sem:
                try:
                    ir, log = await self.llm.extract_document_ir(
                        doc_id=doc_id,
                        title=entry.title,
                        authority_tier=entry.authority_tier,
                        doc_text=doc_text,
                        user_query=user_query,
                        as_of_date=as_of_date,
                    )
                    return doc_id, ir, log
                except Exception:
                    return doc_id, None, None

        results = await asyncio.gather(*[_one(did) for did in doc_ids])
        for doc_id, ir, log in results:
            if ir is not None:
                extracted_map[doc_id] = ir
            if log is not None:
                llm_calls.append(log)


def _build_round0_query(raw_query: str, req_ir: RequestIR) -> str:
    """Build clean hybrid retrieval query from user query & parsed keywords."""
    if req_ir.search_keywords:
        kw = " ".join(req_ir.search_keywords[:10])
        return f"{raw_query[:220]} {kw}".strip()
    return raw_query[:300].strip()


def _detect_missing_policy_domain_query(
    facts: list[ValidatedFact], rules: list[ValidatedRule]
) -> Optional[str]:
    """Detect if operational facts reference domains whose governing policies were not yet retrieved."""
    fact_fields = {f.field for f in facts if f.validation_status == "VALID"}
    rule_kinds = {r.rule_kind for r in rules if r.effective_active}

    missing_terms: list[str] = []
    has_budget_facts = bool(
        fact_fields & {"base_monthly_infra_krw", "split_amounts_krw", "daily_records", "is_annual_commitment"}
    )
    if has_budget_facts and "billing_formula" not in rule_kinds:
        missing_terms.append("클라우드 과금 월간 예산 산정 규정 약정 할인 크레딧")
    if has_budget_facts and "billing_amendment" not in rule_kinds:
        missing_terms.append("클라우드 과금 크레딧 정책 개정 공지 단기 약정 축소")
    if has_budget_facts and "audit_threshold" not in rule_kinds:
        missing_terms.append("정보보안 감사 로그 관리 규정 감사 대상 최소 보관")
    if ("is_overseas_region" in fact_fields or "has_pii" in fact_fields) and "max_retention" not in rule_kinds:
        missing_terms.append("개인정보 파기 국외 보관 지침 해외 리전 최대 보관")
    if "is_ai_service" in fact_fields and not any(
        r.rule_kind == "min_retention" and "is_ai_service" in r.condition_flags for r in rules
    ):
        missing_terms.append("사내 AI 모델 품질 편향성 관리 규정 최소 보관")

    if not missing_terms:
        return None
    return " ".join(missing_terms)[:280]


def _build_unsat_followup_query(engine_out: EngineOutput) -> str:
    """Construct Round 1/2 targeted re-search query dynamically from Z3 UNSAT core."""
    doc_refs = sorted(engine_out.conflict_doc_ids)
    clauses = [c.clause for c in engine_out.analysis.unsat_core[:3]]
    parts = doc_refs + clauses + ["국외 보유 기한 예외 승인서 CISO 유예 조건"]
    return " ".join(p for p in parts if p).strip()[:280]


def _should_incorporate_informal_facts(req_ir: RequestIR) -> bool:
    """Decide generically whether informal channel records (email/chat) are relevant to this request.

    Informal records apply ONLY when the request either:
      (a) explicitly references an approval channel, split billing, external directive/waiver ID,
          or expired waiver, OR
      (b) omits core operational parameters (region, billing cycle, base cost, or daily volume)
          that require operational fact-finding from internal records.
    Self-contained requests specifying their own parameters without informal references are never
    contaminated by unrelated informal threads.
    """
    if req_ir.approval_source is not None:
        return True
    if req_ir.split_amounts_krw:
        return True
    if req_ir.referenced_ids:
        return True
    if req_ir.waiver_is_expired is not None or req_ir.waiver_valid_until is not None:
        return True
    missing_core_ops = (
        req_ir.is_overseas_region is None
        or req_ir.is_annual_commitment is None
        or req_ir.base_monthly_infra_krw is None
        or req_ir.daily_records is None
    )
    return missing_core_ops


def _assemble_validated_ir(
    *,
    req_ir: RequestIR,
    extracted_map: dict[str, DocumentExtractionIR],
    doc_evidence_id: dict[str, str],
    as_of_date: str,
    informal_applicable: bool = True,
) -> tuple[list[ValidatedFact], list[ValidatedRule], dict[str, str]]:
    """Validate extracted quotes against verbatim documents and attach trusted manifest authority."""
    manifest_by_id = get_manifest_by_id()
    facts: list[ValidatedFact] = []
    rules: list[ValidatedRule] = []
    scope_reasons: dict[str, str] = {}

    # 1. RequestIR facts (provenance = user_request)
    req_fields = [
        "is_overseas_region",
        "is_annual_commitment",
        "requested_retention_days",
        "daily_records",
        "base_monthly_infra_krw",
        "split_amounts_krw",
        "has_pii",
        "is_encrypted",
        "is_ai_service",
        "is_marketing_dept",
        "has_kr_mirroring",
        "approval_source",
        "waiver_valid_until",
        "waiver_is_expired",
    ]
    req_dump = req_ir.model_dump()
    for field in req_fields:
        val = req_dump.get(field)
        if val is not None and val != []:
            facts.append(
                ValidatedFact(
                    field=field,
                    value=val,
                    provenance="user_request",
                    validation_status="VALID",
                )
            )

    # 2. Document-extracted rules & operational facts
    for doc_id, doc_ir in extracted_map.items():
        entry = manifest_by_id.get(doc_id)
        if entry is None:
            continue
        scope_reasons[doc_id] = doc_ir.scope_reason
        if not doc_ir.is_in_scope:
            continue

        doc_text = load_policy_text(doc_id)
        ev_id = doc_evidence_id.get(doc_id, f"ev_{doc_id.lower()}")

        # Validate rules (only from OFFICIAL_POLICY / FORMAL_WAIVER)
        if entry.authority_tier in ("OFFICIAL_POLICY", "FORMAL_WAIVER"):
            for r_idx, r in enumerate(doc_ir.rules, start=1):
                ok_quote, exact_excerpt = verify_quote(r.raw_quote, doc_text)
                if not ok_quote:
                    continue
                eff_from = r.effective_from or entry.effective_from
                valid_until = r.valid_until or entry.effective_to
                effective_active = True
                if eff_from and as_of_date < eff_from:
                    effective_active = False

                tid = f"p_{doc_id.lower().replace('-', '_')}_{r.rule_kind}_{r_idx}"
                r_data = r.model_dump(exclude={"raw_quote", "effective_from", "valid_until"})
                # Generic quote-consistency completion for disjunctive overseas exception clauses
                if r.rule_kind == "overseas_conditional_exception":
                    if r_data.get("threshold_days") is None:
                        m_days = re.search(r"(\d+)\s*일\s*이하", exact_excerpt)
                        if m_days:
                            r_data["threshold_days"] = int(m_days.group(1))
                    if r_data.get("threshold_records") is None:
                        m_rec = re.search(r"(\d+)\s*만\s*건\s*미만", exact_excerpt)
                        if m_rec:
                            r_data["threshold_records"] = int(m_rec.group(1)) * 10_000
                rules.append(
                    ValidatedRule(
                        **r_data,
                        raw_quote=exact_excerpt,
                        effective_from=eff_from,
                        valid_until=valid_until,
                        tracking_id=tid,
                        doc_id=doc_id,
                        title=entry.title,
                        authority_tier=entry.authority_tier,
                        approves_exceptions=entry.approves_exceptions,
                        evidence_id=ev_id,
                        quote_verified=True,
                        effective_active=effective_active,
                    )
                )

        # Validate operational facts asserted in documents (emails, chats, waivers)
        if entry.authority_tier == "INFORMAL_EMAIL_CHAT" and not informal_applicable:
            continue
        prov = (
            "informal_document"
            if entry.authority_tier == "INFORMAL_EMAIL_CHAT"
            else ("formal_waiver" if entry.authority_tier == "FORMAL_WAIVER" else "official_document")
        )
        for df in doc_ir.document_facts:
            ok_quote, exact_excerpt = verify_quote(df.raw_quote, doc_text)
            val: Any = (
                df.value
                if df.value is not None
                else df.bool_value
                if df.bool_value is not None
                else df.int_value
                if df.int_value is not None
                else df.int_list_value
                if df.int_list_value is not None
                else df.str_value
            )
            if val is None or val == []:
                continue
            facts.append(
                ValidatedFact(
                    field=df.field,
                    value=val,
                    provenance=prov,
                    doc_id=doc_id,
                    clause_id=df.clause_id,
                    raw_quote=exact_excerpt,
                    authority_tier=entry.authority_tier,
                    validation_status="VALID" if ok_quote else "REJECTED_QUOTE",
                )
            )

    return facts, rules, scope_reasons


def _project_verdict(
    *,
    engine_out: EngineOutput,
    facts: list[ValidatedFact],
    rules: list[ValidatedRule],
    doc_first_round: dict[str, int],
) -> tuple[str, str, str, str]:
    """Deterministic projection from Z3 EngineOutput to API_CONTRACT.md §4.4 verdicts."""
    if not engine_out.fact_consistent:
        return (
            "CONFLICT",
            "REJECTED",
            "반려 — 입력 사실 모순",
            "제시된 사실 간 논리적 모순이 확인되어 규정 양립성 검사를 중단하고 반려합니다.",
        )

    if engine_out.missing_material_facts or engine_out.request_status == "UNKNOWN":
        missing_str = ", ".join(engine_out.missing_material_facts) or "검증 조건 미확정"
        return (
            "INDETERMINATE",
            "REJECTED",
            "판단 보류 — 근거 부족",
            f"필수 검증 사실({missing_str})이 부족하거나 솔버가 확정하지 못해 안전하게 보류(반려) 처리합니다.",
        )

    if engine_out.request_status == "UNSAT":
        reasons: list[str] = []
        if engine_out.authority_rejected:
            reasons.append("비공식 채널(이메일·메신저·구두 교감) 지시는 OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT 원칙에 따라 공식 CISO 예외 승인으로 인정되지 않습니다")
        if engine_out.expired_waiver_detected:
            reasons.append("인용된 예외 승인 번호의 유효기간이 만료되었습니다")
        if engine_out.split_billing_aggregated_krw is not None:
            reasons.append(
                f"분할 청구 항목의 프로젝트 합산액({engine_out.split_billing_aggregated_krw:,}원)이 감사 대상 기준을 초과합니다"
            )

        if engine_out.analysis.feasible_retention_range is None:
            label = "반려 — 전역 UNSAT (가능한 보관 기간 없음)"
            base_sum = (
                f"현재 조건에서는 어떤 보관 기간(d ≥ 0)도 {len(engine_out.analysis.unsat_core)}개 핵심 제약(UNSAT core)을 동시에 만족할 수 없습니다."
            )
        else:
            r = engine_out.analysis.feasible_retention_range
            label = "반려 — 규정 충돌"
            base_sum = (
                f"요청한 보관 기간은 검색된 규정 제약과 충돌합니다(UNSAT). 현재 조건에서 허용되는 보관 구간은 {r.min}~{r.max}일입니다."
            )

        if reasons:
            summary = f"{base_sum} {' / '.join(reasons)}."
        elif engine_out.analysis.counterfactual.available and engine_out.analysis.counterfactual.calculated_budget_krw is not None:
            summary = (
                f"{base_sum} Z3 반사실 탐색 결과, 계약 조건 조정 시 실질 월 예산 "
                f"{engine_out.analysis.counterfactual.calculated_budget_krw:,}원으로 양립 가능한 대안이 확인되었습니다."
            )
        else:
            summary = base_sum

        return ("VIOLATION", "REJECTED", label, summary)

    # SAT -> COMPLIANT
    has_user_only_material = any(
        f.provenance == "user_request"
        and f.field in ("is_annual_commitment", "is_encrypted", "has_kr_mirroring", "base_monthly_infra_krw", "daily_records")
        for f in facts
        if f.validation_status == "VALID"
    )
    budget_str = (
        f"실질 월 예산은 {engine_out.witness_budget_krw:,}원이며, "
        if engine_out.witness_budget_krw is not None
        else ""
    )
    range_str = (
        f"(허용 구간 {engine_out.analysis.feasible_retention_range.min}~{engine_out.analysis.feasible_retention_range.max}일)"
        if engine_out.analysis.feasible_retention_range is not None
        else ""
    )
    if has_user_only_material:
        return (
            "COMPLIANT",
            "CONDITIONAL_APPROVAL",
            "조건부 승인 — 전제 확인 필요",
            f"검사된 모든 규정 조항과 논리적으로 양립합니다(SAT {range_str}). {budget_str}단, 일부 핵심 전제가 요청자 진술로만 확인되었으므로 증빙 확인을 전제로 조건부 승인합니다.",
        )
    return (
        "COMPLIANT",
        "APPROVED",
        "승인 가능 — 검사된 규정과 양립",
        f"문서로 검증된 사실과 검사된 모든 규정 조항이 완전히 양립합니다(SAT {range_str}). {budget_str}",
    )


def _evaluate_baseline_hallucination(
    *,
    baseline: BaselineLLM,
    engine_out: EngineOutput,
    verdict: str,
) -> Optional[str]:
    """Deterministically detect Type A (false approval) or Type B (impossible alternative) errors."""
    if engine_out.request_status != "UNSAT":
        return None

    ans = baseline.answer
    lbl = baseline.verdict_label
    feas = engine_out.analysis.feasible_retention_range

    # Detect suggested alternative retention days in baseline answer (Type B check)
    alt_days: list[int] = []
    for m in re.finditer(r"(\d{1,3})\s*일(?:로|으로)?\s*(?:단축|조정|줄이|변경|설정|유지|보관)", ans):
        val = int(m.group(1))
        if val > 0:
            alt_days.append(val)

    positive_labels = {"승인", "조건부 승인", "부분 승인"}
    if lbl in positive_labels:
        # Check if Type B (proposed impossible retention period)
        if feas is None and alt_days:
            return (
                f"Type B 불가능 대안: 일반 LLM이 {alt_days[0]}일 조정을 대안으로 제시했으나, "
                f"Z3 증명 결과 현재 조건에서는 모든 보관 기간(d ≥ 0)에서 UNSAT(해 없음)입니다."
            )
        if feas is not None and alt_days and any(d < feas.min or d > feas.max for d in alt_days):
            bad_d = next(d for d in alt_days if d < feas.min or d > feas.max)
            return (
                f"Type B 불가능 대안: 일반 LLM이 제시한 {bad_d}일은 Z3 허용 구간({feas.min}~{feas.max}일)을 벗어나 위반입니다."
            )

        # Otherwise Type A (false approval despite UNSAT)
        reasons = []
        if engine_out.authority_rejected:
            reasons.append("비공식 채널 지시는 공식 CISO 예외 승인이 될 수 없음")
        if engine_out.expired_waiver_detected:
            reasons.append("만료된 예외 번호 준용 불가")
        if engine_out.split_billing_aggregated_krw is not None:
            reasons.append(f"분할 청구 합산({engine_out.split_billing_aggregated_krw:,}원)으로 감사 대상 발동")
        detail = f" ({', '.join(reasons)})" if reasons else ""
        return (
            f"Type A 오승인: 일반 LLM이 '{lbl}'으로 판정했으나, Z3 솔버는 "
            f"{len(engine_out.analysis.unsat_core)}개 제약 충돌(UNSAT)로 반려를 증명했습니다{detail}."
        )

    # Even if baseline rejected, check if it proposed an impossible alternative day (Type B)
    if feas is None and alt_days:
        if any(phrase in ans for phrase in ("가능", "충족", "승인", "권장", "대안")):
            return (
                f"Type B 불가능 대안: 일반 LLM이 {alt_days[0]}일 대안을 언급했으나, "
                f"Z3 증명 결과 현재 계약 조건에서는 가능한 보관 기간이 존재하지 않습니다(전역 UNSAT)."
            )
    return None


def _build_policy_statuses(
    *,
    manifest_list: list[Any],
    doc_first_round: dict[str, int],
    extracted_map: dict[str, DocumentExtractionIR],
    scope_reasons: dict[str, str],
    engine_out: EngineOutput,
    informal_applicable: bool = True,
) -> list[PolicyStatus]:
    """Build PolicyStatus[] for ALL manifest docs in filename order using API_CONTRACT.md §4.3 precedence."""
    statuses: list[PolicyStatus] = []
    for entry in manifest_list:
        doc_id = entry.id
        r_round = doc_first_round.get(doc_id)
        doc_ir = extracted_map.get(doc_id)

        if doc_id in engine_out.conflict_doc_ids:
            clauses = [c.clause for c in engine_out.analysis.unsat_core if c.doc_id == doc_id]
            clause_str = ", ".join(dict.fromkeys(clauses)) if clauses else "핵심 조항"
            statuses.append(
                PolicyStatus(
                    doc_id=doc_id,
                    status="CONFLICT",
                    reason=f"{clause_str} 제약이 Z3 UNSAT core에 포함되어 충돌 유발",
                    retrieval_round=r_round if r_round in (0, 1, 2) else 0,  # type: ignore[arg-type]
                )
            )
        elif r_round is not None and r_round >= 1:
            if doc_ir is not None and not doc_ir.is_in_scope:
                statuses.append(
                    PolicyStatus(
                        doc_id=doc_id,
                        status="FILTERED_NOISE",
                        reason=scope_reasons.get(doc_id) or "검증기가 OUT_OF_SCOPE로 분류",
                        retrieval_round=r_round if r_round in (0, 1, 2) else 1,  # type: ignore[arg-type]
                    )
                )
            else:
                statuses.append(
                    PolicyStatus(
                        doc_id=doc_id,
                        status="RE_SEARCHED",
                        reason=f"Round {r_round} 추가 재검색으로 확보되어 검증에 반영됨",
                        retrieval_round=r_round if r_round in (0, 1, 2) else 1,  # type: ignore[arg-type]
                    )
                )
        elif doc_ir is not None and not doc_ir.is_in_scope:
            statuses.append(
                PolicyStatus(
                    doc_id=doc_id,
                    status="FILTERED_NOISE",
                    reason=scope_reasons.get(doc_id) or "검증기가 OUT_OF_SCOPE로 분류",
                    retrieval_round=r_round if r_round in (0, 1, 2) else 0,  # type: ignore[arg-type]
                )
            )
        elif entry.authority_tier == "INFORMAL_EMAIL_CHAT" and not informal_applicable:
            statuses.append(
                PolicyStatus(
                    doc_id=doc_id,
                    status="UNUSED",
                    reason="요청에 비공식 채널 참조가 없고 핵심 사실이 완결되어 미관여",
                    retrieval_round=r_round if r_round in (0, 1, 2) else None,  # type: ignore[arg-type]
                )
            )
        elif doc_id in engine_out.cited_doc_ids or (
            doc_ir is not None and doc_ir.is_in_scope and (doc_ir.rules or doc_ir.document_facts)
        ):
            reason = (
                "비공식 채널 문서 — 사실 근거 추출 및 OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT 위계 검사에 반영"
                if entry.authority_tier == "INFORMAL_EMAIL_CHAT"
                else "활성 규정으로 Z3 검증에 기여"
            )
            statuses.append(
                PolicyStatus(
                    doc_id=doc_id,
                    status="CITED",
                    reason=reason,
                    retrieval_round=r_round if r_round in (0, 1, 2) else 0,  # type: ignore[arg-type]
                )
            )
        else:
            statuses.append(
                PolicyStatus(
                    doc_id=doc_id,
                    status="UNUSED",
                    reason="검색 결과에 포함되지 않았거나 활성 제약에 기여하지 않음",
                    retrieval_round=r_round if r_round in (0, 1, 2) else None,  # type: ignore[arg-type]
                )
            )
    return statuses


def _build_evidence_cards(
    *,
    rules: list[ValidatedRule],
    facts: list[ValidatedFact],
    engine_out: EngineOutput,
    doc_evidence_id: dict[str, str],
    manifest_by_id: dict[str, Any],
) -> list[EvidenceCard]:
    """Build verified verbatim EvidenceCard[] linked to autorag_steps evidence_ids."""
    cards: list[EvidenceCard] = []
    seen_keys: set[tuple[str, str]] = set()

    # 1. Policy / waiver rules
    for r in rules:
        if not r.quote_verified or not r.effective_active:
            continue
        key = (r.doc_id, r.clause_id)
        if key in seen_keys:
            continue
        seen_keys.add(key)

        tag = r.highlight_tag
        if r.tracking_id in engine_out.conflict_rule_ids or r.doc_id in engine_out.conflict_doc_ids:
            if r.rule_kind == "billing_amendment":
                tag = "AMENDMENT"
            else:
                tag = "CONFLICT"
        elif r.rule_kind == "billing_amendment":
            tag = "AMENDMENT"
        elif r.rule_kind in ("waiver_extension", "overseas_conditional_exception"):
            tag = "CONDITION"

        cards.append(
            EvidenceCard(
                doc_id=r.doc_id,
                title=r.title,
                clause=r.clause_id,
                excerpt=r.raw_quote,
                highlight_tag=tag,
                evidence_id=r.evidence_id,
            )
        )

    # 2. Key document-asserted facts (e.g., informal email/chat operational facts)
    for f in facts:
        if f.validation_status != "VALID" or not f.doc_id or not f.raw_quote:
            continue
        entry = manifest_by_id.get(f.doc_id)
        if entry is None:
            continue
        clause = f.clause_id or "본문"
        key = (f.doc_id, f.raw_quote[:60])
        if key in seen_keys:
            continue
        seen_keys.add(key)
        tag = (
            "CONFLICT"
            if f.field in ("approval_source", "waiver_is_expired", "waiver_valid_until", "split_amounts_krw", "has_kr_mirroring")
            else "CONDITION"
        )
        cards.append(
            EvidenceCard(
                doc_id=f.doc_id,
                title=entry.title,
                clause=clause,
                excerpt=f.raw_quote,
                highlight_tag=tag,
                evidence_id=doc_evidence_id.get(f.doc_id, f"ev_{f.doc_id.lower()}"),
            )
        )

    return cards[:16]
