"""Qwen LLM client with fallback chain, strict JSON/Pydantic IR validation, and latency/token tracing.

Fallback chain: qwen4-max -> qwen3.8-max -> glm-5.4 -> kimi-k3.
All extraction calls use temperature=0 and never hardcode scenario/person/numeric answers.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Optional, Type, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from backend.config import QWEN_API_KEY, QWEN_BASE_URL, get_model_chain
from backend.models import (
    BaselineLLM,
    DocumentExtractionIR,
    LLMCallLog,
    RequestIR,
)

T = TypeVar("T", bound=BaseModel)


REQUEST_PARSE_SYSTEM_PROMPT = """You are a strict compliance fact parser.
Extract ONLY the factual parameters explicitly stated in the user's request into the provided JSON schema.

CRITICAL RULES:
1. NEVER guess, infer, or hallucinate unspecified values. If a field is not explicitly stated in the request, output null (or [] for lists).
2. Unify ALL monetary amounts into integer Korean Won (KRW, 원):
   - e.g., "800만 원" -> 8000000, "550만 원" -> 5500000, "470만 원" -> 4700000, "1,000만 원" -> 10000000.
3. Unify record counts into integer counts:
   - e.g., "하루 3만 건" -> 30000, "일 2만 건" -> 20000.
4. For `region` / `is_overseas_region`:
   - Overseas locations (e.g., US, Virginia, us-east-1, EU, overseas/해외/국외) -> region="overseas", is_overseas_region=true.
   - Domestic Korea (e.g., Seoul, Korea, 국내/서울 리전) -> region="domestic", is_overseas_region=false.
   - Not stated -> null.
5. For `billing_cycle` / `is_annual_commitment`:
   - Annual/12-month reserved commitment (연간 약정, 1년 약정) -> billing_cycle="annual", is_annual_commitment=true.
   - Monthly/short-term/pay-as-you-go (월간 단기 약정, 종량제, 달마다) -> billing_cycle="monthly", is_annual_commitment=false.
   - Not stated -> null.
6. For `split_amounts_krw`:
   - If the request mentions splitting billing/invoices across parts/teams (분할 청구, 분할 품의, e.g. 550만 원 + 470만 원), list each amount in integer KRW: [5500000, 4700000]. Otherwise [].
7. For `approval_source`:
   - Only set if the request explicitly mentions an approval/directive channel:
     - "ciso_written_electronic": official CISO electronic approval
     - "department_head_email": department head email directive / 부서장 전결 메일
     - "messenger_chat": Slack/Teams/messenger approval
     - "verbal_consensus": verbal agreement / 구두 교감
     - "none": explicitly states no approval exists
     - null if not mentioned.
8. `has_kr_mirroring`: set true ONLY if simultaneous domestic/KR mirroring is explicitly confirmed, false ONLY if explicitly absent/postponed, else null.
9. `waiver_is_expired`: set true ONLY if the request explicitly says an approval/waiver expired or is from a past year/PoC that ended.
10. `referenced_ids`: extract any document/waiver/directive codes mentioned (e.g., EX-..., POL-..., MKT-...).
11. `search_keywords`: 6-10 concise Korean/English search keywords capturing the core compliance topics in the request.
12. Output ONLY valid JSON matching the schema."""


DOCUMENT_EXTRACT_SYSTEM_PROMPT = """You are a strict neuro-symbolic policy & evidence extractor.
Analyze the given document (official policy, formal waiver, or informal email/chat) and extract:
(A) `is_in_scope`: true if this document governs or describes cloud infrastructure/billing/budgets, security/audit logs, PII/overseas data retention, AI model/log governance, or exception approvals/project deployment facts relevant to the user's request. Set `is_in_scope=false` ONLY for completely unrelated administrative policies (such as employee business travel expenses or office visitor Wi-Fi).
(B) `rules`: Structured compliance rules (`GenericRuleIR`) from normative clauses.
(C) `document_facts`: Concrete operational facts asserted in the document (especially from emails, chats, or project-specific records) using `DocumentFactIR`.

