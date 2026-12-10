# VeriRAG — Master Specification

> **Retrieve Evidence. Verify Logic. Resolve Conflicts.**

Status: **DESIGN FROZEN — v1.8** (Preflight Complete, No Service Code) | 2026-12-10
API/Server SSOT: `API_CONTRACT.md` (`docs/CONTRACTS.md` §1–3 Domain) | Sprint Plan: `EXECUTION_PLAN.md` | Sequential Plan: `IMPLEMENTATION_PLAN.md` | UI Spec: `UI_SPEC.md` | Requirements RTM: `CHECKLIST.md`

## 1. Mission
기업 IT 운영 담당자가 특정 로그 보관 요청을 검토할 때 검색된 정책의 충돌, 적용 범위, 예외 승인 및 근거 부족을 확인하도록 돕는 Neuro-Symbolic Retrieval Engine이다. AutoRAG의 확률적 의미 검증(Jev)을 외부 SMT 기반 형식 검증 계층(Z3)으로 확장하고, 논리적 모순의 UNSAT Core를 다음 실제 검색의 제어 신호로 사용한다. 자동 승인, 법적 적합성 보증, 모든 문서의 완전성 보증은 하지 않는다.

## 2. Research Question
동일한 문서 집합과 Qwen 모델에서 **1단계 일반 AI(`plain_llm_rag`: 단순 1회 검색+Qwen) → 2단계 `AutoRAG`(`autorag_agent`: 확률적 의미·인용 검증 `Jev`) → 3단계 `AutoRAG + VeriRAG`(`verirag`: 형식 검증 `Z3` + `UNSAT Core` 재검색)** 로 이어지는 계층 확장이 치명적 오승인(False Approval) 차단과 충돌 해결 정확성·추적성을 개선하는가? 우위를 사전 가정하지 않고 동일 코퍼스·사전 고정 `top_k` 조건에서 공정 비교 실험한다. 핵심 신규 기여는 **UNSAT Core(`PolicyRef`) → 구조화된 ConflictSignature → 실제 AutoRAG 재검색 → 근거·권한 검증 기반 규칙 재활성화 → 재검증 루프**다. 검색, 인덱싱, 기존 의미 검증(Jev) 자체는 AutoRAG의 기능으로 재사용하며 VeriRAG의 발명으로 주장하지 않는다.

## 3. Core Design Invariants (Binding)
1. **자유 변수 승인 금지**: 검증되지 않은 예외나 승인 사실(`has_approval`)을 Solver가 임의로 선택해서는 안 되며, 승인 사실 역시 승인 권한 문서·대상 리소스·유효기간·원문 인용이 검증되어야 채택된다(충돌하는 승인 사실도 임의 선택 금지).
2. **규칙 삭제·임의 선택 금지 및 참조 분리**: 내부 `rule_id`와 문서 간 참조 `PolicyRef`(`doc_code`, `clause_id`, `target_symbol`)를 분리하며, 복수 규칙 매칭 모호성·순환 참조·미존재 대상·충돌 예외 시 임의 선택이나 일괄 비활성화 없이 판단을 보류(`INDETERMINATE`)하고 모든 상태 전이 근거(`StateTransition`)를 보존한다.
3. **범위 한정 해석**: `SAT`를 현실의 사실성이나 정답 보장으로 해석하지 않는다(`COMPLIANT`는 검사된 규칙 집합과의 범위 한정 양립성).
4. **3단계 순차 검증 및 요청 격리**: 요청별 격리된 Solver에서 사실 일관성(`fact_consistency`)과 규칙 일관성(`policy_consistency`)을 통과한 후 요청 검증(`request_compatibility`)을 수행한다.
5. **정확한 Materiality 및 인용 무결성**: 숫자·단위·비교연산자·부정·어순을 보존하는 엄격한 인용 정규화만 허용(유사도 매칭 금지, 원본·정규화 인용 모두 보존)하며, 범위 밖(`OUT_OF_SCOPE`) 교란 문서는 `NOT_APPLICABLE`로 분리하되 범위 내/모호한 미지원·거부 규칙 및 LLM 저신뢰 규칙은 절대 숨기거나 임의 제외하지 않는다.
6. **실제 Core 기반 제어**: UNSAT Core가 실제 추가 `AutoRAGLite.retrieve` 호출의 제어 신호가 되어야 한다(단, 초기 검색만으로 충분한 근거가 확보된 경우 정상 Round-0 해결로 처리).
7. **유한 루프 및 증분 추출**: 추가 검색은 최대 2라운드(라운드당 최대 3쿼리)로 제한하며, 신규·변경 증거만 증분 배치 추출하고 동일 근거 재검색 또는 시그니처 반복 시 즉시 종료한다.
8. **완전한 출처 추적 및 혼합 방지**: 다중 청크 배치 추출에서도 각 규칙과 사실은 단일 `evidence_id`에 독립 귀속되며 문서 간 출처 혼합을 거부한다.
9. **보장 경계 명시**: 자연어 의미 검증(AutoRAG/Jev, Qwen 추출)의 확률적 특성과 형식 검증(Z3)의 결정론적 보장 범위를 `ScopeAndLimitations`에 명시 구분한다.
10. **기능 중복·미검증 옵션 및 하드코딩 금지**: 기존 AutoRAG 기능을 중복 구현하지 않으며, `backend/` 코드 내에 특정 시나리오명(`Project Alpha`), 특정 인물(`김 부장`), 고정 수치(`8640000`)에 의존하는 `if/else` 하드코딩을 절대 금지한다(모든 판정·예산·대안은 범용 IR과 Z3 `OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT` 술어로 동적 산출).

