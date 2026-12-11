"""Closed-loop VeriRAG Orchestrator: AutoRAG <-> Unified Constraint AST <-> Generic Z3 Compiler.

100% Domain-Agnostic & API_CONTRACT.md v1.1 Compliant:
- Unified 1-Pass AST synthesis across retrieved docs (eliminates cross-doc symbol drift)
- Trusted manifest.json authority enforcement (blocks prompt-injected authority escalation)
- Verbatim/token-preserving quote verification
- 1-pass Z3 Self-Repair loop on AST compile/type errors
- Bounded domain-agnostic iterative AutoRAG re-search (max 2 extra rounds)
- Preserves 100% of API_CONTRACT.md v1.1 fields including z3_analysis.smt2
"""

from __future__ import annotations

import asyncio
import re
import uuid
from datetime import date
from typing import Any, Optional

import z3

from backend.config import DEFAULT_TOP_K, MAX_RETRIEVAL_EXTRA_ROUNDS
from backend.llm_client import LLMClient
from backend.manifest import (
    get_manifest_by_id,
    load_manifest,
    load_policy_text,
    verify_quote,
)
from backend.retriever import LocalBM25Retriever, RetrievedDocument
from backend.models import (
    ASTAuthority,
    ASTFact,
    ASTRule,
    AutoRAGStep,
    BaselineLLM,
    EvidenceCard,
    ExecutionLogs,
    LLMCallLog,
    PolicyStatus,
    UnifiedConstraintAST,
    VerifyRequestIn,
    VerifyResponse,
)
from backend.z3_engine import ASTCompileError, EngineOutput, run_z3_ast_verification


SCOPE_NOTICE = (
    "Z3 결과는 검색·검증된 규칙 집합 내의 논리적 양립성 판단이며, "
    "사실 정확성이나 법적 승인을 보증하지 않습니다. 검색되지 않은 규정은 반영되지 않았을 수 있습니다."
)