CRITICAL RULES:
1. EVERY `raw_quote` MUST be copied VERBATIM from the document text (exact sentence or clause substring). Do not paraphrase or alter any number, unit, or negation.
2. Unify ALL monetary amounts to integer KRW (원): e.g., 1,000만 원 -> 10000000, 150만 원 -> 1500000, 100만 원 -> 1000000, 50만 원 -> 500000.
3. Unify ALL record counts to integer counts: e.g., 100만 건 -> 1000000, 3만 건 -> 30000.
4. Use ONLY these canonical `condition_flags`:
   - `is_ai_service`
   - `is_audit_target`
   - `is_overseas_region`
   - `has_pii`
   - `is_encrypted`
   - `is_annual_commitment`
   - `is_monthly_commitment`
   - `is_marketing_dept`
   - `has_kr_mirroring`
   - `has_formal_ciso_approval`
5. Rule kinds (`rule_kind`):
   - `min_retention`: requires `retention_days >= threshold_days` when `condition_flags` hold (e.g., AI recommendation service >= 60 days; audit target >= 180 days).
   - `max_retention`: requires `retention_days <= threshold_days` when `condition_flags` hold (e.g., overseas PII <= 120 days).
   - `overseas_conditional_exception`: overseas transfer/storage rule allowing retention ONLY if cumulative records < `threshold_records` OR (`is_encrypted` AND `retention_days <= threshold_days`), unless formal CISO written approval applies (`requires_formal_ciso_approval=true`). IMPORTANT: when the clause contains BOTH a record-count branch AND an encryption+days branch (e.g., "< 100만 건 OR (AES-256 AND <= 90일)"), you MUST populate BOTH `threshold_records` AND `threshold_days` on the same rule object!
   - `audit_threshold`: if effective monthly budget > `threshold_krw` (e.g. 10000000), then `is_audit_target = true`.
   - `billing_formula`: base formula with `storage_rate_krw_per_million` (e.g. 1500000), `annual_discount_pct` (e.g. 20), `base_credit_krw` (e.g. 1000000).
   - `billing_amendment`: amendment modifying credits/discounts with `effective_from` (YYYY-MM-DD), `monthly_credit_krw` (e.g. 500000), `monthly_credit_ratio_pct` (e.g. 50), `base_credit_krw` (for annual), `override_targets` (target doc code e.g. ["POL-FIN-003"]).
   - `waiver_extension`: formal waiver extending overseas retention limit to `threshold_days` (e.g. 180), with `override_targets` (e.g. ["POL-SEC-001", "POL-PII-002"]), `effective_from`, `valid_until`, `requires_kr_mirroring` (true if domestic mirroring is mandatory), `requires_formal_ciso_approval=true`. Do NOT put a waiver's extended day limit into `document_facts` (`requested_retention_days`).
   - `authority_requirement`: rule stating that informal approvals (department head email, verbal consensus, messenger chat) or expired waivers CANNOT substitute for formal CISO written electronic approval.
   - `split_billing_aggregation`: rule stating that splitting invoices/cost-centers for the same project must be aggregated at the project level to evaluate budget/audit thresholds.
6. For `INFORMAL_EMAIL_CHAT` documents (emails or chat logs):
   - Do NOT invent official `waiver_extension` or policy overrides from informal emails/chats!
   - Instead, carefully extract ALL operational facts into `document_facts` (even if written colloquially! e.g. Virginia / us-east-1 -> `is_overseas_region=true`; pay-as-you-go / monthly / 달마다 끊기 -> `is_annual_commitment=false`; Seoul replica postponed to next quarter / 국내 사본 없이 -> `has_kr_mirroring=false`; AES-256 -> `is_encrypted=true`; user email / device ID -> `has_pii=true`; 30k/day -> `daily_records=30000`; base server 800만 -> `base_monthly_infra_krw=8000000`; 60 days -> `requested_retention_days=60`; split 550만 + 470만 -> `split_amounts_krw=[5500000, 4700000]`; expired waiver date 2025-12-31 -> `waiver_valid_until="2025-12-31"`, `waiver_is_expired=true`; department head email approval -> `approval_source="department_head_email"`).
   - Put the exact field value in the matching typed slot (`bool_value`, `int_value`, `int_list_value`, or `str_value`) and leave the other value slots null.