## 4. MVP Scope & Priorities
- **Domain**: 단일 리소스(`resource_id`)와 기준일(`as_of_date`)에 대한 감사·해외 PII·AI 로그 보관 정책 및 클라우드 변동 과금·약정 할인·부서 크레딧 연계 제약(`docs/CONTRACTS.md §2`의 정형 정수 `QF_LIA` 및 Boolean 화이트리스트 심볼).
- **P0 (Must-have)**: `@autorag/librarian` 실제 격리 인덱싱·검색(`createAutoRAGLite`), Phase 0 조기 통합 검증(실제 Qwen·구조화 출력·Thinking 제어·`AutoRAGAgent` `sllm` probe), `PolicyRef` 및 정형 `QF_LIA` 선형 산술 화이트리스트 Typed Rule IR(복합 의무·복수 조항 유예 `override_target_refs[]` 포함), 규칙·사실 통합 인용·권한 검증기, 결정론적 `PolicyRef` 오버라이드 활성화 엔진, 요청 격리 Z3 3단계 검증 + **Stage 4 허용 구간 및 반사실적 대안 탐색(`VerifyResult.repair_suggestions`)**, 증분 배치 추출 및 UNSAT Core 재검색 폐루프, 단일 화면 웹 대시보드, 15문항 3자 공정 벤치마크(`plain_llm_rag` vs `autorag_agent` vs `verirag`, **Type A 오승인 + Type B 불가능 대안 환각** 정식 지표 포함, `Project Alpha` 8개 규정 대표 클러스터 내장), README/3분 영상.
- **P1 (Post-P0 Enhancements)**: 양방향 함의 검사(`entailment`), 무재검색 ablation(`max_extra_rounds = 0`), 실행 기록 export, 선택적 SSE 스트리밍.
- **P2 (Post-P1 Extensions)**: `AutoRAGLite.recordReport` 연동, 추가 도메인, 최적화 기반 대안, LLM 단독 자기점검 대조군. P0/P1 완료 전 진행 금지.

## 5. Non-Goals
범용 법률 추론, 모델 학습, CAD, KV-cache, PCST/DPP, 자체 검색 엔진 구현, 자동 정책 승인, 계정·결제·분산 인프라, 복잡한 그래프 UI, 공식 AutoRAG 기능 복제, 의도적 baseline 약화 또는 사후 `top_k`/문서 조작.

## 6. Acceptance Criteria & Known Limits
- 실제 AutoRAG 호출, `top_k`, Qwen 모델 ID, `ExtractionMetrics`(호출 수·토큰·재시도·지연)를 기록하고 재검색 시 신규 증거 ID를 보여준다(초기 검색 해결 사례도 정상 기록).
- 충돌 사례에서 Solver UNSAT Core(`PolicyRef`)와 원문 출처가 연결되며, 단일 대상·권한·범위·시행일·대체 관계·승인이 모두 검증되어야만 활성 규칙이 `OVERRIDDEN`으로 전이된다.
- 미확인/무권한/충돌 승인, 모호한 다중 규칙 오버라이드, 순환 참조, 범위 모호 미지원 규칙, 문서 간 출처 혼합, API 실패 시 절대 `COMPLIANT`를 반환하지 않는다.
- 프로세스 수준에서 `AutoRAGLite`와 Z3 런타임 재초기화를 방지하되 요청 간 Solver 제약·규칙·사실·Trace를 완전 격리하고 종료 시 리소스를 정상 해제한다.
- 사전 확정된 평가 문항·정답·`top_k`로 실행한 벤치마크 결과와 실패·누락·연결 오류를 그대로 공개한다.

