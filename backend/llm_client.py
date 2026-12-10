"""Qwen LLM client for domain-agnostic 1-Pass Unified Constraint AST synthesis and Z3 Self-Repair.

Fallback chain: qwen4-max -> qwen3.8-max -> glm-5.4 -> kimi-k3.
All structured calls use temperature=0 and strict Pydantic validation. Zero domain hardcoding.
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
    LLMCallLog,
    UnifiedConstraintAST,
)

T = TypeVar("T", bound=BaseModel)


UNIFIED_AST_SYSTEM_PROMPT = """You are a domain-agnostic neuro-symbolic compliance compiler front-end.
Given a user's compliance request, an evaluation date (`as_of_date`), and a set of retrieved company documents (each tagged with its trusted `doc_id` and `authority_tier`), synthesize ONE unified, self-consistent Constraint AST (`UnifiedConstraintAST`) that can be compiled directly into Z3 SMT expressions.

CRITICAL RULES (ZERO DOMAIN HARDCODING):
1. **Document Scope (`doc_assessments`)**:
   - Evaluate EVERY provided document and emit `{doc_id, is_in_scope, reason}`.
   - Mark `is_in_scope = false` if a document's topic is unrelated to the user's request (e.g., office Wi-Fi or travel expenses when the user asks about cloud log retention, OR cloud policies when the user asks about travel expenses or Wi-Fi).
   - For `INFORMAL_EMAIL_CHAT` documents (emails/Slack logs): mark `is_in_scope = true` ONLY if the user's request explicitly references an email, messenger/chat log, manager directive, split invoice, or past waiver, OR omits essential operational parameters that the informal log supplies. Do NOT mark informal threads in-scope for self-contained official policy requests!

2. **Unified Shared Symbol Table (`variables` — keep concise, ≤ 12 variables)**:
   - Define ONLY the essential symbolic variables needed to evaluate the request (do NOT create variables for fixed policy constants like `150000` or `180` — inline numeric constants directly inside `rules[].expr`!).
   - All facts and rules MUST share exact variable names from `variables` (zero naming drift!).
   - Allowed `type`: `"Int"`, `"Real"`, `"Bool"`, `"String"`.
   - Unify ALL currency amounts into integer Korean Won (`Int`, 원): e.g., 15만 원 -> 150000, 550만 원 -> 5500000, 1,000만 원 -> 10000000.
   - Unify ALL item/record counts into `Int`: e.g., 3만 건 -> 30000, 100만 건 -> 1000000.
   - Unify ALL dates into `Int` formatted as `YYYYMMDD` (e.g., 2026-12-10 -> 20261210) when compared inside AST expressions.
   - `value`:
     - Set `value` ONLY if explicitly stated in the user request or an in-scope operational document.
     - Set `value: null` for derived variables computed by a policy formula (e.g. total computed cost, derived boolean trigger like audit status) OR genuinely unknown prerequisites! NEVER guess unspecified values!
   - `mutable`:
     - Set `mutable: true` ONLY for user-adjustable decision choices in the request (e.g., contract commitment type, requested retention/usage duration, requested expense amount, device count).
     - Set `mutable: false` for immutable operational truths (e.g., data sensitivity, region, service type, employee rank, historical dates, derived formula outputs).
   - `role` (generic UI/solver projection tags):
     - `"primary_limit"`: AT MOST ONE `Int` variable representing the primary requested numeric quantity/duration (e.g. retention days, usage hours, lodging cost per night, device count) for which Z3 should compute a feasible `[min, max]` interval.
     - `"primary_cost"`: AT MOST ONE `Int` or `Real` variable representing the primary computed KRW budget/cost (if the domain involves KRW cost calculation).
     - `"unknown_condition"`: `Bool` variable with `value: null` that serves as a mandatory prerequisite (`when`) for an active `FORMAL_WAIVER` or conditional exception, so Z3 explores `{false, true}` branches.
     - `"none"`: all other variables.