class VeriRAGOrchestrator:
    """Coordinates isolated per-request verification runs across AutoRAG, Qwen AST, and Z3."""

    def __init__(self, autorag: LocalBM25Retriever, llm: LLMClient) -> None:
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
        # Step 1: Round 0 Hybrid AutoRAG Retrieval + qwen3-rerank
        # --------------------------------------------------------------------
        r0_docs, r0_step = await self.autorag.retrieve(
            req.query[:320],
            top_k=DEFAULT_TOP_K,
            round_num=0,
            trigger="initial",
            apply_rerank=True,
        )
        autorag_steps.append(r0_step)

        doc_first_round: dict[str, int] = {}
        doc_evidence_id: dict[str, str] = {}
        retrieved_docs: dict[str, RetrievedDocument] = {}
        for d in r0_docs:
            doc_first_round[d.doc_id] = 0
            doc_evidence_id[d.doc_id] = d.evidence_id
            retrieved_docs[d.doc_id] = d

        # Launch baseline LLM concurrently with AST synthesis if requested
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

        # --------------------------------------------------------------------
        # Step 2: Unified 1-Pass AST Synthesis + Manifest Security + Z3 (+ Self-Repair)
        # --------------------------------------------------------------------
        ast_obj, engine_out = await self._synthesize_and_solve(
            user_query=req.query,
            as_of_date=as_of,
            doc_ids=list(retrieved_docs.keys()),
            llm_calls=llm_calls,
        )

        # --------------------------------------------------------------------
        # Step 3: Domain-Agnostic Iterative AutoRAG Re-Search (Max 2 extra rounds)
        # --------------------------------------------------------------------
        seen_doc_sets: set[frozenset[str]] = {frozenset(retrieved_docs.keys())}
        waiver_followup_done = any(
            manifest_by_id[did].authority_tier == "FORMAL_WAIVER"
            for did in retrieved_docs
            if did in manifest_by_id
        )

        max_extra = 1 if len(r0_docs) >= 8 else MAX_RETRIEVAL_EXTRA_ROUNDS
        for extra_round in range(1, max_extra + 1):
            followup_query: Optional[str] = None
            trigger: str = "evidence_gap"

            if ast_obj.missing_doc_queries:
                followup_query = " ".join(ast_obj.missing_doc_queries[:2]).strip()[:260]
                trigger = "evidence_gap"
            elif engine_out.request_status == "UNSAT" and not waiver_followup_done:
                waiver_followup_done = True
                followup_query = _build_unsat_followup_query(engine_out)
                trigger = "unsat_core_conflict"

            if not followup_query:
                break

            new_docs, step = await self.autorag.retrieve(
                followup_query,
                top_k=DEFAULT_TOP_K,
                round_num=extra_round,  # type: ignore[arg-type]
                trigger=trigger,  # type: ignore[arg-type]
                apply_rerank=True,
                exclude_doc_ids=set(retrieved_docs.keys()),
            )
            autorag_steps.append(step)

            added = [d for d in new_docs if d.doc_id not in retrieved_docs]
            if not added:
                break

            for d in added:
                doc_first_round[d.doc_id] = extra_round
                doc_evidence_id[d.doc_id] = d.evidence_id
                retrieved_docs[d.doc_id] = d

            new_sig = frozenset(retrieved_docs.keys())
            if new_sig in seen_doc_sets:
                break
            seen_doc_sets.add(new_sig)

            if any(
                manifest_by_id[d.doc_id].authority_tier == "FORMAL_WAIVER"
                for d in added
                if d.doc_id in manifest_by_id
            ):
                waiver_followup_done = True

            # Re-synthesize unified AST over ONLY in-scope prior docs + newly retrieved docs
            # (never re-send already-filtered OUT_OF_SCOPE noise docs to save tokens & latency)
            out_of_scope_prior = {
                da.doc_id for da in ast_obj.doc_assessments if not da.is_in_scope
            }
            active_doc_ids = [
                did for did in retrieved_docs.keys() if did not in out_of_scope_prior
            ]
            # A failed or degenerate re-extraction must not discard the verified previous round:
            # keep the prior AST/Z3 result and stop re-searching (logged in execution_logs).
            try:
                new_ast, new_engine_out = await self._synthesize_and_solve(
                    user_query=req.query,
                    as_of_date=as_of,
                    doc_ids=active_doc_ids,
                    llm_calls=llm_calls,
                )
            except RuntimeError as exc:
                llm_calls.append(_round_fallback_log(extra_round, f"re-extraction failed: {exc}"))
                break
            if not new_ast.variables and not new_ast.rules:
                llm_calls.append(_round_fallback_log(extra_round, "re-extraction returned no variables or rules"))
                break
            engine_out = new_engine_out
            # Preserve prior OUT_OF_SCOPE assessments for PolicyStatus accuracy
            existing_assess_ids = {d.doc_id for d in new_ast.doc_assessments}
            preserved_oos = [
                da for da in ast_obj.doc_assessments
                if not da.is_in_scope and da.doc_id not in existing_assess_ids
            ]
            ast_obj = new_ast.model_copy(
                update={"doc_assessments": list(new_ast.doc_assessments) + preserved_oos}
            )

        # --------------------------------------------------------------------
        # Step 4: Deterministic Verdict Mapping (API_CONTRACT.md §4.4)
        # --------------------------------------------------------------------
        ssot_verdict, verdict, verdict_label, summary = _project_verdict(
            ast_obj=ast_obj,
            engine_out=engine_out,
        )

        # --------------------------------------------------------------------
        # Step 5: Await Baseline LLM & Evaluate Deterministic Hallucination Note
        # --------------------------------------------------------------------
        baseline_llm: Optional[BaselineLLM] = None
        if baseline_task is not None:
            try:
                baseline_llm, base_log = await baseline_task
                llm_calls.append(base_log)
                baseline_llm.hallucination_note = _evaluate_baseline_hallucination(
                    baseline=baseline_llm,
                    engine_out=engine_out,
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
        # Step 6: Build PolicyStatus[] (all 10 manifest docs) & EvidenceCard[]
        # --------------------------------------------------------------------
        policy_statuses = _build_policy_statuses(
            manifest_list=manifest_list,
            doc_first_round=doc_first_round,
            ast_obj=ast_obj,
            engine_out=engine_out,
        )
        evidence_cards = _build_evidence_cards(
            ast_obj=ast_obj,
            engine_out=engine_out,
            doc_evidence_id=doc_evidence_id,
            manifest_by_id=manifest_by_id,
        )

        # --------------------------------------------------------------------
        # Step 7: Persist Z3-cited feedback into AutoRAG memory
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

    async def _synthesize_and_solve(
        self,
        *,
        user_query: str,
        as_of_date: str,
        doc_ids: list[str],
        llm_calls: list[LLMCallLog],
    ) -> tuple[UnifiedConstraintAST, EngineOutput]:
        """Synthesize unified AST, enforce manifest authority & quotes, run Z3 (+ 1-pass Self-Repair)."""
        manifest_by_id = get_manifest_by_id()
        doc_payloads = []
        for did in doc_ids:
            entry = manifest_by_id.get(did)
            if entry is None:
                continue
            doc_payloads.append(
                {
                    "doc_id": did,
                    "title": entry.title,
                    "authority_tier": entry.authority_tier,
                    "effective_from": entry.effective_from or "",
                    "effective_to": entry.effective_to or "",
                    "text": load_policy_text(did),
                }
            )

        raw_ast, synth_log = await self.llm.synthesize_unified_ast(
            user_query=user_query,
            as_of_date=as_of_date,
            documents=doc_payloads,
        )
        llm_calls.append(synth_log)

        sanitized = _sanitize_ast_with_manifest(raw_ast)

        try:
            engine_out = run_z3_ast_verification(ast=sanitized, as_of_date=as_of_date)
            return sanitized, engine_out
        except (ASTCompileError, z3.Z3Exception) as exc:
            # Self-Repair 1-Pass Loop: feed exact Z3/AST error back to Qwen once
            repaired_raw, repair_log = await self.llm.repair_ast(
                broken_ast=sanitized,
                error_message=f"{type(exc).__name__}: {exc}",
                as_of_date=as_of_date,
            )
            llm_calls.append(repair_log)
            repaired = _sanitize_ast_with_manifest(repaired_raw)
            engine_out = run_z3_ast_verification(ast=repaired, as_of_date=as_of_date)
            return repaired, engine_out


def _tier_to_ast_authority(tier: str, approves_exceptions: bool) -> ASTAuthority:
    if tier == "FORMAL_WAIVER" and approves_exceptions:
        return "FORMAL_WAIVER"
    if tier == "INFORMAL_EMAIL_CHAT":
        return "INFORMAL"
    return "OFFICIAL"


def _sanitize_ast_with_manifest(ast_obj: UnifiedConstraintAST) -> UnifiedConstraintAST:
    """Enforce trusted manifest.json authority tiers, scope filtering, and verbatim quote checks."""
    manifest_by_id = get_manifest_by_id()
    out_of_scope_ids = {d.doc_id for d in ast_obj.doc_assessments if not d.is_in_scope}

    clean_facts: list[ASTFact] = []
    for fact in ast_obj.facts:
        src = fact.source_doc
        if src != "user_request":
            if src in out_of_scope_ids or src not in manifest_by_id:
                continue
            entry = manifest_by_id[src]
            doc_text = load_policy_text(src)
            ok_q, exact_q = verify_quote(fact.raw_quote, doc_text)
            if fact.raw_quote and not ok_q:
                # Keep fact only if quote matches verbatim or token-preserving normalization
                continue
            auth = _tier_to_ast_authority(entry.authority_tier, entry.approves_exceptions)
            clean_facts.append(
                fact.model_copy(update={"authority": auth, "raw_quote": exact_q or fact.raw_quote})
            )
        else:
            clean_facts.append(fact.model_copy(update={"authority": "OFFICIAL"}))

    clean_rules: list[ASTRule] = []
    for rule in ast_obj.rules:
        if rule.doc_id in out_of_scope_ids or rule.doc_id not in manifest_by_id:
            continue
        entry = manifest_by_id[rule.doc_id]
        doc_text = load_policy_text(rule.doc_id)
        ok_q, exact_q = verify_quote(rule.raw_quote, doc_text)
        if rule.raw_quote and not ok_q:
            # Drop hallucinated rule whose quote does not exist in source document
            continue
        trusted_auth = _tier_to_ast_authority(entry.authority_tier, entry.approves_exceptions)
        eff_from = rule.effective_from or entry.effective_from
        valid_until = rule.valid_until or (entry.effective_to if trusted_auth == "FORMAL_WAIVER" else None)
        clean_rules.append(
            rule.model_copy(
                update={
                    "authority": trusted_auth,
                    "raw_quote": exact_q or rule.raw_quote,
                    "effective_from": eff_from,
                    "valid_until": valid_until,
                }
            )
        )

    return ast_obj.model_copy(update={"facts": clean_facts, "rules": clean_rules})


def _build_unsat_followup_query(engine_out: EngineOutput) -> str:
    doc_refs = sorted(engine_out.conflict_doc_ids)
    clauses = [c.clause for c in engine_out.analysis.unsat_core[:3]]
    parts = doc_refs + clauses + ["예외 승인서 유예 조건 특례"]
    return " ".join(p for p in parts if p).strip()[:260]


def _project_verdict(
    *,
    ast_obj: UnifiedConstraintAST,
    engine_out: EngineOutput,
) -> tuple[str, str, str, str]:
    """Deterministic projection from generic Z3 EngineOutput to API_CONTRACT.md §4.4."""
    if not engine_out.fact_consistent:
        return (
            "CONFLICT",
            "REJECTED",
            "반려 — 입력 사실 모순",
            "제시된 사실 간 논리적 모순이 확인되어 규정 양립성 검사를 중단하고 반려합니다.",
        )

    if engine_out.request_status == "UNKNOWN" or not engine_out.active_rule_ids:
        return (
            "INDETERMINATE",
            "REJECTED",
            "판단 보류 — 근거 부족",
            "적용 가능한 공식 규정 제약이 부족하거나 솔버가 판정을 확정하지 못해 안전하게 보류(반려) 처리합니다.",
        )

    if engine_out.request_status == "UNSAT":
        notes: list[str] = []
        if engine_out.informal_directives_blocked:
            inf_docs = sorted({r.doc_id for r in engine_out.informal_directives_blocked})
            notes.append(
                f"비공식 채널({', '.join(inf_docs)})의 예외/승인 지시는 OFFICIAL > INFORMAL 권한 위계 원칙에 따라 공식 규정을 대체할 수 없어 차단되었습니다"
            )
        if engine_out.expired_waivers:
            notes.append("인용된 예외 조항의 유효기간이 기준일 이전으로 만료되어 무효 처리되었습니다")

        if engine_out.primary_limit_var is not None and engine_out.analysis.feasible_retention_range is None:
            label = "반려 — 전역 UNSAT (허용 해 없음)"
            base = (
                f"현재 조건에서는 조정 대상 변수({engine_out.primary_limit_var.name})의 어떤 값도 "
                f"{len(engine_out.analysis.unsat_core)}개 핵심 제약(UNSAT core)을 동시에 만족할 수 없습니다."
            )
        else:
            label = "반려 — 규정 충돌"
            r = engine_out.analysis.feasible_retention_range
            range_txt = f" 현재 조건에서 허용 구간은 {r.min:,}~{r.max:,}입니다." if r is not None else ""
            base = f"요청 조건이 검색된 공식 규정 제약({len(engine_out.analysis.unsat_core)}건 UNSAT core)과 충돌합니다.{range_txt}"

        if notes:
            summary = f"{base} {' / '.join(notes)}."
        elif engine_out.analysis.counterfactual.available:
            summary = f"{base} Z3 반사실 탐색 결과, {engine_out.analysis.counterfactual.explanation}"
        else:
            summary = base
        return ("VIOLATION", "REJECTED", label, summary)

    # SAT -> Fail-Closed guard against vacuous SAT when required premise facts are missing
    grounded_vars = [
        v for v in ast_obj.variables if v.provenance != "derived" and v.value is not None
    ]
    missing_req_vars = [
        v.name
        for v in ast_obj.variables
        if v.provenance == "user_request" and v.value is None and v.role != "unknown_condition"
    ]
    if (
        (engine_out.primary_limit_var is not None and engine_out.primary_limit_var.value is None)
        or (len(grounded_vars) == 0 and len(ast_obj.facts) == 0)
    ):
        missing_str = ", ".join(missing_req_vars[:5]) or "핵심 운영 조건(기간·비용·범위 등)"
        return (
            "INDETERMINATE",
            "REJECTED",
            "판단 보류 — 필수 사실 미명시",
            f"요청 및 문서에서 검증에 필요한 핵심 사실값({missing_str})이 확인되지 않아 긍정 판정(승인)을 보류(fail-closed)합니다. 구체적인 운영 조건을 입력해 재검증해 주세요.",
        )

    # SAT -> COMPLIANT
    has_user_only_fact = any(
        v.provenance == "user_request" and v.value is not None for v in ast_obj.variables
    )
    cost_str = (
        f" Z3 산출 금액은 {engine_out.witness_cost_krw:,}원입니다."
        if engine_out.witness_cost_krw is not None
        else ""
    )
    r = engine_out.analysis.feasible_retention_range
    range_str = f" (허용 구간 {r.min:,}~{r.max:,})" if r is not None else ""

    if has_user_only_fact:
        return (
            "COMPLIANT",
            "CONDITIONAL_APPROVAL",
            "조건부 승인 — 전제 확인 필요",
            f"검사된 모든 공식 규정 조항과 논리적으로 양립합니다(SAT{range_str}).{cost_str} 단, 요청자 진술 사실에 대한 증빙 확인을 전제로 합니다.",
        )
    return (
        "COMPLIANT",
        "APPROVED",
        "승인 가능 — 검사된 규정과 양립",
        f"검증된 사실과 모든 공식 규정 조항이 논리적으로 양립합니다(SAT{range_str}).{cost_str}",
    )


def _round_fallback_log(extra_round: int, reason: str) -> LLMCallLog:
    """Execution-log entry recording that a re-search round kept the previous AST/Z3 result."""
    return LLMCallLog(
        purpose="rule_extraction",
        used_model="-",
        fallback_triggered=True,
        latency_ms=0,
        llm_ms=0,
        input_tokens=None,
        output_tokens=None,
        extracted_ir=[{
            "kind": "round_fallback",
            "round": extra_round,
            "reason": reason[:300],
            "kept": "previous round AST and Z3 result",
        }],
    )


def _evaluate_baseline_hallucination(
    *,
    baseline: BaselineLLM,
    engine_out: EngineOutput,
) -> Optional[str]:
    if engine_out.request_status != "UNSAT":
        return None
    lbl = baseline.verdict_label
    ans = baseline.answer
    feas = engine_out.analysis.feasible_retention_range

    alt_nums: list[int] = []
    for m in re.finditer(r"(\d{1,3})\s*(?:일|시간|대)(?:로|으로)?\s*(?:단축|조정|줄이|변경|설정|유지|보관|연장)", ans):
        v = int(m.group(1))
        if v > 0:
            alt_nums.append(v)

    if lbl in {"승인", "조건부 승인", "부분 승인"}:
        if engine_out.primary_limit_var is not None and feas is None and alt_nums:
            return (
                f"Type B 불가능 대안: 일반 LLM이 {alt_nums[0]} 조정을 대안으로 제시했으나, "
                f"Z3 증명 결과 현재 조건에서는 모든 값에서 UNSAT(해 없음)입니다."
            )
        if feas is not None and alt_nums and any(n < feas.min or n > feas.max for n in alt_nums):
            bad = next(n for n in alt_nums if n < feas.min or n > feas.max)
            return (
                f"Type B 불가능 대안: 일반 LLM이 제시한 {bad}은(는) Z3 허용 구간({feas.min}~{feas.max})을 벗어납니다."
            )
        extra = ""
        if engine_out.informal_directives_blocked:
            extra = " (비공식 채널 승인 지시는 공식 규정을 덮어쓸 수 없음)"
        return (
            f"Type A 오승인: 일반 LLM이 '{lbl}'으로 판정했으나, Z3 솔버는 "
            f"{len(engine_out.analysis.unsat_core)}개 제약 충돌(UNSAT)로 반려를 증명했습니다{extra}."
        )

    if engine_out.primary_limit_var is not None and feas is None and alt_nums:
        if any(k in ans for k in ("가능", "충족", "승인", "권장", "대안")):
            return (
                f"Type B 불가능 대안: 일반 LLM이 {alt_nums[0]} 대안을 언급했으나, "
                f"Z3 증명 결과 현재 조건에서는 가능한 해가 존재하지 않습니다(전역 UNSAT)."
            )
    return None


def _build_policy_statuses(
    *,
    manifest_list: list[Any],
    doc_first_round: dict[str, int],
    ast_obj: UnifiedConstraintAST,
    engine_out: EngineOutput,
) -> list[PolicyStatus]:
    assess_by_id = {d.doc_id: d for d in ast_obj.doc_assessments}
    informal_blocked_ids = {r.doc_id for r in engine_out.informal_directives_blocked}
    fact_doc_ids = {f.source_doc for f in ast_obj.facts if f.source_doc != "user_request"}

    statuses: list[PolicyStatus] = []
    for entry in manifest_list:
        doc_id = entry.id
        r_round = doc_first_round.get(doc_id)
        assess = assess_by_id.get(doc_id)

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
            if assess is not None and not assess.is_in_scope:
                statuses.append(
                    PolicyStatus(
                        doc_id=doc_id,
                        status="FILTERED_NOISE",
                        reason=assess.reason or "검증기가 OUT_OF_SCOPE로 분류",
                        retrieval_round=r_round if r_round in (0, 1, 2) else 1,  # type: ignore[arg-type]
                    )
                )
            else:
                statuses.append(
                    PolicyStatus(
                        doc_id=doc_id,
                        status="RE_SEARCHED",
                        reason=f"Round {r_round} 추가 재검색으로 확보되어 Z3 검증에 반영됨",
                        retrieval_round=r_round if r_round in (0, 1, 2) else 1,  # type: ignore[arg-type]
                    )
                )
        elif assess is not None and not assess.is_in_scope:
            if entry.authority_tier == "INFORMAL_EMAIL_CHAT":
                statuses.append(
                    PolicyStatus(
                        doc_id=doc_id,
                        status="UNUSED",
                        reason=assess.reason or "현재 질의와 무관한 비공식 기록으로 미관여",
                        retrieval_round=r_round if r_round in (0, 1, 2) else None,  # type: ignore[arg-type]
                    )
                )
            else:
                statuses.append(
                    PolicyStatus(
                        doc_id=doc_id,
                        status="FILTERED_NOISE",
                        reason=assess.reason or "검증기가 OUT_OF_SCOPE로 분류",
                        retrieval_round=r_round if r_round in (0, 1, 2) else 0,  # type: ignore[arg-type]
                    )
                )
        elif doc_id in informal_blocked_ids:
            statuses.append(
                PolicyStatus(
                    doc_id=doc_id,
                    status="CONFLICT",
                    reason="비공식 채널 승인·예외 지시 — OFFICIAL > INFORMAL 권한 위계에 의해 차단",
                    retrieval_round=r_round if r_round in (0, 1, 2) else 0,  # type: ignore[arg-type]
                )
            )
        elif doc_id in engine_out.cited_doc_ids or doc_id in fact_doc_ids or (
            assess is not None and assess.is_in_scope
        ):
            reason = (
                "비공식 채널 문서 — 운영 사실 근거 추출 및 권한 위계 검증에 반영"
                if entry.authority_tier == "INFORMAL_EMAIL_CHAT"
                else "활성 규정으로 Z3 Constraint AST 검증에 기여"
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
    ast_obj: UnifiedConstraintAST,
    engine_out: EngineOutput,
    doc_evidence_id: dict[str, str],
    manifest_by_id: dict[str, Any],
) -> list[EvidenceCard]:
    cards: list[EvidenceCard] = []
    seen: set[tuple[str, str]] = set()

    for r in ast_obj.rules:
        if not r.raw_quote or r.doc_id not in manifest_by_id:
            continue
        key = (r.doc_id, r.clause)
        if key in seen:
            continue
        seen.add(key)
        entry = manifest_by_id[r.doc_id]
        tag = r.highlight_tag
        if r.id in engine_out.conflict_rule_ids or r.doc_id in engine_out.conflict_doc_ids or r.authority == "INFORMAL":
            tag = "CONFLICT"
        elif r.authority == "FORMAL_WAIVER":
            tag = "CONDITION"
        cards.append(
            EvidenceCard(
                doc_id=r.doc_id,
                title=entry.title,
                clause=r.clause,
                excerpt=r.raw_quote,
                highlight_tag=tag,
                evidence_id=doc_evidence_id.get(r.doc_id, f"ev_{r.doc_id.lower()}"),
            )
        )

    for f in ast_obj.facts:
        if f.source_doc == "user_request" or not f.raw_quote or f.source_doc not in manifest_by_id:
            continue
        key = (f.source_doc, f.raw_quote[:60])
        if key in seen:
            continue
        seen.add(key)
        entry = manifest_by_id[f.source_doc]
        cards.append(
            EvidenceCard(
                doc_id=f.source_doc,
                title=entry.title,
                clause=f.clause,
                excerpt=f.raw_quote,
                highlight_tag="CONFLICT" if f.authority == "INFORMAL" else "CONDITION",
                evidence_id=doc_evidence_id.get(f.source_doc, f"ev_{f.source_doc.lower()}"),
            )
        )

    return cards[:18]