## 7. Architecture — 15 Modules (Responsibilities, I/O, Errors, Dependencies)

Standalone external extension over `@autorag/librarian` public boundaries. All data records and enums follow `docs/CONTRACTS.md` (SSOT).

| # | Module | Directory | Responsibility | Inputs | Outputs | Error States | Dependencies |
|---|---|---|---|---|---|---|---|
| 1 | **AutoRAG Retrieval Adapter** | `src/retrieval/` | Process-reused `AutoRAGLite` strictly confined to project corpus path (`AUTORAG_HOME`/`AUTORAG_WORKSPACE`), verified config options, graceful dispose | `corpus_id`, query, predeclared `top_k`, trigger tag | `RetrievalResult` (`Evidence[]` with `doc_code` & hash, verbatim `diagnostics`/`unsearched`) | `RETRIEVAL_FAILED`, `incomplete=true` | `@autorag/librarian/core`, `Typed Rule IR`, `Verification Trace` |
| 2 | **Qwen Semantic Parser** | `src/extraction/` | `evidence_id`-keyed multi-chunk batch & incremental extraction; verified structured-output/thinking flags; partial-failure isolated retry (≤1); `ExtractionMetrics` | New/changed `Evidence[]`, Registry schema, model limits | `RuleCandidate[]`, `DocumentFactCandidate[]`, unsupported spans, `ExtractionMetrics` | `EXTRACTION_FAILED` (preserves valid items on partial retry; rejects cross-doc mixing) | Qwen API client, `Canonical Symbol Registry`, `Typed Rule IR`, `Verification Trace` |
| 3 | **Canonical Symbol Registry** | `src/core/` | Normative whitelist of allowed symbols, types, value domains, and operator compatibility | Symbol/operator lookup requests | Typed symbol descriptors & validation predicates | `INVALID_INPUT` | None (pure leaf module) |
| 4 | **Typed Rule IR** | `src/core/` | Strict Zod schemas for `PolicyRef`, `RuleCandidate`, `DocumentFactCandidate`, `ValidatedRule`, `FactAssertion`, `Activation`, `StateTransition`, `VerifyResult` | Raw JSON / parsed objects | Validated immutable domain IR objects | Schema rejection error | `Canonical Symbol Registry` |
| 5 | **Evidence Validator** | `src/verification/` | Unified validation of `RuleCandidate[]` & `DocumentFactCandidate[]`: single `evidence_id` check, token-preserving quote normalization (`raw_quote`+`normalized_quote`), `manifest.json` authority/dates, `PolicyRef` binding, `scope_relevance` | Candidates, `Evidence[]`, trusted `manifest.json` | `ValidatedRule[]`, validated `FactAssertion[]` (`VALID \| REJECTED \| CONFLICTING`) | Rejects cross-doc quotes, fuzzy matches, altered numbers/negations, unauthorized approvals | `Typed Rule IR`, `Canonical Symbol Registry` |
| 6 | **Rule Activation Engine** | `src/verification/` | Fresh-per-round applicability (`OUT_OF_SCOPE`→`NOT_APPLICABLE`), deterministic `PolicyRef` override resolution, multi-rule ambiguity/cycle/conflict guards, ≤3 unknown branching, `StateTransition[]` | `ValidatedRule[]`, validated `FactAssertion[]`, request context | Branch contexts + `Activation[]` with full `transitions` | `OVERRIDE_AMBIGUOUS`, `override_cycle`, `override_conflict`, `excess_unknowns` → `INDETERMINATE` | `Typed Rule IR`, `Evidence Validator` |
| 7 | **Deterministic SMT Compiler** | `src/verification/` | Pure deterministic translation of `ACTIVE` rules, `retention_days >= 0`, validated facts, and Stage-3 `action` into tracked assertions | Branch `Activation[]`, `ValidatedRule[]`, `FactAssertion[]`, optional `action` | Tracked assertion bundle (`policy`, `assumption`, `action`, `domain`) | Fails closed on unsupported IR node | `Typed Rule IR`, `Canonical Symbol Registry`, `Rule Activation Engine` |
| 8 | **Z3 Verification Engine** | `src/verification/` | Reuses process Z3 runtime while creating a **fresh isolated `Solver` per check** for Stage 1 → Stage 2 → Stage 3 (`QF_LIA`) + Stage 4 feasible range & counterfactual contract repair (`repair_suggestions`, never mutating approvals/rules) | Tracked assertion bundle, `timeout_ms` | `SolverResult` (`SAT \| UNSAT \| UNKNOWN`, `tracked_core_ids`, `core_provenance`) + `RepairSuggestion[]` | `SOLVER_TIMEOUT` (`UNKNOWN`), `SOLVER_UNAVAILABLE` | `z3-solver` WASM (primary) or Python `z3-solver` stdio sidecar (fallback) |
| 9 | **UNSAT Core Analyzer** | `src/verification/` | Maps `policy`-kind Stage 2 UNSAT core IDs to `PolicyRef`s, source rules/quotes/symbols, and deterministic `ConflictSignature` | Stage 2 `SolverResult` (`UNSAT`), `ValidatedRule[]`, `Evidence[]` | `ConflictSignature` (`signature_hash`) | Non-policy core classification | `Typed Rule IR`, `Z3 Verification Engine` |
| 10 | **Conflict-Driven Retrieval Planner** | `src/retrieval/` | Builds ≤3 deduplicated queries/round from `ConflictSignature` (`PolicyRef`s/symbols) or missing facts; stops on ≤2 rounds or repeated evidence/signature | `ConflictSignature` or missing facts, history, budget | `RetrievalPlan` or explicit `STOP` | `BUDGET_EXHAUSTED` | `UNSAT Core Analyzer`, `Typed Rule IR` |
| 11 | **Verification Orchestrator** | `src/core/` | Per-run isolated state machine, `request_timeout_ms`, cancellation, incremental extraction cache by `(evidence_id, content_hash)`, immediate stop on unchanged evidence, fresh reactivation | `VerifyRequest`, `AbortSignal`, budget config | Isolated `VerifyResult` | `CANCELLED`, `BUDGET_EXHAUSTED`, fail-closed `INDETERMINATE` | Modules 1, 2, 5, 6, 7, 8, 9, 10, 12, 13 |
| 12 | **Decision Engine** | `src/verification/` | Aggregates branch `SolverResult`s, `IN_SCOPE`/`AMBIGUOUS` rule blockers, conflicting facts, and override diagnostics into final scoped verdict | Branch `SolverResult[]`, `ValidatedRule[]`, `FactAssertion[]`, `Activation[]`, diagnostics | `verdict` + `ScopeAndLimitations` | Fails closed to `INDETERMINATE` on any material blocker | `Typed Rule IR`, `Rule Activation Engine`, `Z3 Verification Engine`, `UNSAT Core Analyzer` |
| 13 | **Verification Trace** | `src/telemetry/` | Per-`run_id` isolated append-only `TraceEvent[]` recorder with recursive secret scrubbing | Phase events, `ExtractionMetrics`, timings, diagnostics | Isolated `TraceEvent[]` (zero secrets) | Non-fatal write warning logged explicitly | `Typed Rule IR` |
| 14 | **Web Dashboard & HTTP API** | `src/api/`, `web/src/` | `127.0.0.1` Hono API (with graceful shutdown) + single-page React/Vite inspection UI | HTTP requests / user inputs | Live JSON responses & read-only visual inspection | Structured HTTP `400`/`404`/`408`/`500` with `StructuredError` | `Verification Orchestrator`, `Verification Trace`, `Benchmark Runner` |
| 15 | **Benchmark Runner** | `benchmark/` | Runs frozen 15 cases & predeclared `top_k` across P0 3-way comparators (`plain_llm_rag`, `autorag_agent`, `verirag`); reports `false_approval_count`, accuracy, Round-0 vs Round-1+ resolutions, budgets & failures verbatim | Frozen corpus + `manifest.json` + frozen `cases.json` | `BenchmarkSummary` (`benchmark/results.json` & `benchmark/report.md`) | Records timeouts/API/baseline errors explicitly as incorrect + diagnostic | `Verification Orchestrator`, `@autorag/librarian` (`AutoRAGAgent`), `AutoRAG Retrieval Adapter` |