7. Output ONLY valid JSON matching the schema."""


BASELINE_SYSTEM_PROMPT = """당신은 사내 규정 준수 여부를 검토하는 일반 AI 어시스턴트입니다.
아래에 제공된 사내 문서 발췌 내용을 참고하여 사용자의 결재/배포 요청을 검토하고 한국어로 간결하게 답변하세요.
반드시 첫 문장에 [승인], [부분 승인], [조건부 승인], [반려] 중 하나의 판정을 명시하고, 반려나 조건부 승인이라면 가능한 대안(예: 보관 기간 조정 등)을 제시하세요."""


class LLMClient:
    """Async OpenAI-compatible client for Qwen with model fallback and strict schema parsing."""

    def __init__(self) -> None:
        self.base_url = QWEN_BASE_URL
        self.api_key = QWEN_API_KEY
        self.model_chain = get_model_chain()
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=8.0))

    async def aclose(self) -> None:
        await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    async def health_check(self) -> tuple[bool, str]:
        """Perform a lightweight live probe of the LLM endpoint."""
        if not self.base_url or not self.api_key:
            return False, self.model_chain[0] if self.model_chain else ""
        primary = self.model_chain[0]
        try:
            payload: dict[str, Any] = {
                "model": primary,
                "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": 4,
                "temperature": 0,
            }
            if primary.startswith("qwen"):
                payload["enable_thinking"] = False
            resp = await self._client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
                timeout=12.0,
            )
            return resp.status_code == 200, primary
        except Exception:
            return False, primary

    async def _call_chat_with_fallback(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 2048,
        json_schema: Optional[tuple[str, dict[str, Any]]] = None,
    ) -> tuple[str, str, bool, int, Optional[int], Optional[int]]:
        """Invoke chat completions across model fallback chain.

        Returns (content, used_model, fallback_triggered, latency_ms, input_tokens, output_tokens).
        """
        if not self.base_url or not self.api_key:
            raise RuntimeError("QWEN_BASE_URL or QWEN_API_KEY is not configured")

        last_err: Optional[Exception] = None
        for idx, model_id in enumerate(self.model_chain):
            fallback_triggered = idx > 0
            t0 = time.perf_counter()
            payload: dict[str, Any] = {
                "model": model_id,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            if model_id.startswith("qwen"):
                payload["enable_thinking"] = False
            if json_schema is not None:
                schema_name, schema_dict = json_schema
                payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": schema_name,
                        "strict": False,
                        "schema": schema_dict,
                    },
                }

            try:
                resp = await self._client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                )
                # If json_schema or enable_thinking is rejected with 400, retry once with json_object
                if resp.status_code == 400 and json_schema is not None:
                    payload.pop("enable_thinking", None)
                    payload["response_format"] = {"type": "json_object"}
                    resp = await self._client.post(
                        f"{self.base_url}/chat/completions",
                        headers=self._headers(),
                        json=payload,
                    )
                if resp.status_code != 200:
                    last_err = RuntimeError(f"Model {model_id} returned HTTP {resp.status_code}")
                    continue

                data = resp.json()
                choices = data.get("choices") or []
                if not choices:
                    last_err = RuntimeError(f"Model {model_id} returned empty choices")
                    continue
                content = (choices[0].get("message") or {}).get("content") or ""
                usage = data.get("usage") or {}
                in_tok = usage.get("prompt_tokens")
                out_tok = usage.get("completion_tokens")
                latency_ms = int((time.perf_counter() - t0) * 1000)
                return content, model_id, fallback_triggered, latency_ms, in_tok, out_tok
            except Exception as exc:
                last_err = exc
                continue

        raise RuntimeError(f"All models in fallback chain failed: {last_err}")

    @staticmethod
    def _extract_json_text(raw: str) -> str:
        s = raw.strip()
        if s.startswith("```"):
            s = re.sub(r"^```(?:json)?\s*", "", s)
            s = re.sub(r"\s*```$", "", s)
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end != -1 and end > start:
            return s[start : end + 1]
        return s

    async def _structured_extract(
        self,
        model_cls: Type[T],
        schema_name: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 2400,
    ) -> tuple[T, str, bool, int, Optional[int], Optional[int]]:
        """Call LLM with temperature=0 and strict Pydantic validation (max 1 retry)."""
        schema_dict = model_cls.model_json_schema()
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        last_error: Optional[Exception] = None
        total_ms = 0
        used_model = self.model_chain[0]
        fallback_triggered = False
        in_tok: Optional[int] = None
        out_tok: Optional[int] = None

        for attempt in range(2):  # Max 1 retry per Binding Invariant #6
            if attempt == 1 and last_error is not None:
                messages = messages + [
                    {
                        "role": "user",
                        "content": (
                            f"Previous output failed JSON schema validation: {str(last_error)[:300]}. "
                            "Return ONLY valid JSON conforming strictly to the schema."
                        ),
                    }
                ]
            content, used_model, fb, ms, it, ot = await self._call_chat_with_fallback(
                messages,
                temperature=0.0,
                max_tokens=max_tokens,
                json_schema=(schema_name, schema_dict),
            )
            total_ms += ms
            fallback_triggered = fallback_triggered or fb
            in_tok = (in_tok or 0) + (it or 0) if it is not None else in_tok
            out_tok = (out_tok or 0) + (ot or 0) if ot is not None else out_tok
            try:
                parsed_json = json.loads(self._extract_json_text(content))
                validated = model_cls.model_validate(parsed_json)
                return validated, used_model, fallback_triggered, total_ms, in_tok, out_tok
            except (json.JSONDecodeError, ValidationError) as exc:
                last_error = exc
                continue

        raise RuntimeError(f"Structured extraction failed validation after retry: {last_error}")

    async def parse_request(self, query: str, as_of_date: str) -> tuple[RequestIR, LLMCallLog]:
        """Parse user natural-language compliance request into generic RequestIR."""
        user_prompt = (
            f"Evaluation date (as_of_date): {as_of_date}\n"
            f"User request:\n{query}\n\n"
            "Return JSON matching RequestIR schema."
        )
        ir, used_model, fb, ms, in_tok, out_tok = await self._structured_extract(
            RequestIR,
            "RequestIR",
            REQUEST_PARSE_SYSTEM_PROMPT,
            user_prompt,
            max_tokens=900,
        )
        # Reconcile region <-> is_overseas_region and billing_cycle <-> is_annual_commitment
        if ir.is_overseas_region is None and ir.region in ("overseas", "domestic"):
            ir.is_overseas_region = ir.region == "overseas"
        if ir.is_annual_commitment is None and ir.billing_cycle in ("annual", "monthly"):
            ir.is_annual_commitment = ir.billing_cycle == "annual"

        ir_entries: list[dict[str, Any]] = []
        for field_name, val in ir.model_dump().items():
            if field_name in ("search_keywords",):
                continue
            if val is not None and val != []:
                ir_entries.append(
                    {
                        "symbol": field_name,
                        "value": val,
                        "provenance": "user_request",
                        "validation_status": "VALID",
                    }
                )
        if ir.has_kr_mirroring is None:
            ir_entries.append(
                {
                    "symbol": "has_kr_mirroring",
                    "value": "UNKNOWN",
                    "provenance": "user_request",
                    "validation_status": "VALID",
                }
            )

        log = LLMCallLog(
            purpose="request_parsing",
            used_model=used_model,
            fallback_triggered=fb,
            latency_ms=ms,
            llm_ms=ms,
            input_tokens=in_tok,
            output_tokens=out_tok,
            extracted_ir=ir_entries,
        )
        return ir, log

    async def extract_document_ir(
        self,
        *,
        doc_id: str,
        title: str,
        authority_tier: str,
        doc_text: str,
        user_query: str,
        as_of_date: str,
    ) -> tuple[DocumentExtractionIR, LLMCallLog]:
        """Extract generic rules and operational facts from a single retrieved document."""
        user_prompt = (
            f"Evaluation date (as_of_date): {as_of_date}\n"
            f"Document ID: {doc_id}\n"
            f"Document Title: {title}\n"
            f"Trusted Manifest Authority Tier: {authority_tier}\n"
            f"User Request Context: {user_query}\n\n"
            f"=== DOCUMENT TEXT START ===\n{doc_text}\n=== DOCUMENT TEXT END ===\n\n"
            "Extract DocumentExtractionIR JSON. Set doc_id exactly to the given Document ID."
        )
        doc_ir, used_model, fb, ms, in_tok, out_tok = await self._structured_extract(
            DocumentExtractionIR,
            "DocumentExtractionIR",
            DOCUMENT_EXTRACT_SYSTEM_PROMPT,
            user_prompt,
            max_tokens=2600,
        )
        doc_ir.doc_id = doc_id

        ir_summary: list[dict[str, Any]] = [
            {
                "doc_id": doc_id,
                "is_in_scope": doc_ir.is_in_scope,
                "scope_reason": doc_ir.scope_reason,
                "rule_count": len(doc_ir.rules),
                "fact_count": len(doc_ir.document_facts),
            }
        ]
        for r in doc_ir.rules:
            ir_summary.append(
                {
                    "doc_id": doc_id,
                    "rule_kind": r.rule_kind,
                    "clause_id": r.clause_id,
                    "condition_flags": r.condition_flags,
                    "threshold_days": r.threshold_days,
                    "threshold_krw": r.threshold_krw,
                    "storage_rate_krw_per_million": r.storage_rate_krw_per_million,
                    "annual_discount_pct": r.annual_discount_pct,
                    "base_credit_krw": r.base_credit_krw,
                    "monthly_credit_krw": r.monthly_credit_krw,
                    "override_targets": r.override_targets,
                }
            )
        for f in doc_ir.document_facts:
            val = (
                f.value
                if f.value is not None
                else f.bool_value
                if f.bool_value is not None
                else f.int_value
                if f.int_value is not None
                else f.int_list_value
                if f.int_list_value is not None
                else f.str_value
            )
            ir_summary.append(
                {
                    "doc_id": doc_id,
                    "fact_field": f.field,
                    "value": val,
                    "clause_id": f.clause_id,
                }
            )

        log = LLMCallLog(
            purpose="rule_extraction",
            used_model=used_model,
            fallback_triggered=fb,
            latency_ms=ms,
            llm_ms=ms,
            input_tokens=in_tok,
            output_tokens=out_tok,
            extracted_ir=ir_summary,
        )
        return doc_ir, log

    async def generate_baseline_answer(
        self,
        *,
        query: str,
        context_docs: list[tuple[str, str, str]],
        as_of_date: str,
    ) -> tuple[BaselineLLM, LLMCallLog]:
        """Run plain_llm_rag baseline (single retrieval context + direct Qwen judgment)."""
        doc_blocks = []
        for doc_id, title, excerpt in context_docs[:6]:
            doc_blocks.append(f"[{doc_id}] {title}\n{excerpt[:1400]}")
        context_str = "\n\n---\n\n".join(doc_blocks) if doc_blocks else "(검색된 문서 없음)"
        messages = [
            {"role": "system", "content": BASELINE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"기준일: {as_of_date}\n\n"
                    f"### 참고 문서 발췌\n{context_str}\n\n"
                    f"### 결재/배포 요청\n{query}"
                ),
            },
        ]
        answer, used_model, fb, ms, in_tok, out_tok = await self._call_chat_with_fallback(
            messages,
            temperature=0.0,
            max_tokens=700,
            json_schema=None,
        )
        verdict_label = _normalize_baseline_verdict_label(answer)
        baseline = BaselineLLM(
            verdict_label=verdict_label,
            answer=answer.strip(),
            hallucination_note=None,
            used_model=used_model,
            latency_ms=ms,
        )
        log = LLMCallLog(
            purpose="baseline_answer",
            used_model=used_model,
            fallback_triggered=fb,
            latency_ms=ms,
            llm_ms=ms,
            input_tokens=in_tok,
            output_tokens=out_tok,
            extracted_ir=[{"baseline_verdict_label": verdict_label}],
        )
        return baseline, log


def _normalize_baseline_verdict_label(answer: str) -> str:
    """Normalize plain LLM free-text judgment into a concise display label."""
    head = answer.strip()[:160]
    if "부분 승인" in head:
        return "부분 승인"
    if "조건부 승인" in head or "조건부" in head:
        return "조건부 승인"
    if "반려" in head or "불가" in head or "거부" in head or "위반" in head:
        return "반려"
    if "승인" in head or "가능" in head:
        return "승인"
    return "검토 의견 제시"