3. **Compact Whitelisted Recursive AST Expressions (`expr` & `when`)**:
   - Allowed `op`: `"and"`, `"or"`, `"not"`, `"implies"`, `"=="`, `"!="`, `"<"`, `"<="`, `">"`, `">="`, `"+"`, `"-"`, `"*"`, `"/"`, `"sum"`, `"ite"`.
   - Use COMPACT leaf shorthand to keep JSON concise:
     - Variable reference: `{"var": "<variable_name>"}` (MUST match a name in `variables`)
     - Constant literal: bare JSON scalar directly inside `args` (`180`, `0.8`, `true`, `"annual"`)!
   - Example: `{"op": "implies", "args": [{"var": "is_audit"}, {"op": ">=", "args": [{"var": "days"}, 180]}]}`
   - `ite`: `{"op": "ite", "args": [<bool_cond>, <then_expr>, <else_expr>]}` — use for conditional formulas (discounts, credits, tiered caps) so flipping a mutable boolean dynamically recomputes in Z3!
   - `sum`: `{"op": "sum", "args": [<e1>, <e2>, ...]}` — use for summing split invoices/items!
   - Never use `eval`-like strings or custom function names. Keep `summary` and `reason` concise (1 short sentence). Omit null/empty optional keys.

4. **Facts (`facts`)**:
   - Do NOT duplicate a `mutable` variable's pinned `value` inside `facts` (the compiler automatically pins `variable.value` in Stage 3 and relaxes `mutable` variables in Stage 2 & Stage 4!).
   - Put relational/composite facts in `facts` (e.g., split invoice summation `effective_cost >= sum(part_a, part_b)` or `cumulative_count == daily_count * duration`).
   - Whenever an operational fact comes from a document (`source_doc != "user_request"`), copy `raw_quote` VERBATIM from that document.

5. **Rules (`rules` — keep strictly focused, ≤ 12 normative rules)** — Normative Clauses, Amendments, Waivers & Informal Directives:
   - Extract ONLY normative constraints relevant to verifying the user's request (skip unrelated background articles like purpose/general definitions/unrelated allowances).
   - Copy `raw_quote` VERBATIM from the document text (exact sentence/clause substring).
   - Encode conditional rules using `implies` (e.g. `condition => limit`) and formulas using `==` and `ite`.
   - **CRITICAL for disjunctive ("A or B") exceptions**: if a policy allows an exception when Condition A OR Condition B holds, ALWAYS include BOTH branches inside `{"op": "or", "args": [A, B]}`!
   - **CRITICAL for Amendments**: when an official amendment document modifies a base policy (e.g. reducing a credit for short-term/monthly contracts while keeping it for annual contracts, effective from a date), represent the combined effective formula cleanly (using `ite` on the contract boolean) OR set `overrides: ["<superseded_rule_id>"]` with `effective_from: "YYYY-MM-DD"`. Never emit two contradictory unconditional equations for the same variable!
   - **CRITICAL for `FORMAL_WAIVER` documents**: set `authority: "FORMAL_WAIVER"`, `valid_until: "YYYY-MM-DD"`, `effective_from: "YYYY-MM-DD"`, `when: <mandatory condition ASTNode>` (if any, e.g. domestic mirroring boolean), `overrides: ["<target_doc_id_1>", ...]`, and `expr: <the relaxed constraint valid under the waiver>`.
   - **CRITICAL for `INFORMAL_EMAIL_CHAT` documents** (when in-scope):
     - Extract concrete operational facts observed in the email/chat (actual region, billing cycle, split invoice amounts, missing prerequisites, expired waiver dates) into `variables` / `facts`.
     - If the email/chat claims an informal approval/exception (e.g. manager email sign-off, verbal agreement, reusing an expired waiver), emit it as an `ASTRule` with `authority: "INFORMAL"` (and `valid_until` if an expired waiver date is cited) so Z3's built-in Authority Hierarchy meta-rule explicitly blocks it! Never emit a `FORMAL_WAIVER` rule from an informal email/chat!

6. **Cross-Reference Re-Search Hints (`missing_doc_queries`)**:
   - If any in-scope document mentions an amendment, referenced policy code, or separate formal exception/waiver registry that is NOT in the provided document list, emit 1-2 short Korean search queries in `missing_doc_queries`. Otherwise `[]`.