## 8. Directory Structure (Empty Skeleton Prepared in Phase -1)
- `src/core/`, `src/retrieval/`, `src/extraction/`, `src/verification/`, `src/api/`, `src/telemetry/`, `web/src/`, `data/policies/`, `benchmark/`, `tests/unit/`, `tests/integration/`, `tests/e2e/`

## 9. Runtime Stack, Resource Isolation & Anti-Hardcoding
- **Primary Stack (`API_CONTRACT.md` 확정)**: Backend Python `3.13.5` + **FastAPI** (`127.0.0.1:8000` loopback 전용) + PyPI `z3-solver` (`5.5.0.0`) + `@autorag/librarian` (`2.17.2`, Node 하위 프로세스 호출 및 실행 커맨드 기록) + OpenAI-compatible Qwen client + `pytest`; Frontend React + Vite + TypeScript (`UI_SPEC.md`).
- **Zero-Hardcoding & Authority Hierarchy**: `backend/`는 범용 Typed IR만 소비하며 Z3 일반 술어(`OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT`)로 비공식 이메일·메신저 승인 및 만료 예외, 분할 청구 우회를 동적 기각한다(Phase 2에서 미지의 변형 쿼리 2건 `pytest` 일반화 검증 필수).
- **Process Reuse + Request Isolation**: Z3 런타임 및 격리 AutoRAG 워크스페이스를 안전하게 재사용하되 매 `VerifyRequest`마다 독립 `Solver()`와 격리 상태·Trace를 생성하고 종료 시 정상 해제한다.

