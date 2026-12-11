"""Strict Pydantic v2 models for VeriRAG HTTP API (API_CONTRACT.md v1.1 SSOT) and Generic Constraint AST."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ============================================================================
# 1. Error Envelope (API_CONTRACT.md §1.1)
# ============================================================================

class StructuredErrorBody(BaseModel):
    code: Literal[
        "INVALID_INPUT",
        "SOLVER_TIMEOUT",
        "CANCELLED",
        "RETRIEVAL_FAILED",
        "EXTRACTION_FAILED",
        "SOLVER_UNAVAILABLE",
        "BUDGET_EXHAUSTED",
        "NOT_FOUND",
    ]
    message: str
    phase: str
    retriable: bool = False


class ErrorEnvelope(BaseModel):
    error: StructuredErrorBody


# ============================================================================
# 2. Health & Policies Endpoints (API_CONTRACT.md §2, §3)
# ============================================================================

class AutoRAGHealth(BaseModel):
    ok: bool
    version: str
    indexed_count: int


class LLMHealth(BaseModel):
    ok: bool
    primary_model: str
    fallback_models: list[str]


class Z3Health(BaseModel):
    ok: bool
    version: str


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    synthetic_corpus: Literal[True] = True
    autorag: AutoRAGHealth
    llm: LLMHealth
    z3: Z3Health


PolicyCategory = str

AuthorityTier = Literal["OFFICIAL_POLICY", "FORMAL_WAIVER", "INFORMAL_EMAIL_CHAT"]


class PolicyMeta(BaseModel):
    id: str
    filename: str
    title: str
    category: PolicyCategory
    authority_tier: AuthorityTier
    is_noise_candidate: bool


class ManifestEntry(PolicyMeta):
    effective_from: Optional[str] = None
    effective_to: Optional[str] = None
    approves_exceptions: bool = False
    synthetic: bool = True


class PoliciesResponse(BaseModel):
    policies: list[PolicyMeta]


class PolicyUploadResponse(BaseModel):
    doc_id: str
    filename: str
    title: str
    authority_tier: AuthorityTier
    indexed_count: int
    index_ok: bool = True


# ============================================================================
# 3. Verify Request & Response Models (API_CONTRACT.md §4 — 100% Preserved)
# ============================================================================

class VerifyRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, max_length=4000)
    include_baseline: bool
    as_of_date: Optional[str] = None

    @field_validator("query")
    @classmethod
    def strip_query(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("query must be a non-empty string")
        return cleaned

    @field_validator("as_of_date")
    @classmethod
    def validate_iso_date(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        import re
        from datetime import date

        if not re.match(r"^\d{4}-\d{2}-\d{2}$", v):
            raise ValueError("as_of_date must be YYYY-MM-DD")
        date.fromisoformat(v)
        return v


class BaselineLLM(BaseModel):
    verdict_label: str
    answer: str
    hallucination_note: Optional[str] = None
    used_model: str
    latency_ms: int


class PolicyStatus(BaseModel):
    doc_id: str
    status: Literal["CITED", "CONFLICT", "RE_SEARCHED", "FILTERED_NOISE", "UNUSED"]
    reason: str
    retrieval_round: Optional[Literal[0, 1, 2]] = None


class EvidenceCard(BaseModel):
    doc_id: str
    title: str
    clause: str
    excerpt: str
    highlight_tag: Literal["CONFLICT", "SUPPORT", "AMENDMENT", "CONDITION"]
    evidence_id: str


class RetentionRange(BaseModel):
    min: int
    max: int


class CoreItem(BaseModel):
    tracking_id: str
    doc_id: str
    clause: str
    constraint: str


class Branch(BaseModel):
    assumption: dict[str, bool]
    status: Literal["SAT", "UNSAT", "UNKNOWN"]
    feasible_retention_range: Optional[RetentionRange] = None
    budget_krw: Optional[int] = None


class Counterfactual(BaseModel):
    available: bool
    suggested_change: Optional[str] = None
    calculated_budget_krw: Optional[int] = None
    explanation: str


class Z3Analysis(BaseModel):
    status: Literal["SAT", "UNSAT", "UNKNOWN"]
    feasible_retention_range: Optional[RetentionRange] = None
    unsat_core: list[CoreItem]
    branches: list[Branch]
    counterfactual: Counterfactual
    smt2: str = ""


class AutoRAGHit(BaseModel):
    doc_id: str
    evidence_id: str
    section: str
    score: Optional[float] = None


class AutoRAGStep(BaseModel):
    round: Literal[0, 1, 2]
    trigger: Literal["initial", "unsat_core_conflict", "evidence_gap"]
    command: str
    query: str
    top_k: int
    hits: list[AutoRAGHit]
    elapsed_ms: int
    rerank_applied: bool = False
    feedback_command: Optional[str] = None


class LLMCallLog(BaseModel):
    purpose: Literal["request_parsing", "rule_extraction", "baseline_answer", "ast_self_repair"]
    used_model: str
    fallback_triggered: bool
    latency_ms: int
    llm_ms: int
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    extracted_ir: list[dict[str, Any]] = Field(default_factory=list)


class Z3TraceEntry(BaseModel):
    stage: Literal["fact_consistency", "policy_consistency", "request_compatibility", "repair"]
    branch_id: str
    status: Literal["SAT", "UNSAT", "UNKNOWN"]
    tracked_core_ids: list[str]
    elapsed_ms: int
    z3_ms: int
    backend: Literal["z3_wasm", "z3_python_sidecar"] = "z3_python_sidecar"
    smt2: str = ""


class ExecutionLogs(BaseModel):
    autorag_steps: list[AutoRAGStep]
    llm_calls: list[LLMCallLog]
    z3_trace: list[Z3TraceEntry]


class VerifyResponse(BaseModel):
    run_id: str
    run_mode: Literal["live", "mock"] = "live"
    as_of_date: str
    verdict: Literal["REJECTED", "CONDITIONAL_APPROVAL", "APPROVED"]
    ssot_verdict: Literal["COMPLIANT", "VIOLATION", "CONFLICT", "INDETERMINATE"]
    verdict_label: str
    summary: str
    scope_notice: str
    baseline_llm: Optional[BaselineLLM] = None
    policy_statuses: list[PolicyStatus]
    evidence_cards: list[EvidenceCard]
    z3_analysis: Z3Analysis
    execution_logs: ExecutionLogs


# ============================================================================
# 4. Domain-Agnostic Constraint AST Schema (Zero Domain Hardcoding, Zero eval())
# ============================================================================

ASTOp = Literal[
    "and",
    "or",
    "not",
    "implies",
    "==",
    "!=",
    "<",
    "<=",
    ">",
    ">=",
    "+",
    "-",
    "*",
    "/",
    "sum",
    "ite",
    "var",
    "const",
]

ASTAuthority = Literal["OFFICIAL", "FORMAL_WAIVER", "INFORMAL"]
ASTVarType = Literal["Int", "Real", "Bool", "String"]
ASTVarRole = Literal["none", "primary_limit", "primary_cost", "unknown_condition"]
ASTProvenance = Literal[
    "user_request",
    "official_document",
    "formal_waiver",
    "informal_document",
    "derived",
]


class ASTNode(BaseModel):
    """Whitelisted recursive constraint AST node compiled directly to Z3 expressions."""

    op: ASTOp
    args: list[ASTNode] = Field(default_factory=list)
    name: Optional[str] = None
    value: Optional[Any] = None

    @model_validator(mode="before")
    @classmethod
    def _normalize_shorthand(cls, data: Any) -> Any:
        # Gracefully accept bare scalar constants inside args or {"var": "x"} / {"const": 5} shorthand
        if isinstance(data, (bool, int, float, str)):
            return {"op": "const", "value": data, "args": []}
        if isinstance(data, dict):
            if "op" not in data:
                if "var" in data and isinstance(data["var"], str):
                    return {"op": "var", "name": data["var"], "args": []}
                if "const" in data:
                    return {"op": "const", "value": data["const"], "args": []}
            # Normalize operator aliases
            op_val = data.get("op")
            if isinstance(op_val, str):
                alias_map = {
                    "eq": "==",
                    "neq": "!=",
                    "ne": "!=",
                    "lt": "<",
                    "lte": "<=",
                    "le": "<=",
                    "gt": ">",
                    "gte": ">=",
                    "ge": ">=",
                    "add": "+",
                    "sub": "-",
                    "mul": "*",
                    "div": "/",
                    "if": "ite",
                }
                low = op_val.strip().lower()
                if low in alias_map:
                    patched = dict(data)
                    patched["op"] = alias_map[low]
                    return patched
                if low != op_val and low in {
                    "and", "or", "not", "implies", "sum", "ite", "var", "const"
                }:
                    patched = dict(data)
                    patched["op"] = low
                    return patched
        return data


ASTNode.model_rebuild()


class ASTVariable(BaseModel):
    """Generic typed decision/fact variable in the unified Constraint AST."""

    name: str
    type: ASTVarType
    value: Optional[Any] = None
    mutable: bool = False
    role: ASTVarRole = "none"
    provenance: ASTProvenance = "user_request"
    description: str = ""

    @field_validator("provenance", mode="before")
    @classmethod
    def _normalize_provenance(cls, v: Any) -> str:
        s = str(v or "user_request").strip().lower()
        if s in ("user_request", "official_document", "formal_waiver", "informal_document", "derived"):
            return s
        if "informal" in s or "email" in s or "chat" in s or "kakao" in s or "memo" in s:
            return "informal_document"
        if "waiver" in s or "approval" in s:
            return "formal_waiver"
        if "official" in s or "policy" in s:
            return "official_document"
        if "deriv" in s or "calc" in s or "comput" in s:
            return "derived"
        return "user_request"


class ASTFact(BaseModel):
    """Factual constraint asserted from user request or operational evidence."""

    id: str
    source_doc: str = "user_request"
    clause: str = "요청 원문"
    raw_quote: str = ""
    authority: ASTAuthority = "OFFICIAL"
    expr: ASTNode
    summary: str = ""

    @field_validator("expr", mode="before")
    @classmethod
    def _parse_expr_str(cls, v: Any) -> Any:
        if isinstance(v, str):
            from backend.expr_parser import parse_infix_expr

            return parse_infix_expr(v)
        return v

    @field_validator("authority", mode="before")
    @classmethod
    def _normalize_auth(cls, v: Any) -> str:
        s = str(v or "OFFICIAL").strip().upper()
        if "WAIVER" in s:
            return "FORMAL_WAIVER"
        if "INFORMAL" in s or "EMAIL" in s or "CHAT" in s:
            return "INFORMAL"
        return "OFFICIAL"


class ASTRule(BaseModel):
    """Normative policy rule, formal defeasible waiver, or informal directive constraint."""

    id: str
    doc_id: str = "policy_pack"
    clause: str = ""
    raw_quote: str = ""
    authority: ASTAuthority = "OFFICIAL"
    expr: ASTNode
    when: Optional[ASTNode] = None
    overrides: list[str] = Field(default_factory=list)
    effective_from: Optional[str] = None
    valid_until: Optional[str] = None
    highlight_tag: Literal["CONFLICT", "SUPPORT", "AMENDMENT", "CONDITION"] = "SUPPORT"
    summary: str = ""

    @field_validator("expr", "when", mode="before")
    @classmethod
    def _parse_expr_str(cls, v: Any) -> Any:
        if isinstance(v, str):
            from backend.expr_parser import parse_infix_expr

            return parse_infix_expr(v)
        return v

    @field_validator("authority", mode="before")
    @classmethod
    def _normalize_auth(cls, v: Any) -> str:
        s = str(v or "OFFICIAL").strip().upper()
        if "WAIVER" in s:
            return "FORMAL_WAIVER"
        if "INFORMAL" in s or "EMAIL" in s or "CHAT" in s:
            return "INFORMAL"
        return "OFFICIAL"

    @field_validator("highlight_tag", mode="before")
    @classmethod
    def _normalize_tag(cls, v: Any) -> str:
        s = str(v or "SUPPORT").strip().upper()
        return s if s in ("CONFLICT", "SUPPORT", "AMENDMENT", "CONDITION") else "SUPPORT"


class DocAssessment(BaseModel):
    """Verifier scope assessment for each retrieved document."""

    doc_id: str
    is_in_scope: bool
    reason: str = ""


class UnifiedConstraintAST(BaseModel):
    """Complete domain-agnostic Constraint AST synthesized across all retrieved documents + user query."""

    doc_assessments: list[DocAssessment] = Field(default_factory=list)
    variables: list[ASTVariable] = Field(default_factory=list)
    facts: list[ASTFact] = Field(default_factory=list)
    rules: list[ASTRule] = Field(default_factory=list)
    missing_doc_queries: list[str] = Field(default_factory=list)
    search_keywords: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _unwrap_envelope(cls, data: Any) -> Any:
        if isinstance(data, dict) and "variables" not in data and "rules" not in data:
            if len(data) == 1:
                inner = next(iter(data.values()))
                if isinstance(inner, dict):
                    return inner
        return data
