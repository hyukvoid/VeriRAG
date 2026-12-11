"""Qwen LLM client for domain-agnostic 1-Pass Unified Constraint AST synthesis and Z3 Self-Repair.

Fallback chain: qwen4-max -> qwen3.8-max -> glm-5.4 -> kimi-k3.
All structured calls use temperature=0 and strict Pydantic validation. Zero domain hardcoding.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import time
from typing import Any, Optional, Type, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from backend.config import QWEN_API_KEY, QWEN_BASE_URL, RUNTIME_LOG_DIR, get_model_chain

# Per-request BYOK override (strictly request-scoped in memory; never written to disk or logs)
_REQUEST_LLM_OVERRIDE: contextvars.ContextVar[Optional[dict[str, str]]] = contextvars.ContextVar(
    "verirag_request_llm_override",
    default=None,
)


def set_request_llm_override(
    *,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
) -> contextvars.Token[Optional[dict[str, str]]]:
    payload: dict[str, str] = {}
    if base_url and base_url.strip():
        payload["base_url"] = base_url.strip().rstrip("/")
    if api_key and api_key.strip():
        payload["api_key"] = api_key.strip()
    if model and model.strip():
        payload["model"] = model.strip()
    return _REQUEST_LLM_OVERRIDE.set(payload or None)


def reset_request_llm_override(token: contextvars.Token[Optional[dict[str, str]]]) -> None:
    _REQUEST_LLM_OVERRIDE.reset(token)

# Extraction diagnostics (raw LLM replies, finish_reason, per-key counts) -> .verirag-runtime/extract.log (git-ignored).
extract_log = logging.getLogger("verirag.extract")
if not extract_log.handlers:
    RUNTIME_LOG_DIR.mkdir(parents=True, exist_ok=True)
    _fh = logging.FileHandler(RUNTIME_LOG_DIR / "extract.log", encoding="utf-8")
    _fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    extract_log.addHandler(_fh)
    extract_log.setLevel(logging.INFO)
    extract_log.propagate = False
from backend.models import (
    BaselineLLM,
    LLMCallLog,
    UnifiedConstraintAST,
)

T = TypeVar("T", bound=BaseModel)


# Measured: without this explicit skeleton at the end of the user turn, qwen4-max (json_object mode) often
# answers with only the bare doc_assessments array; with it, it returns the full object.
class ScopeOnlyAST(ValueError):
    """The model returned only document-scope decisions (no rules) although some documents are in scope."""

    def __init__(self, assessments: list[Any], in_scope: list[str]):
        super().__init__(
            "Empty AST returned; top-level JSON must directly include 'doc_assessments', 'variables', 'facts', "
            "and 'rules' arrays with the in-scope documents' variables and rules."
        )
        self.assessments = assessments
        self.in_scope = in_scope


AST_OUTPUT_SKELETON = (
    "Respond with exactly one JSON object of this shape (fill every array; use [] only if truly empty):\n"
    '{"doc_assessments": [...], "variables": [...], "facts": [...], "rules": [...], '
    '"missing_doc_queries": [], "search_keywords": []}'
)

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

Return ONLY ONE compact JSON OBJECT (never a bare array, never wrapped in another key) whose top level directly contains ALL of `doc_assessments`, `variables`, `facts`, `rules` (use `[]` when empty) plus `missing_doc_queries`, `search_keywords`, matching:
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

    def _effective_config(self) -> tuple[str, str, list[str]]:
        """Resolve per-request BYOK headers over server .env defaults."""
        ov = _REQUEST_LLM_OVERRIDE.get() or {}
        base_url = (ov.get("base_url") or self.base_url or "").rstrip("/")
        api_key = ov.get("api_key") or self.api_key or ""
        if ov.get("model"):
            chain = [ov["model"]]
        elif ov.get("base_url") and ov.get("base_url") != self.base_url:
            chain = [self.model_chain[0]] if self.model_chain else ["gpt-4o-mini"]
        else:
            chain = self.model_chain
        # Local Ollama endpoints do not require a real API key
        if not api_key and base_url and ("127.0.0.1" in base_url or "localhost" in base_url):
            api_key = "local-ollama"
        return base_url, api_key, chain

    def _headers(self, api_key: Optional[str] = None) -> dict[str, str]:
        key = api_key if api_key is not None else self._effective_config()[1]
        return {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }

    async def health_check(self) -> tuple[bool, str]:
        base_url, api_key, chain = self._effective_config()
        primary = chain[0] if chain else ""
        if not base_url or not api_key or not primary:
            return False, primary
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
                f"{base_url}/chat/completions",
                headers=self._headers(api_key),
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
        start_model_idx: int = 0,
    ) -> tuple[str, str, bool, int, Optional[int], Optional[int]]:
        base_url, api_key, chain = self._effective_config()
        if not base_url or not api_key:
            raise RuntimeError("LLM_BASE_URL / LLM_API_KEY is not configured. Open API Settings to add your key.")

        last_err: Optional[Exception] = None
        candidates = chain[start_model_idx:] or chain
        for offset, model_id in enumerate(candidates):
            fallback_triggered = (start_model_idx + offset) > 0
            t0 = time.perf_counter()
            payload: dict[str, Any] = {
                "model": model_id,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            if model_id.startswith("qwen"):
                payload["enable_thinking"] = False
            # No response_format for AST extraction: measured with qwen4-max, json_object mode often returned only
            # the bare doc_assessments array (S1/S3, 8 docs: 4 of 6 runs) while plain mode + the output skeleton
            # returned the full object 6 of 6. _parse_json_resilient strips fences/<think> and Pydantic validates.

            try:
                resp = await self._client.post(
                    f"{base_url}/chat/completions",
                    headers=self._headers(api_key),
                    json=payload,
                )
                if resp.status_code == 400 and json_schema is not None:
                    payload.pop("enable_thinking", None)
                    resp = await self._client.post(
                        f"{base_url}/chat/completions",
                        headers=self._headers(api_key),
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
                self.last_finish_reason = choices[0].get("finish_reason")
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

        Only adopts objects that carry AST keys (variables / rules / doc_assessments), preferring the largest;
        a small inner dict (e.g. one doc_assessment item) is never returned as the AST.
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
            if isinstance(obj, (dict, list)):
                return obj
        except json.JSONDecodeError:
            pass

        decoder = json.JSONDecoder()
        if s.startswith("["):
            try:
                arr, _ = decoder.raw_decode(s, 0)
                if isinstance(arr, list):
                    return arr  # trailing text after a top-level array is ignored
            except json.JSONDecodeError:
                pass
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
            if isinstance(obj, dict) and ("variables" in obj or "rules" in obj or "doc_assessments" in obj) and (end - idx) > best_span:
                best_obj, best_span = obj, end - idx
            pos = end
        if best_obj is not None:
            return best_obj
        raise json.JSONDecodeError("No AST object (variables/rules/doc_assessments) found in LLM output", s, 0)

    @staticmethod
    def _normalize_ast_payload(obj: Any) -> Any:
        """Coerce common LLM shape drift into the top-level UnifiedConstraintAST object.

        - bare array of {doc_id, is_in_scope, ...} items -> {"doc_assessments": [...]}
        - one wrapper level such as {"result": {...}} / {"data": {...}} / {"ast": {...}} -> inner object
        - missing or non-list core keys -> []
        """
        core = ("doc_assessments", "variables", "facts", "rules")
        if isinstance(obj, list):
            items = [x for x in obj if isinstance(x, dict)]
            if items and all("doc_id" in x and "is_in_scope" in x for x in items):
                obj = {"doc_assessments": items}
            else:
                obj = {}
        if isinstance(obj, dict) and not any(k in obj for k in core):
            inner = [v for v in obj.values() if isinstance(v, dict) and any(k in v for k in core)]
            if len(inner) == 1:
                obj = inner[0]
        if not isinstance(obj, dict):
            return obj
        out = dict(obj)
        for k in core:
            if not isinstance(out.get(k), list):
                out[k] = []
        return out

    async def _structured_extract(
        self,
        model_cls: Type[T],
        schema_name: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 4096,
        *,
        attempts: int = 2,
        preset_assessments: Optional[list[Any]] = None,
        raise_scope_only: bool = False,
    ) -> tuple[T, str, bool, int, Optional[int], Optional[int]]:
        """Call LLM with temperature=0 and strict Pydantic validation (max 1 retry).

        preset_assessments: already-decided doc_assessments injected into the reply before validation.
        raise_scope_only: re-raise ScopeOnlyAST at once so the caller can use its retry for a focused prompt.
        """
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

        last_content = ""
        in_scope_hint = ""
        for attempt in range(attempts):
            if attempt == 1 and last_error is not None:
                messages = messages + [
                    # Show the model its own rejected reply so the retry completes it instead of repeating it.
                    {"role": "assistant", "content": last_content[:6000]},
                    {
                        "role": "user",
                        "content": (
                            f"Previous output was rejected: {str(last_error)[:400]}. {in_scope_hint}"
                            "Return ONE JSON OBJECT (not an array, not wrapped in another key) whose top level "
                            "directly contains all four arrays `doc_assessments`, `variables`, `facts`, `rules` "
                            "(use [] for any that are empty), plus `missing_doc_queries` and `search_keywords`. "
                            "Re-evaluate every provided document and include the variables, facts and rules "
                            "from the in-scope documents.\n" + AST_OUTPUT_SKELETON
                        ),
                    }
                ]
            content, used_model, fb, ms, it, ot = await self._call_chat_with_fallback(
                messages,
                temperature=0.0,
                max_tokens=max_tokens,
                json_schema=(schema_name, schema_dict),
                start_model_idx=min(attempt, max(0, len(self.model_chain) - 1)),
            )
            total_ms += ms
            last_content = content
            fallback_triggered = fallback_triggered or fb
            in_tok = (in_tok or 0) + (it or 0) if it is not None else in_tok
            out_tok = (out_tok or 0) + (ot or 0) if ot is not None else out_tok
            extract_log.info(
                "attempt=%d model=%s finish_reason=%s out_tokens=%s chars=%d head=%r tail=%r",
                attempt + 1, used_model, getattr(self, "last_finish_reason", None), ot, len(content),
                content[:300], content[-200:],
            )
            try:
                parsed_json = self._parse_json_resilient(content)
                if isinstance(parsed_json, dict):
                    extract_log.info(
                        "attempt=%d parsed top_keys=%s counts=%s",
                        attempt + 1, list(parsed_json.keys())[:12],
                        {k: (len(parsed_json[k]) if isinstance(parsed_json.get(k), list) else "missing")
                         for k in ("doc_assessments", "variables", "facts", "rules")},
                    )
                if model_cls is UnifiedConstraintAST:
                    parsed_json = self._normalize_ast_payload(parsed_json)
                    if preset_assessments is not None and isinstance(parsed_json, dict):
                        parsed_json["doc_assessments"] = preset_assessments
                validated = model_cls.model_validate(parsed_json)
                if isinstance(validated, UnifiedConstraintAST) and not validated.rules:
                    in_scope = [d.doc_id for d in validated.doc_assessments if d.is_in_scope]
                    # No rules is legitimate only when no document applies (every document out of scope).
                    if in_scope or not validated.doc_assessments:
                        if in_scope:
                            in_scope_hint = (
                                f"You only assessed document scope. In-scope documents: {', '.join(in_scope[:12])}. "
                                "Now extract their variables, facts and rules. "
                            )
                        extract_log.warning(
                            "attempt=%d empty AST: doc_assessments=%d in_scope=%s variables=%d rules=0",
                            attempt + 1, len(validated.doc_assessments), in_scope, len(validated.variables),
                        )
                        raise ScopeOnlyAST([d.model_dump() for d in validated.doc_assessments], in_scope)
                return validated, used_model, fallback_triggered, total_ms, in_tok, out_tok
            except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                extract_log.warning("attempt=%d rejected: %s: %s", attempt + 1, type(exc).__name__, str(exc)[:300])
                if raise_scope_only and attempt == 0 and isinstance(exc, ScopeOnlyAST) and exc.in_scope:
                    raise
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
        extract_log.info(
            "synthesize query_chars=%d docs=%s corpus_chars=%d",
            len(user_query), [(d["doc_id"], len(d["text"])) for d in documents], len(corpus_block),
        )
        user_prompt = (
            f"Evaluation Date (as_of_date): {as_of_date}\n\n"
            f"=== USER REQUEST ===\n{user_query}\n\n"
            f"=== RETRIEVED DOCUMENTS ({len(documents)}) ===\n{corpus_block}\n"
            + AST_OUTPUT_SKELETON
        )
        try:
            ast_obj, used_model, fb, ms, in_tok, out_tok = await self._structured_extract(
                UnifiedConstraintAST,
                "UnifiedConstraintAST",
                UNIFIED_AST_SYSTEM_PROMPT,
                user_prompt,
                max_tokens=8192,
                raise_scope_only=True,
            )
        except ScopeOnlyAST as scope:
            # Step 2 (the one allowed retry): keep the scope decisions, send only in-scope documents,
            # and ask for variables / facts / rules. Large multi-document prompts otherwise stop at scope.
            focused = [d for d in doc_sections if any(f"### DOCUMENT: {i} |" in d for i in scope.in_scope)]
            extract_log.info("two-step extraction: in_scope=%s focused_chars=%d", scope.in_scope, sum(map(len, focused)))
            focused_prompt = (
                f"Evaluation Date (as_of_date): {as_of_date}\n\n"
                f"=== USER REQUEST ===\n{user_query}\n\n"
                f"=== DOCUMENT SCOPE (already decided, keep as is) ===\n"
                f"{json.dumps(scope.assessments, ensure_ascii=False)}\n\n"
                f"=== IN-SCOPE DOCUMENTS ({len(focused)}) ===\n" + "\n---\n".join(focused) + "\n"
                "Now extract the variables, facts and rules from these in-scope documents and the user request.\n"
                + AST_OUTPUT_SKELETON
            )
            ast_obj, used_model, fb, ms, in_tok, out_tok = await self._structured_extract(
                UnifiedConstraintAST,
                "UnifiedConstraintAST",
                UNIFIED_AST_SYSTEM_PROMPT,
                focused_prompt,
                max_tokens=8192,
                attempts=1,
                preset_assessments=scope.assessments,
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
            "Return the corrected UnifiedConstraintAST JSON.\n" + AST_OUTPUT_SKELETON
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