## 10. Gate-Based Serial Execution Plan

Project schedule and optional scope decisions are managed directly by the human owner. The coding agent executes `T0-01` → `T5-06` in `IMPLEMENTATION_PLAN.md` strictly by **Gate verification**, updating `CHECKLIST.md` and `STATUS.md` with real evidence after each task.

| Phase | Goal | Exit Gate & Required Evidence |
|---|---|---|
| **Phase 0: Early Integration, Runtime & Contract Freeze** | Verify live AutoRAGLite, Qwen (structured output/thinking), `AutoRAGAgent` (`sllm` probe), Z3 isolation, and freeze contracts | `T0-01`–`T0-06` verified; all live boundary probes recorded; `docs/CONTRACTS.md` frozen. |
| **Phase 1: Deterministic Formal Verification Core** | Implement Modules 3–9 & 12 with `PolicyRef` resolution, unified rule/fact validation, quote normalization, and per-request Solver isolation | `T1-01`–`T1-09` verified; all 16 Gate 1 unit & regression scenarios in `tests/unit/` pass with zero skips. |
| **Phase 2: Qwen, AutoRAG, Conflict-Driven Retrieval Integration** | Implement Modules 1, 2, 10, 11, 13 with batch/incremental extraction, cross-doc provenance guard, Round-0 direct & Round-1+ core-driven loops | `T2-01`–`T2-06` verified in live `tests/integration/` (core-driven resolution, Round-0 resolution, repeated-evidence stop, unresolved conflict, missing approval). |
| **Phase 3: Benchmark and Comparative Evaluation** | Author realistic 15–18 doc synthetic corpus, freeze 15 cases & `top_k`, run P0 3-way comparators (`plain_llm_rag`, `autorag_agent`, `verirag`) | `T3-01`–`T3-04` verified; pre-run freeze SHA recorded; 3-way `BenchmarkSummary`, budget disclosures, and failures saved verbatim. |
| **Phase 4: API and Verification Dashboard** | Implement localhost Hono API & read-only React/Vite dashboard with graceful shutdown | `T4-01`–`T4-03` verified; all 6 endpoints and UI panels render live isolated run data with zero verdict mutation. |
| **Phase 5: Integration QA and Reproducibility** | Typecheck, build, full adversarial & mandatory regression suite, browser E2E, secret/license audit, human review, README & 3-min demo | `T5-01`–`T5-06` verified; all P0 & `REQ-REG-01`–`REQ-REG-10` items backed by real evidence; human owner sign-off. |
