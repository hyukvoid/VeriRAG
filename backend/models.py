"""Strict Pydantic v2 models for VeriRAG HTTP API (API_CONTRACT.md v1.1 SSOT) and Generic Typed IR."""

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


PolicyCategory = Literal[
    "security",
    "privacy",
    "finance",
    "finance_amendment",
    "ai_governance",
    "approval",
    "admin",
    "network",
    "informal_email",
    "informal_chat",
]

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


# ============================================================================
# 3. Verify Request & Response Models (API_CONTRACT.md §4)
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
    purpose: Literal["request_parsing", "rule_extraction", "baseline_answer"]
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
# 4. Generic Typed IR Models (Zero-Hardcoding Internal Domain IR)
# ============================================================================

ApprovalSource = Literal[
    "ciso_written_electronic",
    "department_head_email",
    "messenger_chat",
    "verbal_consensus",
    "none",
    "unknown",
]


class RequestIR(BaseModel):
    """Generic structured facts extracted from user query (no scenario-specific fields)."""

    region: Optional[Literal["overseas", "domestic", "unknown"]] = None
    is_overseas_region: Optional[bool] = None
    billing_cycle: Optional[Literal["monthly", "annual", "unknown"]] = None
    is_annual_commitment: Optional[bool] = None
    requested_retention_days: Optional[int] = None
    daily_records: Optional[int] = None
    base_monthly_infra_krw: Optional[int] = None
    split_amounts_krw: list[int] = Field(default_factory=list)
    has_pii: Optional[bool] = None
    is_encrypted: Optional[bool] = None
    is_ai_service: Optional[bool] = None
    is_marketing_dept: Optional[bool] = None
    has_kr_mirroring: Optional[bool] = None
    approval_source: Optional[ApprovalSource] = None
    waiver_valid_until: Optional[str] = None
    waiver_is_expired: Optional[bool] = None
    referenced_ids: list[str] = Field(default_factory=list)
    search_keywords: list[str] = Field(default_factory=list)


RuleKind = Literal[
    "min_retention",
    "max_retention",
    "overseas_conditional_exception",
    "audit_threshold",
    "billing_formula",
    "billing_amendment",
    "waiver_extension",
    "authority_requirement",
    "split_billing_aggregation",
]


class GenericRuleIR(BaseModel):
    """Generic typed policy rule extracted from a document chunk/text."""

    rule_kind: RuleKind
    clause_id: str
    raw_quote: str
    condition_flags: list[str] = Field(default_factory=list)
    operator: Optional[Literal["gte", "lte", "gt", "lt", "eq"]] = None
    threshold_days: Optional[int] = None
    threshold_krw: Optional[int] = None
    threshold_records: Optional[int] = None
    storage_rate_krw_per_million: Optional[int] = None
    annual_discount_pct: Optional[int] = None
    base_credit_krw: Optional[int] = None
    monthly_credit_krw: Optional[int] = None
    monthly_credit_ratio_pct: Optional[int] = None
    override_targets: list[str] = Field(default_factory=list)
    effective_from: Optional[str] = None
    valid_until: Optional[str] = None
    requires_kr_mirroring: Optional[bool] = None
    requires_formal_ciso_approval: Optional[bool] = None
    highlight_tag: Literal["CONFLICT", "SUPPORT", "AMENDMENT", "CONDITION"] = "SUPPORT"


class DocumentFactIR(BaseModel):
    """Fact asserted inside a retrieved document (e.g., email/chat/waiver)."""

    field: Literal[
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
    value: Optional[Any] = None
    bool_value: Optional[bool] = None
    int_value: Optional[int] = None
    int_list_value: Optional[list[int]] = None
    str_value: Optional[str] = None
    clause_id: str
    raw_quote: str

    @model_validator(mode="before")
    @classmethod
    def _coerce_generic_value(cls, data: Any) -> Any:
        if isinstance(data, dict) and "value" in data and data["value"] is not None:
            v = data["value"]
            patched = dict(data)
            if isinstance(v, bool) and patched.get("bool_value") is None:
                patched["bool_value"] = v
            elif isinstance(v, int) and not isinstance(v, bool) and patched.get("int_value") is None:
                patched["int_value"] = v
            elif isinstance(v, list) and patched.get("int_list_value") is None:
                patched["int_list_value"] = [int(x) for x in v if isinstance(x, (int, float))]
            elif isinstance(v, str) and patched.get("str_value") is None:
                patched["str_value"] = v
            return patched
        return data


class DocumentExtractionIR(BaseModel):
    """Output of Qwen rule + fact extraction for a single document."""

    doc_id: str
    is_in_scope: bool
    scope_reason: str
    rules: list[GenericRuleIR] = Field(default_factory=list)
    document_facts: list[DocumentFactIR] = Field(default_factory=list)


class ValidatedRule(GenericRuleIR):
    """Rule verified against verbatim/normalized document quote and manifest authority."""

    tracking_id: str
    doc_id: str
    title: str
    authority_tier: AuthorityTier
    approves_exceptions: bool
    evidence_id: str
    quote_verified: bool
    effective_active: bool = True


class ValidatedFact(BaseModel):
    """Fact with provenance and authority tier."""

    field: str
    value: Any
    provenance: Literal["user_request", "official_document", "formal_waiver", "informal_document"]
    doc_id: Optional[str] = None
    clause_id: Optional[str] = None
    raw_quote: Optional[str] = None
    authority_tier: Optional[AuthorityTier] = None
    validation_status: Literal["VALID", "REJECTED_QUOTE", "UNTRUSTED_AUTHORITY"] = "VALID"
