// Field names copied verbatim from API_CONTRACT.md v1.1 §2–4 (do not rename).

export interface Health {
  status: 'ok' | 'degraded'
  synthetic_corpus: true
  autorag: { ok: boolean; version: string; indexed_count: number }
  llm: { ok: boolean; primary_model: string; fallback_models: string[] }
  z3: { ok: boolean; version: string }
}

export type AuthorityTier = 'OFFICIAL_POLICY' | 'FORMAL_WAIVER' | 'INFORMAL_EMAIL_CHAT'

export interface PolicyMeta {
  id: string
  filename: string
  title: string
  category: string
  authority_tier: AuthorityTier
  is_noise_candidate: boolean
  // Not in API_CONTRACT v1.1 (manifest-only today); used for the expired badge when present.
  effective_to?: string | null
}

export type PolicyStatusKind = 'CITED' | 'CONFLICT' | 'RE_SEARCHED' | 'FILTERED_NOISE' | 'UNUSED'

export interface PolicyStatus {
  doc_id: string
  status: PolicyStatusKind
  reason: string
  retrieval_round: 0 | 1 | 2 | null
}

export interface BaselineLLM {
  verdict_label: string
  answer: string
  hallucination_note: string | null
  used_model: string
  latency_ms: number
}

export interface EvidenceCard {
  doc_id: string
  title: string
  clause: string
  excerpt: string
  highlight_tag: 'CONFLICT' | 'SUPPORT' | 'AMENDMENT' | 'CONDITION'
  evidence_id: string
}

export type SolverStatus = 'SAT' | 'UNSAT' | 'UNKNOWN'
export interface Range { min: number; max: number }

export interface CoreItem { tracking_id: string; doc_id: string; clause: string; constraint: string }
export interface Branch {
  assumption: Record<string, boolean>
  status: SolverStatus
  feasible_retention_range: Range | null
  budget_krw: number | null
}

export interface Z3Analysis {
  status: SolverStatus
  feasible_retention_range: Range | null
  unsat_core: CoreItem[]
  branches: Branch[]
  counterfactual: {
    available: boolean
    suggested_change: string | null
    calculated_budget_krw: number | null
    explanation: string
  }
  // NOT in API_CONTRACT v1.1 — proposed addition (raw SMT-LIB2 of the request_compatibility check). Rendered only if present.
  smt2?: string | null
}

export interface AutoragStep {
  round: 0 | 1 | 2
  trigger: 'initial' | 'unsat_core_conflict' | 'evidence_gap'
  command: string
  query: string
  top_k: number
  hits: { doc_id: string; evidence_id: string; section: string; score: number | null }[]
  elapsed_ms: number
}

export interface LlmCall {
  purpose: 'request_parsing' | 'rule_extraction' | 'baseline_answer'
  used_model: string
  fallback_triggered: boolean
  latency_ms: number
  input_tokens: number | null
  output_tokens: number | null
  extracted_ir: object[]
}

export interface Z3TraceRow {
  stage: 'fact_consistency' | 'policy_consistency' | 'request_compatibility' | 'repair'
  branch_id: string
  status: SolverStatus
  tracked_core_ids: string[]
  elapsed_ms: number
  backend: 'z3_wasm' | 'z3_python_sidecar'
}

export interface VerifyResponse {
  run_id: string
  run_mode: 'live' | 'mock'
  as_of_date: string
  verdict: 'REJECTED' | 'CONDITIONAL_APPROVAL' | 'APPROVED'
  ssot_verdict: 'COMPLIANT' | 'VIOLATION' | 'CONFLICT' | 'INDETERMINATE'
  verdict_label: string
  summary: string
  scope_notice: string
  baseline_llm: BaselineLLM | null
  policy_statuses: PolicyStatus[]
  evidence_cards: EvidenceCard[]
  z3_analysis: Z3Analysis
  execution_logs: { autorag_steps: AutoragStep[]; llm_calls: LlmCall[]; z3_trace: Z3TraceRow[] }
}

export interface StructuredError {
  code: string
  message: string
  phase?: string
  retriable: boolean
}

export type Mode = 'live' | 'mock'