Return ONLY compact valid JSON with top-level keys: `doc_assessments`, `variables`, `facts`, `rules`, `missing_doc_queries`, `search_keywords` matching:
- `doc_assessments`: `[{"doc_id": str, "is_in_scope": bool, "reason": str}]`
- `variables`: `[{"name": str, "type": "Int"|"Real"|"Bool"|"String", "value": scalar|null, "mutable": bool, "role": "none"|"primary_limit"|"primary_cost"|"unknown_condition", "provenance": "user_request"|"official_document"|"formal_waiver"|"informal_document"|"derived"}]`
- `facts`: `[{"id": str, "source_doc": str, "clause": str, "raw_quote": str, "authority": "OFFICIAL"|"FORMAL_WAIVER"|"INFORMAL", "expr": ASTNode, "summary": str}]`
- `rules`: `[{"id": str, "doc_id": str, "clause": str, "raw_quote": str, "authority": "OFFICIAL"|"FORMAL_WAIVER"|"INFORMAL", "expr": ASTNode, "when": ASTNode|null, "overrides": [str], "effective_from": "YYYY-MM-DD"|null, "valid_until": "YYYY-MM-DD"|null, "highlight_tag": "CONFLICT"|"SUPPORT"|"AMENDMENT"|"CONDITION", "summary": str}]`
- `missing_doc_queries`: `[str]`
- `search_keywords`: `[str]`."""


AST_REPAIR_SYSTEM_PROMPT = """You are a Z3 SMT AST debugger.
The previously generated `UnifiedConstraintAST` JSON failed Z3 compilation or type checking.
Fix ONLY the reported error (e.g., declare missing variable, fix Int/Real/Bool/String type mismatch, fix operator arity, remove illegal op) while preserving all policy rules, facts, verbatim `raw_quote`s, `mutable`/`role` flags, and `overrides`.
Return ONLY compact valid JSON with top-level keys: `doc_assessments`, `variables`, `facts`, `rules`, `missing_doc_queries`, `search_keywords` matching:
- `doc_assessments`: `[{"doc_id": str, "is_in_scope": bool, "reason": str}]`
- `variables`: `[{"name": str, "type": "Int"|"Real"|"Bool"|"String", "value": scalar|null, "mutable": bool, "role": "none"|"primary_limit"|"primary_cost"|"unknown_condition", "provenance": "user_request"|"official_document"|"formal_waiver"|"informal_document"|"derived"}]`
- `facts`: `[{"id": str, "source_doc": str, "clause": str, "raw_quote": str, "authority": "OFFICIAL"|"FORMAL_WAIVER"|"INFORMAL", "expr": ASTNode, "summary": str}]`
- `rules`: `[{"id": str, "doc_id": str, "clause": str, "raw_quote": str, "authority": "OFFICIAL"|"FORMAL_WAIVER"|"INFORMAL", "expr": ASTNode, "when": ASTNode|null, "overrides": [str], "effective_from": "YYYY-MM-DD"|null, "valid_until": "YYYY-MM-DD"|null, "highlight_tag": "CONFLICT"|"SUPPORT"|"AMENDMENT"|"CONDITION", "summary": str}]`
- `missing_doc_queries`: `[str]`
- `search_keywords`: `[str]`."""


BASELINE_SYSTEM_PROMPT = """당신은 사내 규정 준수 여부를 검토하는 일반 AI 어시스턴트입니다.
아래에 제공된 사내 문서 발췌 내용을 참고하여 사용자의 요청을 검토하고 한국어로 간결하게 답변하세요.
반드시 첫 문장에 [승인], [부분 승인], [조건부 승인], [반려] 중 하나의 판정을 명시하고, 반려나 조건부 승인이라면 가능한 대안을 제시하세요."""


class LLMClient:
    """Async OpenAI-compatible client for Qwen with model fallback and strict AST validation."""

    def __init__(self) -> None:
        self.base_url = QWEN_BASE_URL
        self.api_key = QWEN_API_KEY
        self.model_chain = get_model_chain()
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=10.0))

    async def aclose(self) -> None:
        await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    async def health_check(self) -> tuple[bool, str]:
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
        max_tokens: int = 4096,
        json_schema: Optional[tuple[str, dict[str, Any]]] = None,
    ) -> tuple[str, str, bool, int, Optional[int], Optional[int]]:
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
                # Use compact json_object mode for recursive AST schemas to avoid verbose null-field bloat;
                # strict validation is enforced via Pydantic model_validate immediately upon receipt.
                payload["response_format"] = {"type": "json_object"}

            try:
                resp = await self._client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                )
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
                raw_content = (choices[0].get("message") or {}).get("content")
                if isinstance(raw_content, list):
                    content = "".join(
                        p.get("text", "") if isinstance(p, dict) else str(p)
                        for p in raw_content
                    )
                else:
                    content = str(raw_content or "")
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
    def _parse_json_resilient(raw: str) -> Any:
        """Return the JSON object in an LLM reply, ignoring <think> blocks, code fences and trailing text.

        Prefers the largest top-level dict carrying AST keys; otherwise the first decodable dict.
        Never re-parses the whole tail, so text after the closing brace cannot cause "Extra data".
        """
        s = re.sub(r"<think>.*?</think>", "", raw, flags=re.S | re.I).strip()
        fence = re.search(r"```(?:json)?\s*(.*?)```", s, flags=re.S)
        if fence:
            s = fence.group(1).strip()
        # Strip stray trailing commas before ] or }
        s = re.sub(r",\s*([\]}])", r"\1", s)
        try:
            obj = json.loads(s)
            if isinstance(obj, list) and obj and isinstance(obj[0], dict) and isinstance(obj[0].get("text"), str):
                return LLMClient._parse_json_resilient(obj[0]["text"])
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass

        decoder = json.JSONDecoder()
        first_dict: Any = None
        best_obj: Any = None
        best_span = -1
        pos = 0
        while True:
            idx = s.find("{", pos)
            if idx == -1:
                break
            try:
                obj, end = decoder.raw_decode(s, idx)
            except json.JSONDecodeError:
                pos = idx + 1  # not a valid object here: try the next "{"
                continue
            if isinstance(obj, dict):
                if first_dict is None:
                    first_dict = obj
                if ("variables" in obj or "rules" in obj or "doc_assessments" in obj) and (end - idx) > best_span:
                    best_obj, best_span = obj, end - idx
            pos = end
        if best_obj is not None:
            return best_obj
        if first_dict is not None:
            return first_dict
        raise json.JSONDecodeError("No JSON object found in LLM output", s, 0)

    async def _structured_extract(
        self,
        model_cls: Type[T],
        schema_name: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 4096,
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

        for attempt in range(2):
            if attempt == 1 and last_error is not None:
                messages = messages + [
                    {
                        "role": "user",
                        "content": (
                            f"Previous output failed Pydantic validation: {str(last_error)[:400]}. "
                            "Fix the JSON structure and return ONLY valid JSON matching UnifiedConstraintAST."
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
                parsed_json = self._parse_json_resilient(content)
                validated = model_cls.model_validate(parsed_json)
                if (
                    isinstance(validated, UnifiedConstraintAST)
                    and not validated.doc_assessments
                    and not validated.variables
                    and not validated.rules
                ):
                    raise ValueError(
                        "Empty AST returned; top-level JSON must directly include "
                        "'doc_assessments', 'variables', 'facts', and 'rules' arrays."
                    )
                return validated, used_model, fallback_triggered, total_ms, in_tok, out_tok
            except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                last_error = exc
                continue

        raise RuntimeError(f"Structured AST extraction failed after retry: {last_error}")

    async def synthesize_unified_ast(
        self,
        *,
        user_query: str,
        as_of_date: str,
        documents: list[dict[str, str]],
    ) -> tuple[UnifiedConstraintAST, LLMCallLog]:
        """Single-pass synthesis of UnifiedConstraintAST from user query + all retrieved docs."""
        doc_sections = []
        for doc in documents:
            tier = doc["authority_tier"]
            ast_auth = "FORMAL_WAIVER" if tier == "FORMAL_WAIVER" else ("INFORMAL" if tier == "INFORMAL_EMAIL_CHAT" else "OFFICIAL")
            doc_sections.append(
                f"### DOCUMENT: {doc['doc_id']} | TITLE: {doc['title']} | "
                f"TRUSTED_AUTHORITY: {ast_auth} ({tier}) | "
                f"EFFECTIVE: {doc.get('effective_from') or 'unspecified'} ~ {doc.get('effective_to') or 'open'}\n"
                f"{doc['text']}\n"
            )
        corpus_block = "\n---\n".join(doc_sections)
        user_prompt = (
            f"Evaluation Date (as_of_date): {as_of_date}\n\n"
            f"=== USER REQUEST ===\n{user_query}\n\n"
            f"=== RETRIEVED DOCUMENTS ({len(documents)}) ===\n{corpus_block}\n"
            "Synthesize the complete UnifiedConstraintAST JSON now."
        )
        ast_obj, used_model, fb, ms, in_tok, out_tok = await self._structured_extract(
            UnifiedConstraintAST,
            "UnifiedConstraintAST",
            UNIFIED_AST_SYSTEM_PROMPT,
            user_prompt,
            max_tokens=8192,
        )

        ir_summary: list[dict[str, Any]] = [
            {
                "kind": "ast_overview",
                "variable_count": len(ast_obj.variables),
                "fact_count": len(ast_obj.facts),
                "rule_count": len(ast_obj.rules),
                "in_scope_docs": [d.doc_id for d in ast_obj.doc_assessments if d.is_in_scope],
                "out_of_scope_docs": [d.doc_id for d in ast_obj.doc_assessments if not d.is_in_scope],
            }
        ]
        for v in ast_obj.variables:
            ir_summary.append(
                {
                    "kind": "variable",
                    "name": v.name,
                    "type": v.type,
                    "value": v.value,
                    "mutable": v.mutable,
                    "role": v.role,
                    "provenance": v.provenance,
                }
            )
        for r in ast_obj.rules:
            ir_summary.append(
                {
                    "kind": "rule",
                    "id": r.id,
                    "doc_id": r.doc_id,
                    "clause": r.clause,
                    "authority": r.authority,
                    "overrides": r.overrides,
                    "valid_until": r.valid_until,
                    "summary": r.summary,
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
        return ast_obj, log

    async def repair_ast(
        self,
        *,
        broken_ast: UnifiedConstraintAST,
        error_message: str,
        as_of_date: str,
    ) -> tuple[UnifiedConstraintAST, LLMCallLog]:
        """Self-Repair 1-pass loop: pass exact Z3/AST compilation error back to Qwen for repair."""
        user_prompt = (
            f"Evaluation Date (as_of_date): {as_of_date}\n"
            f"Z3 / AST Compiler Error:\n{error_message}\n\n"
            f"Broken UnifiedConstraintAST JSON:\n{broken_ast.model_dump_json(indent=2)}\n\n"
            "Return the corrected UnifiedConstraintAST JSON."
        )
        repaired, used_model, fb, ms, in_tok, out_tok = await self._structured_extract(
            UnifiedConstraintAST,
            "UnifiedConstraintAST",
            AST_REPAIR_SYSTEM_PROMPT,
            user_prompt,
            max_tokens=8192,
        )
        log = LLMCallLog(
            purpose="ast_self_repair",
            used_model=used_model,
            fallback_triggered=fb,
            latency_ms=ms,
            llm_ms=ms,
            input_tokens=in_tok,
            output_tokens=out_tok,
            extracted_ir=[
                {
                    "kind": "self_repair",
                    "error": error_message[:300],
                    "repaired_variables": len(repaired.variables),
                    "repaired_rules": len(repaired.rules),
                }
            ],
        )
        return repaired, log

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
                    f"### 요청 원문\n{query}"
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
