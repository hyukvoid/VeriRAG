# VeriRAG — Sequential Implementation Plan

Version 1.8 | **DESIGN FROZEN** — Single-Agent Sequential Execution Baseline (aligned with `API_CONTRACT.md`, `UI_SPEC.md`, `EXECUTION_PLAN.md`; Code Starts After 13:00)
SSOT for API/Server Stack: `API_CONTRACT.md` (Python FastAPI `backend/` + PyPI `z3-solver` + `@autorag/librarian` subprocess + React/Vite `frontend/` + `pytest`; Domain: `docs/CONTRACTS.md` §1–3) | Requirements RTM: `CHECKLIST.md` | Live State: `STATUS.md`

---

## 1. Execution Principles

- **Strict Sequential Progression**: Execute Phase 0 → Phase 1 → Phase 2 → Phase 3 → Phase 4 → Phase 5 in exact Task ID order (`T0-01` → `T5-06`) along the acyclic dependency DAG below.
- **8-Step Per-Task Loop** (`AGENTS.md`):
  1. Confirm current Task ID (`STATUS.md` / `IMPLEMENTATION_PLAN.md`)
  2. Verify all predecessor Task IDs have passing evidence recorded
  3. Read referenced specification sections (never duplicate `docs/CONTRACTS.md`)
  4. Implement only the target module(s) without rebuilding verified prior modules
  5. Run target unit/integration/E2E tests and affected regression suites
  6. Update `CHECKLIST.md` (`REQ-G*`, `REQ-REL-*`, `REQ-REG-*`) with actual command/output/SHA evidence
  7. Update `STATUS.md` with changed files, commands, exit codes, and next Task ID
  8. Proceed autonomously to the next Task ID unless a major design change, frozen contract change, requirement reduction, unresolvable blocker, or policy-mandated owner review occurs
- **Priority Discipline**: Complete all **P0** tasks (including all `REQ-REG-01`–`REQ-REG-12` regression & generalization requirements) before starting **P1** tasks (`T1-10`, P1 part of `T3-05`, `T4-04`), and P1 before **P2** (`T2-07`, P2 part of `T3-05`).
- **Zero-Hardcoding & Stack Alignment (`API_CONTRACT.md` / `EXECUTION_PLAN.md`)**: Backend modules live in Python FastAPI (`backend/`) tested via `pytest` (superseding earlier Hono/Vitest backend paths while preserving exact Task IDs `T0-01`–`T5-06`). Never hardcode scenario names (`Project Alpha`), person names (`김 부장`), or output constants (`8640000`); compute all verdicts and numbers dynamically in Z3 from generic Qwen-extracted IR fields enforcing `OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT`.
- **No Unverified Flags**: Verify every AutoRAG, Qwen, Vitest, and Z3 option against the actual installed version/endpoint before enabling it.

---

## 2. Module Dependency DAG (Acyclic Verification)

```text
Layer 0: Canonical Symbol Registry (T1-01)
Layer 1: Typed Rule IR & Contracts Schemas (T1-02)
Layer 2: Evidence Validator (T1-03) | Verification Trace (T2-01)
Layer 3: Rule Activation Engine (T1-04) | AutoRAG Retrieval Adapter (T2-02) | Qwen Semantic Parser (T2-03)
Layer 4: Deterministic SMT Compiler (T1-05)
Layer 5: Z3 Verification Engine (T1-06)
Layer 6: UNSAT Core Analyzer (T1-07)
Layer 7: Decision Engine (T1-08) | Conflict-Driven Retrieval Planner (T2-04)
Layer 8: Verification Orchestrator (T2-05)
Layer 9: Benchmark Runner & Baseline Comparators (T3-03, T3-04)
Layer 10: Localhost Hono API & React/Vite Dashboard (T4-01, T4-02)
```

---

## Phase 0 — Early Integration, Runtime, Contract Freeze

### `T0-01` — Workspace Git, TypeScript & Vitest Sequential Skeleton
- **구현 목적**: Git 저장소, 비밀 차단 `.gitignore`, Node `>=24.0.0` ESM TypeScript, 그리고 Z3 메모리 경합을 방지하는 Vitest 실행 골격을 초기화한다.
- **선행 작업 및 의존 관계**: 소유자의 구현 시작 승인 (Phase -1 동결 상태).
- **참조할 기술 명세**: `AGENTS.md`, `AI_POLICY.md`, `SPEC.md §8–9`.
- **생성/수정 예정 모듈**: `.gitignore`, `package.json`, `tsconfig.json`, `vitest.config.ts` (서비스 코드 미작성).
- **입력 및 출력 계약**: 입력 없음 → 출력 Node 24 ESM 빌드·타입검사·테스트 러너 설정.
- **내부 처리 순서**: (1) `git init` 및 `.gitignore` 작성(`.env*`, `.autorag-runtime/`, `node_modules/`, `dist/`, `web/dist/`), (2) `package.json` 및 `tsconfig.json` 생성, (3) `T0-02` 설치 후 실제 설치된 `vitest` 버전의 공식 설정 스키마를 확인하여 Z3 테스트 단일 워커/순차 실행 옵션을 확정(미확인 플래그 추측 금지).
- **필수 예외 처리**: 비밀 파일 추적 차단; Node `<24.0.0` 감지 시 즉시 중단 보고.
- **테스트 방법**: `git status`, `node -v`, `npx tsc --noEmit`.
- **완료 판정 기준**: 추적 비밀 파일 0건, TS/Vitest 설정 오류 0건.
- **검증 증거**: `git status`, `node -v`, `tsc --noEmit` 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G0-01`.

### `T0-02` — Dependency Installation & `@autorag/librarian` Public API / Config Audit
- **구현 목적**: 핵심 의존성을 설치하고 `@autorag/librarian` 실제 버전, 공개 `.d.ts` 시그니처, 그리고 지원 설정(`CliConfig`: `"everything": false`, `minSync.embedder` 등)을 실측 확인한다.
- **선행 작업 및 의존 관계**: `T0-01`.
- **참조할 기술 명세**: `docs/AUTORAG_INTEGRATION.md §1–2, §6`, `SPEC.md §9`.
- **생성/수정 예정 모듈**: `package.json`, lockfile, `vitest.config.ts` (설치 버전 기준 확정), `docs/AUTORAG_INTEGRATION.md` (실측 기록).
- **입력 및 출력 계약**: npm 패키지 설치 → 실제 버전, `.d.ts` 시그니처(`createAutoRAGLite`, `AutoRAGLite`, `AutoRAGAgent`, `recordReport`), 검증된 `CliConfig` 및 Vitest 단일 워커 옵션.
- **내부 처리 순서**: (1) 패키지 설치, (2) `node_modules/@autorag/librarian/dist/*.d.ts`에서 메서드 시그니처 및 `CliConfig` 지원 키 확인(`"everything": false`, `minSync.embedder` 지원 여부 확인), (3) `node_modules/vitest` 타입 선언에서 단일 워커/순차 실행 옵션 확인 후 `vitest.config.ts` 반영, (4) `docs/AUTORAG_INTEGRATION.md §6` 기록.
- **필수 예외 처리**: 지원되지 않는 설정 키 추측 사용 금지; 공개 export 차이 발생 시 추측 호출 대신 문서·계약 먼저 동기화.
- **테스트 방법**: `.d.ts` 검사 + `npx tsc --noEmit` + ESM dynamic import 확인.
- **완료 판정 기준**: 실제 시그니처 및 지원 설정 옵션 확인 완료, 종료 코드 0.
- **검증 증거**: 설치 버전, 확인된 시그니처·옵션 목록(`STATUS.md`).
- **연결된 CHECKLIST.md ID**: `REQ-G0-02`.

### `T0-03` — Isolated `AutoRAGLite` Live Search, Memory Measurement & Lifecycle Check
- **구현 목적**: 프로젝트 격리 경로만 인덱싱하는 프로세스 재사용형 `AutoRAGLite`의 실제 검색, dense 임베더 메모리 사용량, 정상 해제(dispose)를 검증한다.
- **선행 작업 및 의존 관계**: `T0-02`.
- **참조할 기술 명세**: `docs/AUTORAG_INTEGRATION.md §1, §5–6`, `SPEC.md §9`.
- **생성/수정 예정 모듈**: `tests/integration/smoke-autorag.test.ts`.
- **입력 및 출력 계약**: `.autorag-runtime/smoke/` 격리 합성 문서 → 실제 `RetrievalResult[]` + `diagnostics` + 실측 메모리 사용량.
- **내부 처리 순서**: (1) `AUTORAG_HOME`/`AUTORAG_WORKSPACE`를 프로젝트 내부 격리 경로로 고정(`~/.autorag` 불변 검증) 및 `T0-02`에서 확인된 경우에만 `"everything": false` 설정, (2) 단일 `AutoRAGLite` 인스턴스로 `refresh()` 및 `retrieve()` 실행(반복 초기화 방지), (3) dense 임베더 초기화 성공 여부와 실제 프로세스/호스트 메모리 점유 확인(비호환 시 공식 지원 대체 설정 `"minSync": { "embedder": { "id": "none" } }` 검증 및 전환), (4) 테스트 종료 시 백그라운드 핸들 정리 확인.
- **필수 예외 처리**: 임의 상위 경로 인덱싱 차단; 초기화/메모리/바이너리 오류를 목업으로 은폐 금지.
- **테스트 방법**: `vitest run tests/integration/smoke-autorag.test.ts` (Live).
- **완료 판정 기준**: `~/.autorag` 미변경, 프로젝트 격리 문서만 인덱싱, 실제 `RetrievalResult[]` 반환, 리소스 정상 종료, 종료 코드 0.
- **검증 증거**: 실행 출력, 실측 메모리, 확정된 MinSync 설정(`STATUS.md`).
- **연결된 CHECKLIST.md ID**: `REQ-G0-03`.

### `T0-04` — Early Integration Gate: Live Qwen (Structured/Thinking) & `AutoRAGAgent` (`sllm` Probe)
- **구현 목적**: 실제 Qwen API 연결·구조화 출력·Thinking 제어 지원 여부뿐 아니라 **`AutoRAGAgent` provider 설정 및 `jev.backend: "sllm"` 초기 프로브(`searchDocuments`) 호환성**을 Phase 0에서 조기 확정한다(Phase 3으로 지연 금지).
- **선행 작업 및 의존 관계**: `T0-02`, `T0-03`.
- **참조할 기술 명세**: `docs/AUTORAG_INTEGRATION.md §2, §5–6`, `SPEC.md §4, §10`, `AI_POLICY.md`.
- **생성/수정 예정 모듈**: `tests/integration/smoke-early-integration.test.ts`.
- **입력 및 출력 계약**: 환경변수 Qwen 자격증명 + 격리 인덱스 → (a) Qwen 모델 컨텍스트/출력 제한·구조화 출력(`json_schema`/`json_object`)·Thinking 제어 지원 매트릭스, (b) `AutoRAGAgent.searchDocuments` + `jev.backend: "sllm"` 프로브 실측 결과.
- **내부 처리 순서**: (1) Qwen 기본 호출로 연결·실제 모델 ID·응답 지연·토큰 메타데이터 확인, (2) 구조화 출력 옵션 및 Thinking 비활성화 파라미터 지원 여부를 각각 실측(지원 확인된 옵션만 채택, 미지원 옵션 강제 사용 금지), (3) `AutoRAGAgent` provider(`models.json`/`AgentModelConfig`) 및 `jev.backend: "sllm"` 구성 후 `searchDocuments()` 1회 스모크 실행으로 초기 2문항 Jev probe 통과 여부 확인, (4) `T0-03`(`AutoRAGLite`) 및 `T0-05`(Z3)와 결합 가능성 확인.
- **필수 예외 처리**: 키/토큰 로그 노출 절대 금지; `AutoRAGAgent` probe 실패 시 원문 오류(`DecisionModelUnavailableError` 등)를 숨기지 않고 `STATUS.md`에 기록 및 필요시 소유자 에스컬레이션.
- **테스트 방법**: `vitest run tests/integration/smoke-early-integration.test.ts` (Live).
- **완료 판정 기준**: Qwen 연결·지원 파라미터 확정 및 `AutoRAGAgent` `sllm` 호환성 실측 완료(비밀 노출 0건).
- **검증 증거**: 실측 지원 매트릭스, `AutoRAGAgent` probe 결과 및 진단 코드, 종료 코드.
- **연결된 CHECKLIST.md ID**: `REQ-G0-04`.

### `T0-05` — Live Z3 Runtime Singleton, Per-Request Solver Isolation & Teardown Smoke
- **구현 목적**: Z3 런타임(`z3_wasm` 우선 / 비호환 시 `z3_python_sidecar`)을 프로세스당 1회만 초기화하되 개별 요청의 `Solver` 상태가 완전 격리되고 정상 해제됨을 검증한다.
- **선행 작업 및 의존 관계**: `T0-02`.
- **참조할 기술 명세**: `docs/CONTRACTS.md §3`, `SPEC.md §9`, `docs/FORMAL_SEMANTICS.md §5`.
- **생성/수정 예정 모듈**: `tests/unit/smoke-z3.test.ts` (필요 시 `src/verification/z3-sidecar/`).
- **입력 및 출력 계약**: 공유 Z3 런타임 위 2개의 독립 Solver 실행(Run A: `UNSAT` 모순 제약, Run B: `SAT` 정상 제약) → Run A는 정확한 `tracked_core_ids`, Run B는 오염 없는 `SAT` 반환 + 종료 시 리소스 해제.
- **내부 처리 순서**: (1) `z3-solver` `init()` 단일 인스턴스 초기화(반복 초기화 방지), (2) 독립 `Solver` 2개에서 `addAndTrack` + `unsatCore()` + `timeout` 및 상호 상태 비간섭 확인, (3) WASM 비호환 시에만 Python `3.13.5` + `z3-solver@5.5.0.0` stdio JSON-RPC 사이드카로 전환 및 프로세스 종료 시 자식 워커 정상 종료 검증.
- **필수 예외 처리**: 솔버 간 제약 오염 발생 시 불합격; 프로세스 종료 시 잔류 좀비 워커 차단.
- **테스트 방법**: `vitest run tests/unit/smoke-z3.test.ts` (Keyless, Real Z3).
- **완료 판정 기준**: 단일 런타임 재사용 + 요청 간 Solver 격리 + 추적 코어 추출 + 정상 해제 통과.
- **검증 증거**: 종료 코드 0, 선택된 `solver_backend`, 코어 ID 및 격리 테스트 통과 로그.
- **연결된 CHECKLIST.md ID**: `REQ-G0-05`, `REQ-REG-08`.

### `T0-06` — Gate 0 Contract Freeze & Runtime Parameter Calibration
- **구현 목적**: `T0-02`~`T0-05`의 조기 통합 실측 결과를 바탕으로 `docs/CONTRACTS.md` 시그니처, 배치 추출 크기, `request_timeout_ms`를 Gate 0 동결한다.
- **선행 작업 및 의존 관계**: `T0-03`, `T0-04`, `T0-05`.
- **참조할 기술 명세**: `docs/CONTRACTS.md`, `AGENTS.md`, `SPEC.md §10`.
- **생성/수정 예정 모듈**: `docs/CONTRACTS.md` (불가피한 변경 시만 소유자 승인 후 갱신), `CHECKLIST.md`, `STATUS.md`.
- **입력 및 출력 계약**: Phase 0 실측치 → 동결된 계약 버전, 검증된 Qwen 배치 상한, `request_timeout_ms`.
- **내부 처리 순서**: (1) 실측 시그니처와 `docs/CONTRACTS.md` 정합성 확인, (2) Qwen 컨텍스트/출력 한계 기반 배치 크기 및 `request_timeout_ms` 확정, (3) `CHECKLIST.md` Gate 0 전 항목 및 `STATUS.md` 갱신.
- **필수 예외 처리**: Gate 0 미통과 상태에서 Phase 1 진행 금지.
- **테스트 방법**: Gate 0 전체 테스트 재확인.
- **완료 판정 기준**: `REQ-G0-01`~`REQ-G0-06` 전원 증거 기록 완료.
- **검증 증거**: Gate 0 커맨드·출력·동결 버전·커밋 SHA.
- **연결된 CHECKLIST.md ID**: `REQ-G0-06`.

---

## Phase 1 — Deterministic Formal Verification Core

### `T1-01` — Canonical Symbol Registry (`QF_LIA` Integer & Boolean Whitelist)
- **구현 목적**: 화이트리스트 기반 정수 `QF_LIA` 심볼(`retention_days`, `daily_records_man`, `total_records_man`, `base_monthly_infra_krw_k`, `effective_monthly_budget_krw_k`) 및 11개 Boolean 심볼(`docs/CONTRACTS.md §2`)과 연산자·도메인 검증기를 구현한다.
- **선행 작업 및 의존 관계**: `T0-06` (내부 의존성 0개 — 순수 Leaf 모듈).
- **참조할 기술 명세**: `docs/CONTRACTS.md §2`, `docs/FORMAL_SEMANTICS.md §2`, `SPEC.md §7 #3`.
- **생성/수정 예정 모듈**: `src/core/symbol-registry.ts`, `tests/unit/symbol-registry.test.ts`.
- **입력 및 출력 계약**: `(symbol, operator, value, role)` → 검증 결과 또는 구조화 오류.
- **내부 처리 순서**: (1) `docs/CONTRACTS.md §2`의 정수(단위: 천 원 `krw_k`, 만 건 `man`) 및 Boolean 규범 심볼 등록, (2) 조건식 내 `retention_days` 차단 및 Boolean `eq`/`neq` 강제, (3) 정형 정책 파라미터(`storage_rate_per_man_krw_k`, `annual_discount_pct`, `promo_credit_krw_k`) 화이트리스트 및 음수·실수·모호한 단위·미등록 심볼 거부.
- **필수 예외 처리**: 허용 목록 외 심볼·연산자·타입 조합 및 자유 수식 문자열 전수 거부.
- **테스트 방법**: `vitest run tests/unit/symbol-registry.test.ts` (Keyless).
- **완료 판정 기준**: 정상/비정상 조합 100% 정확 판별.
- **검증 증거**: 단위 테스트 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G1-01`.

### `T1-02` — Typed Rule IR & SSOT Contract Schemas (`PolicyRef`, `QF_LIA`, `RepairSuggestion` & Benchmark Schemas)
- **구현 목적**: `docs/CONTRACTS.md` v1.7의 모든 레코드(`PolicyRef`, 복합 `Obligation` (`atomic`/`and`/`or` 깊이 ≤2, `policy_parameter`, `derived_trigger`), 복수 조항 유예 `override_target_refs[]`, `DocumentFactCandidate`, `FactAssertion`, `StateTransition`, `RepairSuggestion`, `ExtractionMetrics`, `BenchmarkSummary`)를 단일 Zod 스키마로 구현한다.
- **선행 작업 및 의존 관계**: `T1-01`.
- **참조할 기술 명세**: `docs/CONTRACTS.md §1–2`, `docs/FORMAL_SEMANTICS.md §2–3`, `SPEC.md §7 #4`.
- **생성/수정 예정 모듈**: `src/core/contracts.ts`, `src/core/rule-ir.ts`, `tests/unit/rule-ir.test.ts`.
- **입력 및 출력 계약**: 원시 JSON → 불변 도메인 IR 객체 또는 스키마 거부 오류(`INVALID_INPUT` 등).
- **내부 처리 순서**: (1) `.strict()` Zod 스키마 정의(미지 필드 및 원시 SMT 문자열 거부), (2) `RuleCandidate`는 내부 `rule_id`/ordinal을 받지 않고 `clause_id` 및 선택적 `override_target_ref: PolicyRef`만 수용, (3) `DocumentFactCandidate` 및 `FactAssertion`(`VALID | REJECTED | CONFLICTING`, `raw_quote`, `normalized_quote`) 정의, (4) ISO 달력 날짜 유효성 및 Tri-state(`UNKNOWN`을 `FALSE`로 변환 금지) 강제.
- **필수 예외 처리**: 내부 ID 추측 필드, 잘못된 날짜, 누락 `evidence_id`, 음수 `retention_days` 모두 거부.
- **테스트 방법**: `vitest run tests/unit/rule-ir.test.ts` (Keyless).
- **완료 판정 기준**: 모든 계약 레코드 검증 및 불법 입력 거부 통과.
- **검증 증거**: 단위 테스트 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G1-02`, `REQ-G1-04`.

### `T1-03` — Evidence Validator (Rules + Document Facts, Token-Preserving Quote Normalization & Materiality)
- **구현 목적**: `RuleCandidate`와 `DocumentFactCandidate` 모두에 대해 단일 출처 확인, 숫자·부정 보존 인용 정규화, `manifest.json` 권한·유효기간 검증, `PolicyRef` 부여, `scope_relevance` 분류를 수행한다.
- **선행 작업 및 의존 관계**: `T1-01`, `T1-02`.
- **참조할 기술 명세**: `docs/CONTRACTS.md §1–2`, `docs/FORMAL_SEMANTICS.md §2–3`, `SPEC.md §7 #5`.
- **생성/수정 예정 모듈**: `src/verification/evidence-validator.ts`, `tests/unit/evidence-validator.test.ts`.
- **입력 및 출력 계약**: `(RuleCandidate[], DocumentFactCandidate[], Evidence[], CorpusManifest, VerifyRequest context)` → `{ rules: ValidatedRule[], facts: FactAssertion[] }`.
- **내부 처리 순서**:
  1. **단일 출처 검증(문서 간 혼합 방지)**: 후보의 `evidence_id`가 현재 실행의 `Evidence[]`에 실재하고 인용이 정확히 **그 `evidence_id` 본문**에서 발견되는지 확인(배치 내 다른 문서 청크 인용 참조 시 `REJECTED`).
  2. **통제된 인용 정규화**: 마크다운 표식(`**`, `*`, `__`, `` ` ``, `#`, 불릿), 연속 공백/줄바꿈, 유니코드 따옴표만 정규화하되 **숫자·단위·비교 연산자·부정 표현·문장 어순은 완벽 보존**; 유사도 매칭 금지(정확한 연속 부분 문자열만 허용); `raw_quote`와 `normalized_quote` 모두 저장.
  3. **매니페스트 권한·날짜 및 `PolicyRef` 확정**: 신뢰된 `manifest.json`에서 `doc_code`, `authority_level`, `document_type`, 유효기간 조회; 내부 `rule_id`(`source_id + clause_id + ordinal`)와 `policy_ref`(`doc_code + clause_id + obligation.symbol`) 생성; 중복 청크의 권한 중복 합산 차단.
  4. **승인 및 사실 검증**: `has_approval = TRUE`는 승인 권한 문서(`approval_record` / `approves_exceptions`) + 대상 `resource_id` 일치 + `as_of_date` 유효기간 + 원문 인용이 모두 확인될 때만 `VALID` 채택(무권한/타리소스/만료 문서는 `REJECTED`); 검증된 사실 간 `TRUE` vs `FALSE` 충돌 시 임의 선택 없이 `CONFLICTING`으로 기록.
  5. **관련성(`scope_relevance`) 분류**: 매니페스트 날짜 또는 확정 `resource_scope`가 요청과 명백히 불일치하면 `OUT_OF_SCOPE`, 일치하면 `IN_SCOPE`, 불명확하면 `AMBIGUOUS`로 기록(LLM의 낮은 관련성 점수로 규칙 제외 금지).
- **필수 예외 처리**: 숫자/부정 변조 인용, 퍼지 일치, 타 청크 인용 혼합, 무권한 승인 문서, 충돌 승인 사실 전수 포착.
- **테스트 방법**: `vitest run tests/unit/evidence-validator.test.ts` (Keyless).
- **완료 판정 기준**: 규칙·사실 통합 검증, 인용 보존, 무권한 승인 거부, 충돌 사실 감지, 출처 혼합 거부, `scope_relevance` 분류 모두 통과.
- **검증 증거**: 단위 테스트 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G1-03`, `REQ-REG-03`, `REQ-REG-04`, `REQ-REG-05`, `REQ-REG-06`, `REQ-REG-07`.

### `T1-04` — Rule Activation Engine (`PolicyRef` Override Resolution, Ambiguity/Cycle Guard & Provenance)
- **구현 목적**: 라운드마다 처음부터 적용성(`OUT_OF_SCOPE`→`NOT_APPLICABLE`)과 결정론적 `PolicyRef` 오버라이드를 해석하고 모든 상태 전이 근거(`StateTransition[]`)를 보존한다.
- **선행 작업 및 의존 관계**: `T1-02`, `T1-03`.
- **참조할 기술 명세**: `docs/FORMAL_SEMANTICS.md §3–4`, `docs/CONTRACTS.md §1`, `SPEC.md §7 #6`.
- **생성/수정 예정 모듈**: `src/verification/rule-activation.ts`, `tests/unit/rule-activation.test.ts`.
- **입력 및 출력 계약**: `(ValidatedRule[], FactAssertion[], VerifyRequest)` → `{ branches: BranchActivationContext[], activations: Activation[], diagnostics: ActivationDiagnostics }`.
- **내부 처리 순서**:
  1. 매 라운드 처음부터 활성 집합 재구성(규칙 삭제 금지). `scope_relevance === "OUT_OF_SCOPE"` 규칙은 미지원 절이 있더라도 `NOT_APPLICABLE`로 분리하여 교란 문서에 의한 오기권 방지; `IN_SCOPE`/`AMBIGUOUS`의 `REJECTED`/`UNSUPPORTED` 규칙은 중요 차단 요소로 보존.
  2. `CONFLICTING` 사실 존재 시 임의 분기/선택 없이 `conflicting_facts` 진단 플래그 설정.
  3. 중요 `UNKNOWN` Boolean 사실 `<= 3`개면 최대 8개 분기 열거(`> 3`개면 `excess_unknowns` → 기권).
  4. 각 분기에서 활성 오버라이드 규칙의 `override_target_refs: PolicyRef[]` 각 항목을 독립적으로 조회(단일 조항 개정 및 `EX-2026-09` 같은 복수 조항 유예 모두 지원):
     - `|T| === 0`: 미존재 대상(`override_target_missing` → 기권)
     - `|T| > 1`: 다중 규칙 조항 모호성 — **임의 단건 선택 및 일괄 비활성화 모두 금지**, `OVERRIDE_AMBIGUOUS` 진단 설정
     - `|T| === 1`: 대상 규칙·매니페스트 상위 권한·적용 범위·시행일·명시적 대체 관계·조건(확인된 `has_approval = TRUE` 및 `has_kr_mirroring` 등 부가 조건) 모두 충족 시에만 해당 의무만 `OVERRIDDEN`으로 전이(과금 파라미터 개정도 동일 규칙 적용)
  5. 순환 참조(`override_cycle`) 및 동일 대상에 대한 충돌 복수 예외(`override_conflict`) 탐지.
  6. 모든 규칙의 초기→최종 전이와 근거 `evidence_id`를 `Activation.transitions`에 기록.
- **필수 예외 처리**: 모호한 다중 규칙 오버라이드, 미존재 대상, 순환 참조, 충돌 복수 예외, 미승인/무권한 오버라이드에서 임의 선택 절대 금지.
- **테스트 방법**: `vitest run tests/unit/rule-activation.test.ts` (Keyless).
- **완료 판정 기준**: `PolicyRef` 단일 매칭 성공 및 모호성·순환·충돌·비적용 교란 분리·전이 근거 보존 100% 통과.
- **검증 증거**: 단위 테스트 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G1-05`, `REQ-G1-06`, `REQ-G1-07`, `REQ-REG-01`, `REQ-REG-02`, `REQ-REG-04`, `REQ-REG-06`.

### `T1-05` — Deterministic SMT Compiler (`QF_LIA` Linear Arithmetic & Composite Obligations)
- **구현 목적**: 분기별 `ACTIVE` 규칙(원자 비교, 깊이 ≤2 `and`/`or` 복합 의무, `policy_parameter` 과금/할인/크레딧 정수 선형식, `derived_trigger` 함의), 도메인 제약(`retention_days >= 0`), 확인/분기 사실 및 요청 `action`을 결정론적 `QF_LIA` 추적 제약 번들로 컴파일한다.
- **선행 작업 및 의존 관계**: `T1-01`, `T1-02`, `T1-04`.
- **참조할 기술 명세**: `docs/FORMAL_SEMANTICS.md §2, §5`, `docs/CONTRACTS.md §1–3`, `SPEC.md §7 #7`.
- **생성/수정 예정 모듈**: `src/verification/smt-compiler.ts`, `tests/unit/smt-compiler.test.ts`.
- **입력 및 출력 계약**: `(BranchActivationContext, ValidatedRule[], VerifyRequest parameters, optional action)` → Stage 1/2/3 `TrackedAssertionBundle` (`rule_id`, `policy_ref`, `evidence_id` 바인딩).
- **내부 처리 순서**: (1) Stage 1(`domain` 비음수 + `assumption` + `total_records_man = daily_records_man * retention_days` + 일반 권한 위계 술어 `OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT`: 비공식 이메일/메신저/구두 교감 또는 만료 예외 `waiver_is_expired`는 `formal_ciso_approval == False` 강제), (2) Stage 2(Stage 1 + 정렬된 `ACTIVE` `policy` 의무: 분할 전표 합산 `sum(split_cost_items_krw_k)` 및 무오차 교차곱 선형 예산식 `100*(effective + credit) == (100 - discount_pct)*(base + total_records_man * rate)`, `derived_trigger`, 복합 `and`/`or` 의무 컴파일 — `action` 제외, **시나리오/인물/고정수치 하드코딩 분기 0건**), (3) Stage 3(Stage 2 + `action`), (4) 정렬 기반 결정론 보장.
- **필수 예외 처리**: 미지원 IR 노드 발견 시 즉시 fail-closed 오류; 부동소수점 사용 및 원시 LLM SMT 실행 경로 0건.
- **테스트 방법**: `vitest run tests/unit/smt-compiler.test.ts` (Keyless).
- **완료 판정 기준**: Stage 2 `action` 배제, 정수 선형 예산식 무오차 컴파일, 결정론 출력 확인.
- **검증 증거**: 단위 테스트 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G1-08`, `REQ-REG-11`.

### `T1-06` — Z3 Verification Engine (Isolated 3-Stage + P0 Stage 4 Feasible Range & Counterfactual Repair)
- **구현 목적**: 프로세스 수준에서 Z3 런타임을 재사용하면서 매 검증마다 격리된 `Solver`에서 Stage 1→2→3을 실행하고, 본 판정 이후 Stage 4 허용 보관일수 구간 및 반사실적 계약 대안(`RepairSuggestion[]`)을 산출한다.
- **선행 작업 및 의존 관계**: `T0-05`, `T1-02`, `T1-05`.
- **참조할 기술 명세**: `docs/CONTRACTS.md §1, §3`, `docs/FORMAL_SEMANTICS.md §5`, `SPEC.md §7 #8, §9`.
- **생성/수정 예정 모듈**: `src/verification/z3-engine.ts` (필요 시 `src/verification/z3-sidecar/`), `tests/unit/z3-engine.test.ts`.
- **입력 및 출력 계약**: `(TrackedAssertionBundle, timeout_ms, request_model)` → `SolverResult` + `RepairSuggestion[]` + `disposeSolverRuntime()`.
- **내부 처리 순서**: (1) 단일 Z3 런타임 핸들 획득, (2) 매 체크 신규 `Solver` 격리 및 `timeout_ms` 설정, (3) Stage 1→2→3 순차 검증 및 추적 코어 매핑, (4) **Stage 4 (P0)**: 본 판정을 변경하지 않고 (a) 현 약정 고정 하의 `retention_days` 허용 구간 `[min, max]`(Global UNSAT 시 `null`) 및 분기 조건(`conditional_on`) 산출, (b) 비적법 시 승인·규정 불변 상태에서 `is_annual_commitment`와 `retention_days`만 완화한 `counterfactual_commitment_repair` 해와 witness 산출, (5) `disposeSolverRuntime()` 정상 해제 지원.
- **필수 예외 처리**: Repair 단계가 본 판정이나 `has_approval`/규정을 절대 변경하지 못하도록 구조적 격리; 타임아웃→`UNKNOWN`, 동시 요청 오염 차단.
- **테스트 방법**: `vitest run tests/unit/z3-engine.test.ts` (Keyless, Real Z3 — 격리 및 3단계+Repair 검증 포함).
- **완료 판정 기준**: 3단계 순서, 추적 코어, Stage 4 허용 구간/Repair 불변성, 요청 격리 및 정상 해제 통과.
- **검증 증거**: 단위 테스트 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G1-09`, `REQ-REG-08`, `REQ-REG-11`.

### `T1-07` — UNSAT Core Analyzer
- **구현 목적**: Stage 2 `UNSAT` 코어에서 `policy` 추적 ID와 `PolicyRef`를 분리하여 원문 출처 및 결정론적 `ConflictSignature`를 산출한다.
- **선행 작업 및 의존 관계**: `T1-02`, `T1-06`.
- **참조할 기술 명세**: `docs/CONTRACTS.md §1`, `docs/FORMAL_SEMANTICS.md §5, §7`, `SPEC.md §7 #9`.
- **생성/수정 예정 모듈**: `src/verification/unsat-core-analyzer.ts`, `tests/unit/unsat-core-analyzer.test.ts`.
- **입력 및 출력 계약**: `(Stage 2 SolverResult, ValidatedRule[], Evidence[], resource_id)` → `ConflictSignature` (`core_rule_ids`, `core_policy_refs`, `signature_hash`).
- **내부 처리 순서**: (1) `kind === "policy"` 코어만 필터링, (2) 정렬된 `core_rule_ids`, `core_policy_refs`(`doc_code`, `clause_id`), `canonical_symbols`, `source_terms`, `missing_facts` 추출, (3) SHA-256 `signature_hash` 계산(검증 없는 minimality 주장 금지).
- **필수 예외 처리**: 비-정책 코어는 재검색 트리거에서 배제.
- **테스트 방법**: `vitest run tests/unit/unsat-core-analyzer.test.ts` (Keyless, Real Z3).
- **완료 판정 기준**: 입력 순서 무관 결정론적 `signature_hash` 및 `PolicyRef` 매핑 통과.
- **검증 증거**: 단위 테스트 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G1-10`.

### `T1-08` — Decision Engine
- **구현 목적**: 분기별 `SolverResult`, `IN_SCOPE`/`AMBIGUOUS` 차단 규칙, 충돌 승인 사실, 모호/순환 오버라이드 진단을 종합해 범위 한정 최종 판정을 내린다.
- **선행 작업 및 의존 관계**: `T1-02`, `T1-04`, `T1-06`, `T1-07`.
- **참조할 기술 명세**: `docs/FORMAL_SEMANTICS.md §1, §3, §6`, `docs/CONTRACTS.md §1`, `SPEC.md §7 #12`.
- **생성/수정 예정 모듈**: `src/verification/decision-engine.ts`, `tests/unit/decision-engine.test.ts`.
- **입력 및 출력 계약**: `(BranchSolverResults[], ValidatedRule[], FactAssertion[], Activation[], RetrievalDiagnostics, ActivationDiagnostics)` → `{ verdict, scope_and_limitations }`.
- **내부 처리 순서**: (1) Stage 1 `UNSAT`/스키마 오류→`INVALID_INPUT`, (2) 활성 규칙 0건→`INDETERMINATE`, (3) `OUT_OF_SCOPE` 교란 규칙은 차단 요소에서 제외하되, `IN_SCOPE`/`AMBIGUOUS` 거부·미지원 규칙, `CONFLICTING` 사실, `OVERRIDE_AMBIGUOUS`/미존재 대상/순환/충돌 예외, `UNKNOWN`/타임아웃, 불완전 검색, 분기 불일치 중 하나라도 있으면 `INDETERMINATE`, (4) 모든 분기 합의 및 커버리지 충족 시 `CONFLICT`/`VIOLATION`/`COMPLIANT` 산출(Round 0에서 해결된 경우도 즉시 정상 판정), (5) `ScopeAndLimitations` 생성.
- **필수 예외 처리**: 어떤 안전 차단 조건에서도 긍정 판정(`COMPLIANT`) 반환 불가; 비적용 교란 문서 때문에 정상 요청을 잘못 보류하지 않음.
- **테스트 방법**: `vitest run tests/unit/decision-engine.test.ts` (Keyless).
- **완료 판정 기준**: 모든 판정 분기·안전 차단·교란 분리 통과.
- **검증 증거**: 단위 테스트 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G1-11`, `REQ-REG-04`, `REQ-REG-06`, `REQ-REG-09`.

### `T1-09` — Gate 1 Deterministic Unit & Regression Suite (17 Scenarios incl. Project Alpha 3-Stage)
- **구현 목적**: `docs/FORMAL_SEMANTICS.md §9`의 17개 필수 결정론적 시나리오(Project Alpha `QF_LIA` 3단계: 1차 전역 UNSAT → 2차 `EX-2026-09` + `has_kr_mirroring` 분기 `d=180`/1,560만 원 → 3차 Repair `is_annual=TRUE` `d=60..90`/864만 원 포함)를 API 키 없이 실제 Z3로 검증하고 Gate 1을 통과한다.
- **선행 작업 및 의존 관계**: `T1-01`~`T1-08`.
- **참조할 기술 명세**: `docs/FORMAL_SEMANTICS.md §9`, `CHECKLIST.md` (`REQ-G1-12`, `REQ-REG-01`~`06`, `REQ-REG-08`, `REQ-REG-11`).
- **생성/수정 예정 모듈**: `tests/unit/formal-core-gate1.test.ts`.
- **입력 및 출력 계약**: `test-only in-memory fixture`로 라벨링된 17개 시나리오 → 정확한 구조적 판정·상태 전이·코어·`repair_suggestions`·격리·반복 결정론 확인.
- **내부 처리 순서**: (1) 17개 시나리오 전수 구현(Project Alpha 3단계 Keyless Z3 검증 포함), (2) `vitest run tests/unit` 전체 실행 및 `CHECKLIST.md`/`STATUS.md` 갱신.
- **필수 예외 처리**: skip 0건, 어설션 약화 금지.
- **테스트 방법**: `vitest run tests/unit` (Keyless, Real Z3).
- **완료 판정 기준**: `REQ-G1-01`~`REQ-G1-12` 및 관련 `REQ-REG-*` 단위 검증 100% 통과.
- **검증 증거**: `vitest run tests/unit` 통과 출력, 테스트 수, 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G1-12`, `REQ-REG-01`, `REQ-REG-02`, `REQ-REG-03`, `REQ-REG-04`, `REQ-REG-05`, `REQ-REG-06`, `REQ-REG-08`, `REQ-REG-11`.

### `T1-10` *(P1 — Post-P0)* — Entailment, Witness/Counterexample Models & Feasible Interval
- **구현 목적**: Stage 2 `SAT` 이후 양방향 함의 검사, witness/반례 모델, 활성 제약 기반 `retention_days` 허용 구간 계산을 구현한다.
- **선행 작업 및 의존 관계**: 전체 P0 완료(또는 소유자 지시) + `T1-06`, `T1-08`.
- **참조할 기술 명세**: `docs/FORMAL_SEMANTICS.md §5, §8`, `SPEC.md §4`.
- **생성/수정 예정 모듈**: `src/verification/entailment.ts`, `tests/unit/entailment.test.ts`.
- **입력 및 출력 계약**: Stage 2 `SAT` 컨텍스트 + claim `P` → 함의 상태 + 모델/허용 구간.
- **내부 처리 순서**: Stage 2 `SAT` 확인 → 격리 Solver에서 `¬P` 및 `P` 검사 → 허용 구간 계산.
- **필수 예외 처리**: Stage 2 불만족 시 실행 금지; 임의 모델을 최적으로 표기 금지.
- **테스트 방법**: `vitest run tests/unit/entailment.test.ts` (Keyless, Real Z3).
- **완료 판정 기준**: 함의·반례·허용 구간 정확도 통과.
- **검증 증거**: 단위 테스트 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G1-13`, `REQ-G1-14`.

---

## Phase 2 — Qwen, AutoRAG, Conflict-Driven Retrieval Integration

### `T2-01` — Per-Run Isolated Verification Trace (`src/telemetry/`)
- **구현 목적**: `run_id`별로 완전 격리된 `TraceEvent[]`와 `ExtractionMetrics`를 기록하고 비밀 문자열을 자동 마스킹한다.
- **선행 작업 및 의존 관계**: `T1-02`.
- **참조할 기술 명세**: `docs/CONTRACTS.md §1, §5`, `SPEC.md §7 #13`, `AI_POLICY.md`.
- **생성/수정 예정 모듈**: `src/telemetry/trace.ts`, `tests/unit/trace.test.ts`.
- **입력 및 출력 계약**: `(run_id, phase, round, details, diagnostic_code?)` → 요청 간 혼합 없는 격리 `TraceEvent[]`.
- **내부 처리 순서**: (1) `run_id`별 독립 버퍼 관리(동시 요청 간 트레이스 혼합 원천 차단), (2) 재귀 비밀 마스킹, (3) 조회 및 정리 인터페이스 구현.
- **필수 예외 처리**: 비밀 누출 0건, 타 `run_id` 이벤트 혼입 0건.
- **테스트 방법**: `vitest run tests/unit/trace.test.ts` (Keyless — 동시 2개 `run_id` 비혼합 검증 포함).
- **완료 판정 기준**: 단조 순번, `run_id` 격리, 비밀 마스킹 통과.
- **검증 증거**: 단위 테스트 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G2-05`, `REQ-REG-08`.

### `T2-02` — AutoRAG Retrieval Adapter (Process Singleton, Confined Path & Dispose)
- **구현 목적**: 프로젝트 격리 문서 경로만 인덱싱하는 프로세스 재사용형 `AutoRAGLite` 어댑터와 정상 종료(`dispose`) 훅을 구현한다.
- **선행 작업 및 의존 관계**: `T0-03`, `T1-02`, `T2-01`.
- **참조할 기술 명세**: `docs/AUTORAG_INTEGRATION.md §2, §5`, `docs/CONTRACTS.md §1, §5`, `SPEC.md §7 #1, §9`.
- **생성/수정 예정 모듈**: `src/retrieval/autorag-adapter.ts`, `tests/integration/autorag-adapter.test.ts`.
- **입력 및 출력 계약**: `(corpus_id, query, trigger, round, top_k, signal)` → `RetrievalResult` (`Evidence[]`에 `doc_code`·`content_hash` 부여, 원형 `diagnostics`/`unsearched`).
- **내부 처리 순서**: (1) `corpus_id`별 단일 `AutoRAGLite` 인스턴스 캐싱(반복 초기화 방지) 및 프로젝트 내부 허용 경로 외 접근 차단, (2) `T0-02`/`T0-03`에서 확인된 지원 설정만 적용, (3) 사전 지정 `top_k`로 `retrieve()` 호출 및 `manifest.json` `doc_code` 매핑, (4) 프로세스 종료 시 워커/핸들 해제 `dispose()` 제공.
- **필수 예외 처리**: 허용 경로 밖 인덱싱 거부, 업스트림 오류 원문 진단 보존(`incomplete=true`).
- **테스트 방법**: `vitest run tests/integration/autorag-adapter.test.ts` (Live AutoRAG).
- **완료 판정 기준**: 단일 인스턴스 재사용, 경로 격리, 원문/진단 매핑, 정상 해제 통과.
- **검증 증거**: 통합 테스트 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G2-01`.

### `T2-03` — Qwen Semantic Parser (`evidence_id` Batching, Incremental Cache, Partial Retry & Metrics)
- **구현 목적**: `evidence_id` 기반 다중 청크 배치 추출, 신규·변경 근거 증분 추출, 부분 실패 시 실패 근거만 제한 재시도, 출처 혼합 방지, 그리고 `ExtractionMetrics` 계측을 구현한다.
- **선행 작업 및 의존 관계**: `T0-04`, `T1-01`, `T1-02`, `T1-03`, `T2-01`.
- **참조할 기술 명세**: `docs/CONTRACTS.md §1, §5`, `SPEC.md §3 #7–8, §7 #2`, `AI_POLICY.md`.
- **생성/수정 예정 모듈**: `src/extraction/qwen-parser.ts`, `tests/unit/qwen-parser-guard.test.ts`, `tests/integration/qwen-parser.test.ts`.
- **입력 및 출력 계약**: `(Evidence[], ExtractionCache, model_limits, signal)` → `{ rules: RuleCandidate[], facts: DocumentFactCandidate[], unsupported_spans, metrics: ExtractionMetrics }`.
- **내부 처리 순서**:
  1. **증분 필터링**: 요청 내 `(evidence_id, content_hash)` 캐시에 이미 추출 완료된 동일 근거는 재호출에서 건너뛰고(`cached_evidence_skips` 증가) 신규 또는 해시 변경 근거만 추출 대상에 포함.
  2. **적응형 배치 구성**: `T0-04`/`T0-06`에서 확인된 실제 Qwen 모델의 컨텍스트 및 최대 출력 토큰 한계에 맞춰 안전 배치 크기(청크 수 + 총 문자/토큰 상한)로 분할.
  3. **검증된 옵션만 사용**: `T0-04`에서 실제 지원 확인된 경우에만 Thinking 비활성화 및 구조화 출력 옵션을 활성화.
  4. **출처 격리 및 부분 재시도**: 각 추출 항목이 배치 내 유효한 단일 `evidence_id`를 참조하는지 즉시 검사(미존재 `evidence_id` 또는 타 문서 인용 혼합 거부); 일부 청크/항목 실패 시 **성공한 청크 결과는 보존하고 실패한 `evidence_id`만 최대 1회 재시도**.
  5. **메트릭 기록**: `api_calls`, `batches`, `cached_evidence_skips`, `retries`, `input_tokens`, `output_tokens`, `elapsed_ms`를 정확히 집계.
- **필수 예외 처리**: 문서 내 프롬프트 인젝션 무시, 타 문서 출처 혼합 거부, 재시도 후에도 미해결된 청크 실패 시 `EXTRACTION_FAILED` 명시(성공 항목 유실 및 침묵 실패 금지).
- **테스트 방법**: 배치 분할·증분 스킵·부분 재시도·출처 혼합 거부 단위 테스트(`qwen-parser-guard.test.ts`) + 실제 Qwen 통합 테스트(`qwen-parser.test.ts`, Live).
- **완료 판정 기준**: 배치·증분 추출, 출처 혼합 거부, 부분 재시도 보존, 인젝션 방어, `ExtractionMetrics` 기록 모두 통과.
- **검증 증거**: 단위·통합 테스트 출력, 실측 `ExtractionMetrics`, 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G2-02`, `REQ-REG-07`, `REQ-REG-10`.

### `T2-04` — Conflict-Driven & Gap-Driven Retrieval Planner
- **구현 목적**: `ConflictSignature`(`PolicyRef` 코어) 또는 핵심 `UNKNOWN` 공백으로부터 최대 2라운드(라운드당 ≤3쿼리) 재검색 계획을 생성하고 반복 시 즉시 종료한다.
- **선행 작업 및 의존 관계**: `T1-02`, `T1-07`.
- **참조할 기술 명세**: `docs/FORMAL_SEMANTICS.md §7`, `docs/CONTRACTS.md §1`, `SPEC.md §7 #10`.
- **생성/수정 예정 모듈**: `src/retrieval/retrieval-planner.ts`, `tests/unit/retrieval-planner.test.ts`.
- **입력 및 출력 계약**: `(ConflictSignature | MissingFacts, history, round_used)` → `RetrievalPlan` 또는 `{ action: "STOP", reason }`.
- **내부 처리 순서**: (1) `round_used >= 2` 또는 `signature_hash` 중복 시 즉시 `STOP`, (2) `core_policy_refs`(`doc_code`, `clause_id`), 심볼, 원문 용어 기반 예외·대체·승인 검색 쿼리 최대 3개 생성(하드코딩 파일명/정답 단서 금지), (3) 이전 쿼리와 중복 제거(신규 쿼리 0개 시 `STOP`).
- **필수 예외 처리**: 예산 초과 및 시그니처 반복 시 무한 루프 원천 차단.
- **테스트 방법**: `vitest run tests/unit/retrieval-planner.test.ts` (Keyless).
- **완료 판정 기준**: 예산·중복·반복 종료 규칙 100% 통과.
- **검증 증거**: 단위 테스트 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G2-03`, `REQ-REG-10`.

### `T2-05` — Verification Orchestrator (Per-Request Isolation, Round-0 Completion & Repeated-Evidence Stop)
- **구현 목적**: 요청별 완전 격리된 검증 폐루프(초기 검색 완결 케이스, UNSAT Core 재검색 케이스, 동일 근거 재검색 즉시 종료 케이스 포함)를 통합 제어한다.
- **선행 작업 및 의존 관계**: `T1-03`~`T1-08`, `T2-01`~`T2-04`.
- **참조할 기술 명세**: `SPEC.md §3, §7 #11`, `docs/CONTRACTS.md §1`, `docs/FORMAL_SEMANTICS.md §6–7`.
- **생성/수정 예정 모듈**: `src/core/orchestrator.ts`, `tests/unit/orchestrator-fsm.test.ts`.
- **입력 및 출력 계약**: `(VerifyRequest, AbortSignal?, OrchestratorConfig)` → 요청 간 간섭 없는 독립 `VerifyResult`.
- **내부 처리 순서**:
  1. 고유 `run_id`, 요청 전용 증거·추출 캐시·규칙·사실·Trace 컨텍스트 생성(타 요청과 상태 공유 0건).
  2. Round 0 검색 → 배치 추출 → 규칙·사실 통합 검증 → 활성화 → 격리 Solver 3단계 검증.
  3. **Round-0 정상 완결**: Round 0에서 이미 모순 없고(예외·승인 포함 시 정상 반영) 핵심 미확인 공백이 없으면 불필요한 추가 검색 없이 즉시 `FINALIZING → COMPLETED`로 종료(`retrieval_rounds = 0`).
  4. **재검색 및 동일 근거 종료**: Stage 2 정책 `UNSAT` 또는 핵심 `UNKNOWN` 공백 발생 시 `RetrievalPlan` 실행 → `source_id + span + content_hash` 기준 신규/변경 근거 확인 → **신규·변경 근거가 0건(동일 근거만 재검색됨)이면 추가 추출/루프 없이 즉시 종료**; 신규·변경 근거가 있으면 해당 근거만 증분 추출 후 누적 후보 전체로 처음부터 재검증·재활성화.
- **필수 예외 처리**: 타임아웃/취소/API 오류 시 fail-closed `INDETERMINATE` + `StructuredError`; 동시 실행 요청 간 규칙·사실·Solver·Trace 혼합 0건.
- **테스트 방법**: `vitest run tests/unit/orchestrator-fsm.test.ts` (Round-0 완결, 동일 근거 재검색 즉시 종료, 병렬 2요청 상태 비혼합 검증 포함).
- **완료 판정 기준**: 상태 전이, 요청 격리, Round-0 완결, 동일 근거 반복 종료, 타임아웃/취소 모두 통과.
- **검증 증거**: 단위 테스트 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G2-04`, `REQ-REG-08`, `REQ-REG-09`, `REQ-REG-10`.

### `T2-06` — Gate 2 Live Closed-Loop Integration Suite
- **구현 목적**: 실제 `AutoRAGLite` + 실제 Qwen + 실제 Z3 환경에서 Core 기반 재검색 해결, 초기 검색(Round-0) 완결, 동일 근거 종료, 미해결 충돌, 미확인/무권한 승인 기권을 전수 입증한다.
- **선행 작업 및 의존 관계**: `T2-05`.
- **참조할 기술 명세**: `SPEC.md §6, §10`, `docs/AUTORAG_INTEGRATION.md §5`, `CHECKLIST.md`.
- **생성/수정 예정 모듈**: `tests/integration/closed-loop.test.ts`.
- **입력 및 출력 계약**: 격리 합성 코퍼스 → 실제 `VerifyResult`, `StateTransition[]`, `ExtractionMetrics`, `TraceEvent[]`.
- **내부 처리 순서**: (1) Round-0 충돌 → `PolicyRef` UNSAT Core → Round-1 실제 검색 → 신규 예외·승인 획득 → 증분 추출 → `OVERRIDDEN` 재활성화 해결 검증, (2) Round-0만으로 충분한 정상 케이스 즉시 해결 검증, (3) 미해결 진짜 모순(`CONFLICT`) 및 무권한/누락 승인(`INDETERMINATE`) 검증, (4) 연속 2개 상이 요청 실행 시 결과·Trace 비오염 확인 후 `CHECKLIST.md`/`STATUS.md` 갱신.
- **필수 예외 처리**: 문서 은닉이나 검색 결과 인위적 조작 금지.
- **테스트 방법**: `vitest run tests/integration/closed-loop.test.ts` (Live).
- **완료 판정 기준**: `REQ-G2-01`~`REQ-G2-07` 및 `REQ-REG-07`~`REQ-REG-10` 라이브 증거 확보.
- **검증 증거**: 실제 실행 로그, 라운드별 증거 ID, `ExtractionMetrics`, 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G2-06`, `REQ-G2-07`, `REQ-G2-05`, `REQ-REG-08`, `REQ-REG-09`, `REQ-REG-10`.

### `T2-07` *(P2 — Post-P0/P1)* — Optional `AutoRAGLite.recordReport` Persistence
- **구현 목적**: 공개 `recordReport` API로 범위 한정 판정 요약을 격리 메모리에 영속화한다.
- **선행 작업 및 의존 관계**: P0/P1 완료 + `T2-02`, `T2-05`.
- **참조할 기술 명세**: `docs/AUTORAG_INTEGRATION.md §2, §4`, `SPEC.md §4`.
- **생성/수정 예정 모듈**: `src/retrieval/report-persistence.ts`, `tests/integration/report-persistence.test.ts`.
- **입력 및 출력 계약**: `VerifyResult` → `SearchDocumentsResponse`.
- **내부 처리 순서**: 범위·한계 포함 리포트 매핑 후 `lite.recordReport()` 호출.
- **필수 예외 처리**: 영속화 오류가 검증 판정에 영향 없음.
- **테스트 방법**: `vitest run tests/integration/report-persistence.test.ts` (Live).
- **완료 판정 기준**: 격리 메모리 내 정상 기록 확인.
- **검증 증거**: 통합 테스트 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G2-08`.

---

## Phase 3 — Benchmark and Comparative Evaluation

### `T3-01` — Authentic Synthetic Policy Corpus & Trusted Manifest
- **구현 목적**: 실제 기업 업무 문서의 어휘와 구조를 모사하되 VeriRAG 전용 인위적 단서가 없는 15–18개 합성 문서와 `manifest.json`을 구축한다.
- **선행 작업 및 의존 관계**: `T1-02`, `T2-02`, Gate 2 통과.
- **참조할 기술 명세**: `docs/BENCHMARK_UX.md §1`, `docs/CONTRACTS.md §1`, `SPEC.md §6`.
- **생성/수정 예정 모듈**: `data/policies/*.md` (15–18개), `data/policies/manifest.json`, `tests/unit/manifest-check.test.ts`.
- **입력 및 출력 계약**: 합성 업무 문서 + 신뢰 매니페스트(`source_id`, `doc_code`, `path`, `title`, `issuer`, `document_type`, `approves_exceptions`, `authority_level`, `effective_from`, `effective_to`, `synthetic: true`).
- **내부 처리 순서**: (1) `data/policies/`에 **10개 핵심 문서 클러스터**(공식 규정 `01`~`05`, CISO 유예서 `06`, 행정/네트워크 노이즈 `07`~`08`, **시나리오 2 비정형 부서장 전결 이메일 `09_email_director_kim.md` 및 실무자 슬랙 대화록 `10_chat_project_alpha.md`**) + 필요시 평가 확장 문서 및 `manifest.json`(`authority_tier`: `OFFICIAL_POLICY` / `FORMAL_WAIVER` / `INFORMAL_EMAIL_CHAT` 명시) 구축, (2) 매니페스트 스키마·경로·날짜 검증 테스트 통과, (3) 격리 AutoRAG 인덱싱 확인.
- **필수 예외 처리**: 본문 내 정답 라벨/인공 단서 검출 또는 매니페스트 불일치 시 차단.
- **테스트 방법**: `vitest run tests/unit/manifest-check.test.ts` + 인덱싱 확인.
- **완료 판정 기준**: 15–18개 문서 + 유효 매니페스트 + 공정한 코퍼스 인덱싱 통과.
- **검증 증거**: 매니페스트 검증 출력 및 인덱스 상태.
- **연결된 CHECKLIST.md ID**: `REQ-G3-01`.

### `T3-02` — 15-Case Evaluation Suite, Predeclared `top_k` & Gold Label Freeze
- **구현 목적**: 모든 비교군이 공유할 15개 평가 질문, 정답 라벨, 사전 고정 `top_k` 및 검색 예산 설정을 실험 전에 확정·커밋한다.
- **선행 작업 및 의존 관계**: `T3-01`.
- **참조할 기술 명세**: `docs/BENCHMARK_UX.md §1–2`, `AI_POLICY.md`.
- **생성/수정 예정 모듈**: `benchmark/cases.json`, `benchmark/config.json` (사전 확정 `top_k` 및 예산 명시), `benchmark/verdict-normalizer.ts`, `tests/unit/verdict-normalizer.test.ts`.
- **입력 및 출력 계약**: 15개 문항 + 골드 라벨 + 고정 `top_k` + baseline 판정 정규화기.
- **내부 처리 순서**: (1) 6개 범주 15문항 작성(무권한 승인, 충돌 승인, 다중 규칙 조항 또는 명시적 `PolicyRef` 오버라이드, 타 리소스/만료 교란 포함), (2) `benchmark/config.json`에 `top_k` 및 동일 검색 예산 비교 파라미터 고정, (3) 인간 소유자 독립 검토 후 **실행 전 Git 커밋 동결**(실험 후 `top_k`·문항·정답 사후 조정 절대 금지).
- **필수 예외 처리**: 실험 후 설정·라벨 변경 시도 시 무효 처리.
- **테스트 방법**: `vitest run tests/unit/verdict-normalizer.test.ts` + 동결 커밋 SHA 확인.
- **완료 판정 기준**: 15문항·`top_k`·정규화 규칙 동결 커밋 완료.
- **검증 증거**: 동결 커밋 SHA 및 단위 테스트 출력.
- **연결된 CHECKLIST.md ID**: `REQ-G3-02`.

### `T3-03` — Three-Way Progressive Baseline Comparators (`plain_llm_rag` & `autorag_agent`)
- **구현 목적**: 동일 코퍼스·동일 질문·동일 Qwen·사전 고정 `top_k` 위에서 **1단계 일반 AI(`plain_llm_rag`: 단순 1회 검색+Qwen)** 와 **2단계 AutoRAG(`autorag_agent`: 전체 `AutoRAGAgent.searchDocuments` + `Jev`)** 비교군 실행기를 구현하여 3단계(`verirag`)와의 공정한 계단식 비교를 보장한다.
- **선행 작업 및 의존 관계**: `T0-04`, `T3-01`, `T3-02`.
- **참조할 기술 명세**: `docs/BENCHMARK_UX.md §2`, `docs/CONTRACTS.md §1`, `docs/AUTORAG_INTEGRATION.md §5`.
- **생성/수정 예정 모듈**: `benchmark/autorag-baseline.ts` (`plain_llm_rag` 및 `autorag_agent` 실행기 포함), `tests/integration/baseline-smoke.test.ts`.
- **입력 및 출력 계약**: `VerifyRequest` + `benchmark/config.json` → `{ comparator_id: "plain_llm_rag" | "autorag_agent", raw_answer, normalized_verdict, cited_sources, search_calls, top_k, token_usage?, latency_ms, config_disclosure, error? }`.
- **내부 처리 순서**: (1) `plain_llm_rag`: 동일 `AutoRAGLite.retrieve`(`top_k` 동일) 원문 청크만 프롬프트로 전달해 단일 Qwen 판정 호출(문서 미제공 허수아비 비교 금지), (2) `autorag_agent`: `T0-04`에서 검증된 전체 `AutoRAGAgent.searchDocuments` 실행, (3) 두 비교군 모두 사전 정의된 `T3-02` 판정 정규화기 적용 및 검색 횟수·토큰·Jev 모드 차이를 `config_disclosure`에 기록, (4) 오류/실패는 원문 그대로 보존.
- **필수 예외 처리**: 예외 문서 은닉·검색 결과 필터링·사후 `top_k` 튜닝·의도적 baseline 약화 절대 금지.
- **테스트 방법**: `vitest run tests/integration/baseline-smoke.test.ts` (Live).
- **완료 판정 기준**: `plain_llm_rag` 및 `autorag_agent` 모두 정상 스모크 확인(연결 실패 시 원문 오류 그대로 기록).
- **검증 증거**: 두 비교군 스모크 출력 및 설정 공개 메타데이터.
- **연결된 CHECKLIST.md ID**: `REQ-G3-03`.

### `T3-04` — Three-Way Benchmark Runner & Transparent Reporting (Gate 3)
- **구현 목적**: 동결된 15문항을 P0 3자 비교군(`plain_llm_rag` → `autorag_agent` → `verirag`)에 실행하고 **치명적 오승인(`false_approval_count`), 정확도, 충돌 해결(Round-0 vs Round-1+ Core), 예산 차이, 실패 사례**를 `BenchmarkSummary`로 산출하여 Gate 3을 통과한다.
- **선행 작업 및 의존 관계**: `T2-05`, `T3-02`, `T3-03`.
- **참조할 기술 명세**: `docs/BENCHMARK_UX.md §1–3`, `docs/CONTRACTS.md §1`, `SPEC.md §6, §7 #15`.
- **생성/수정 예정 모듈**: `benchmark/runner.ts`, `benchmark/results.json`, `benchmark/report.md`.
- **입력 및 출력 계약**: 동결 `cases.json` + `config.json` → 3자 비교 `BenchmarkSummary` (`results.json`) 및 마크다운 리포트(`report.md`).
- **내부 처리 순서**: (1) 동결 SHA 검증 후 `temperature = 0` 단일 정직 실행으로 `plain_llm_rag`, `autorag_agent`, `verirag` 순차 실행(체리피킹 반복 실행 금지), (2) 각 비교군별 **Type A (`false_approval_count`)**, **Type B (`type_b_impossible_alt_count`: Global UNSAT 구간에서 불가능한 대안 일수 제시 자동 탐지)**, `accuracy`, `resolvable_conflict_resolved_count`(Round-0 해결 vs `round >= 1` Core 해결 분리 병기), 지연·검색 횟수·토큰 집계, (3) 수치를 사전 가정하지 않고 실측값·실험 실패·연결 오류 원문을 그대로 저장 후 `CHECKLIST.md`/`STATUS.md` 갱신.
- **필수 예외 처리**: 실패 은폐, 재검색 강제를 위한 결과 조작, 사후 파라미터 변경 금지.
- **테스트 방법**: 실제 벤치마크 실행 및 결과 검증.
- **완료 판정 기준**: 15문항 전수 결과·비교군 설정 차이·실패 사례 공개 완료.
- **검증 증거**: 동결 SHA, 실행 커맨드, `benchmark/report.md` 요약.
- **연결된 CHECKLIST.md ID**: `REQ-G3-04`, `REQ-REG-09`.

### `T3-05` *(P1 / P2 — Post-P0)* — No-Follow-Up Ablation (`max_extra_rounds=0`) & Optional LLM-Only Check
- **구현 목적**: 동일 15문항·동일 `top_k`에서 재검색 비활성화 ablation(P1) 및 선택적 LLM 단독 자기점검(P2)을 추가 측정한다.
- **선행 작업 및 의존 관계**: 전체 P0 완료(또는 소유자 지시) + `T3-04`.
- **참조할 기술 명세**: `docs/BENCHMARK_UX.md §2`, `SPEC.md §4`.
- **생성/수정 예정 모듈**: `benchmark/ablations.ts`, `benchmark/results-ablation.json`.
- **입력 및 출력 계약**: 동결 `cases.json` → 동일 지표 스키마 결과.
- **내부 처리 순서**: `max_extra_rounds = 0` 실행 및 결과 병합(P2 승인 시 LLM 단독 비교 추가).
- **필수 예외 처리**: 동결 설정 변경 금지.
- **테스트 방법**: 실제 러너 실행.
- **완료 판정 기준**: 실측 ablation 지표 기록 완료.
- **검증 증거**: 실행 출력 및 결과 파일.
- **연결된 CHECKLIST.md ID**: `REQ-G3-05`, `REQ-G3-06`.

---

## Phase 4 — API and Verification Dashboard

### `T4-01` — Localhost-Only Hono HTTP API Server with Request Isolation & Graceful Shutdown
- **구현 목적**: `docs/CONTRACTS.md §4`의 6개 엔드포인트를 요청 간 상태 비혼합 및 종료 시 리소스 정상 해제를 보장하는 `127.0.0.1` 서버로 구현한다.
- **선행 작업 및 의존 관계**: `T2-05`, `T3-04`.
- **참조할 기술 명세**: `docs/CONTRACTS.md §3–4`, `SPEC.md §7 #14, §9`.
- **생성/수정 예정 모듈**: `src/api/server.ts`, `src/api/routes.ts`.
- **입력 및 출력 계약**: 6개 엔드포인트(`health`, `index`, `documents`, `verify`, `runs/:id`, `benchmark/results`) → 격리된 계약 JSON 또는 `StructuredError`.
- **내부 처리 순서**: (1) `127.0.0.1` 바인딩·입력 크기 제한·허용 코퍼스 경로 제한, (2) 프로세스 공유 `AutoRAGLite`/Z3 런타임 주입 및 요청별 독립 `VerifyResult`/`TraceEvent[]` 보장, (3) `SIGINT`/`SIGTERM`/서버 종료 시 HTTP 서버·AutoRAG·Z3 사이드카 정상 해제 훅 등록.
- **필수 예외 처리**: 경로 탈출 차단, 동시 요청 간 데이터 혼합 차단, 비밀 노출 0건.
- **테스트 방법**: `T4-03` 통합 테스트.
- **완료 판정 기준**: 6개 엔드포인트·보안·격리·정상 종료 준수.
- **검증 증거**: `T4-03` 실행 결과.
- **연결된 CHECKLIST.md ID**: `REQ-G4-01`, `REQ-REG-08`.

### `T4-02` — React/Vite Single-Page Verification Dashboard
- **구현 목적**: 실제 API 결과(`PolicyRef`, 원본·정규화 인용, `StateTransition`, `ExtractionMetrics`, 비교군 예산 공개 포함)를 읽기 전용으로 시각화한다.
- **선행 작업 및 의존 관계**: `T4-01`.
- **참조할 기술 명세**: `docs/BENCHMARK_UX.md §5`, `docs/CONTRACTS.md §1, §4–5`, `SPEC.md §7 #14`.
- **생성/수정 예정 모듈**: `web/package.json` (또는 워크스페이스), `web/vite.config.ts`, `web/src/App.tsx`, `web/src/api.ts`, `web/src/components/*`.
- **입력 및 출력 계약**: 사용자 `VerifyRequest` → 실제 서버 응답 읽기 전용 렌더링.
- **내부 처리 순서**: `UI_SPEC.md` 준수 3단 콘솔 — TopBar, 10개 문서 PolicyRail, **`RequestPanel` 프리셋 버튼 2개(`[시나리오 1: Project Alpha 불러오기]`, `[시나리오 2: 부장님 이메일 지시 검증]`)**, `VerdictBanner`, 2분할 비교(`BaselineColumn` vs `VeriRAGColumn`), `Z3Panel`(UNSAT Core · 조건 분기 · 반사실 대안), `EvidenceGrid`, 우측 `LogDrawer`(AutoRAG CLI 커맨드 원문 · LLM IR · Z3 trace) 읽기 전용 구현.
- **필수 예외 처리**: 판정 임의 변조 금지, 가짜 진행 표시 금지, 오류/기권 일급 표시.
- **테스트 방법**: `vite build` + `T4-03` / `T5-03`.
- **완료 판정 기준**: 모든 필수 패널 정상 렌더링 및 무결성 원칙 준수.
- **검증 증거**: 빌드 로그 및 브라우저 검증 결과.
- **연결된 CHECKLIST.md ID**: `REQ-G4-02`, `REQ-G4-03`.

### `T4-03` — API & Dashboard Integration Verification (Gate 4)
- **구현 목적**: 6개 API 엔드포인트, 동시 요청 격리, 대시보드 빌드 및 연동을 검증하여 Gate 4를 통과한다.
- **선행 작업 및 의존 관계**: `T4-01`, `T4-02`.
- **참조할 기술 명세**: `docs/CONTRACTS.md §4`, `docs/BENCHMARK_UX.md §5`, `CHECKLIST.md`.
- **생성/수정 예정 모듈**: `tests/integration/api.test.ts`.
- **입력 및 출력 계약**: HTTP 요청(단일 및 동시 2건 상이 요청) → 격리된 정확한 응답 및 종료 정리 확인.
- **내부 처리 순서**: 6개 라우트 검증, `400`/경로 탈출 검증, 동시 2건 `/api/verify` 비간섭 검증, 서버 `close()` 리소스 해제 확인, `CHECKLIST.md`/`STATUS.md` 갱신.
- **필수 예외 처리**: 비밀/스택 트레이스 노출 차단.
- **테스트 방법**: `vitest run tests/integration/api.test.ts` + 프론트엔드 빌드.
- **완료 판정 기준**: `REQ-G4-01`~`REQ-G4-03` 및 API 수준 `REQ-REG-08` 통과.
- **검증 증거**: 테스트·빌드 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G4-01`, `REQ-G4-02`, `REQ-G4-03`, `REQ-REG-08`.

### `T4-04` *(P1 — Post-P0)* — Trace JSON Export & Optional Live SSE Streaming
- **구현 목적**: 실행 기록 JSON 내보내기와 실제 이벤트 기반 SSE 스트리밍을 제공한다.
- **선행 작업 및 의존 관계**: 전체 P0 완료(또는 소유자 지시) + `T4-03`.
- **참조할 기술 명세**: `SPEC.md §4`, `docs/CONTRACTS.md §4`.
- **생성/수정 예정 모듈**: `src/api/sse.ts`, `web/src/components/ExportTrace.tsx`.
- **입력 및 출력 계약**: `run_id` → 격리된 JSON 다운로드 및 실시간 이벤트 스트림.
- **내부 처리 순서**: JSON Export 구현 및 실제 이벤트 구독 SSE 연결(연결 해제 시 정리).
- **필수 예외 처리**: 가짜 타이머 스트리밍 금지, 타 `run_id` 이벤트 혼입 금지.
- **테스트 방법**: API/브라우저 확인.
- **완료 판정 기준**: 내보낸 JSON 및 SSE 무결성 확인.
- **검증 증거**: 테스트 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G4-04`.

---

## Phase 5 — Integration QA and Reproducibility

### `T5-01` — Full Typecheck & Production Build Gate
- **구현 목적**: 백엔드 및 프론트엔드 전체 정적 타입 검사와 프로덕션 빌드를 검증한다.
- **선행 작업 및 의존 관계**: `T4-03`.
- **참조할 기술 명세**: `SPEC.md §10`, `docs/BENCHMARK_UX.md §8`.
- **생성/수정 예정 모듈**: 오류 발견 시 소스 수정 및 회귀 테스트 재실행.
- **입력 및 출력 계약**: 전체 소스 → 오류 0건 빌드 산출물.
- **내부 처리 순서**: `tsc --noEmit`, 프로덕션 빌드, 단위 테스트 회귀 실행.
- **필수 예외 처리**: 타입 우회 지시어 남용 금지.
- **테스트 방법**: `npm run typecheck`, `npm run build`, `npm run test:unit`.
- **완료 판정 기준**: 종료 코드 0, 오류 0건.
- **검증 증거**: 명령 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G5-01`.

### `T5-02` — Complete Adversarial, Authority-Hierarchy & Unseen-Mutation Generalization Suite (`pytest`)
- **구현 목적**: 적대적·경계 케이스 전체, **12대 필수 회귀 항목(`REQ-REG-01`~`REQ-REG-12`)**, 그리고 **프리셋 외 미지의 변형 쿼리 2건(예산·일일 건수·보관 기간·약정 주기·결재 채널을 바꾼 입력) 일반화 검증**을 `pytest`로 실행하여 하드코딩 부재와 동적 Z3 산출을 입증한다.
- **선행 작업 및 의존 관계**: `T5-01`.
- **참조할 기술 명세**: `EXECUTION_PLAN.md §Phase 2`, `docs/BENCHMARK_UX.md §4`, `docs/FORMAL_SEMANTICS.md §2, §9`, `CHECKLIST.md` (`REQ-G5-02`, `REQ-REG-01`~`12`).
- **생성/수정 예정 모듈**: `tests/test_adversarial.py`, `tests/test_generalization.py` (또는 `backend/tests/`).
- **입력 및 출력 계약**: 경계·회귀 케이스 + 시나리오 2(`09` 이메일 + `10` 슬랙) + **미지의 변형 쿼리 2건** → 하드코딩 상수 없이 동적으로 계산된 상이한 예산·허용 구간·판정 일치 + `backend/` 내 시나리오명/인물명/고정수치 분기 부재 확인.
- **내부 처리 순서**: (1) `REQ-REG-01`~`REQ-REG-12` 전수 실행, (2) 프리셋 외 미지의 변형 쿼리 2건(`pytest`)으로 동적 예산 및 권한 위계 검증, (3) `backend/` 정적 안티-하드코딩 검사, (4) `CHECKLIST.md` 전 항목 증거 기입.
- **필수 예외 처리**: 단 1건이라도 오판, 하드코딩 리터럴 분기, 또는 skip 발생 시 Gate 5 불합격.
- **테스트 방법**: `pytest -v`.
- **완료 판정 기준**: `REQ-G5-02` 및 `REQ-REG-01`~`REQ-REG-12` 100% 통과, skip 0건.
- **검증 증거**: `pytest` 전체 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G5-02`, `REQ-REG-01`, `REQ-REG-02`, `REQ-REG-03`, `REQ-REG-04`, `REQ-REG-05`, `REQ-REG-06`, `REQ-REG-07`, `REQ-REG-08`, `REQ-REG-09`, `REQ-REG-10`, `REQ-REG-11`, `REQ-REG-12`.

### `T5-03` — Browser End-to-End Verification
- **구현 목적**: 실제 로컬 서버와 브라우저에서 핵심 시나리오(정상, 위반, Core 재검색 해결, Round-0 해결, 미해결 충돌, 무권한/미확인 승인 기권)를 검증한다.
- **선행 작업 및 의존 관계**: `T5-01`.
- **참조할 기술 명세**: `docs/BENCHMARK_UX.md §5–6, §8`, `SPEC.md §4`.
- **생성/수정 예정 모듈**: `tests/e2e/dashboard.spec.ts`.
- **입력 및 출력 계약**: 브라우저 상호작용 → 실제 API 결과와 일치하는 화면 렌더링 및 정상 종료.
- **내부 처리 순서**: 서버 기동 → 시나리오 실행 및 화면/트레이스 검증 → 콘솔 오류 0건 및 서버 정상 해제 확인.
- **필수 예외 처리**: 시뮬레이션 응답 금지.
- **테스트 방법**: 브라우저 E2E 테스트 실행.
- **완료 판정 기준**: 전 시나리오 통과, 런타임/콘솔 오류 0건.
- **검증 증거**: E2E 로그 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G5-03`.

### `T5-04` — Secret Leakage, Data Privacy, Path Confinement & License Audit
- **구현 목적**: 소스·Git·로그·Trace·API 응답 내 비밀 0건, 프로젝트 격리 문서 외 인덱싱 0건(`~/.autorag` 미오염), 라이선스 적합성을 최종 감사한다.
- **선행 작업 및 의존 관계**: `T5-02`, `T5-03`.
- **참조할 기술 명세**: `AGENTS.md #7`, `AI_POLICY.md`, `docs/AUTORAG_INTEGRATION.md §1`.
- **생성/수정 예정 모듈**: 이상 발견 시 정화 및 재검증.
- **입력 및 출력 계약**: 전체 저장소·로그·환경 → 비밀 누출 0건, 외부 경로 오염 0건, 라이선스 목록.
- **내부 처리 순서**: 비밀 패턴 스캔, `~/.autorag` 미변경 확인, 합성 코퍼스 외 전송 0건 확인, 라이선스 점검.
- **필수 예외 처리**: 비밀 검출 시 즉시 차단·정화.
- **테스트 방법**: 스캔 명령 및 `git diff` 점검.
- **완료 판정 기준**: 전 항목 이상 0건.
- **검증 증거**: 스캔 출력 및 종료 코드 0.
- **연결된 CHECKLIST.md ID**: `REQ-G5-04`.

### `T5-05` — Human Owner Semantic Review & Sign-Off
- **구현 목적**: 인간 소유자가 핵심 검증기·활성화·컴파일러·오케스트레이터 및 벤치마크 공정성을 직접 검토하고 승인한다.
- **선행 작업 및 의존 관계**: `T5-04`.
- **참조할 기술 명세**: `AI_POLICY.md`, `AGENTS.md`.
- **생성/수정 예정 모듈**: `CHECKLIST.md`, `STATUS.md`.
- **입력 및 출력 계약**: 핵심 모듈 코드 및 실측 결과 → 소유자 검토 의견 반영 및 서명 기록.
- **내부 처리 순서**: 핵심 코드·`PolicyRef` 해석·인용 정규화·벤치마크 결과 제시 → 피드백 수정 및 회귀 재실행 → 승인 기록.
- **필수 예외 처리**: 인간 검토 없이 완료 처리 금지.
- **테스트 방법**: 인간 검토 + 회귀 테스트.
- **완료 판정 기준**: 소유자 명시적 승인 기록.
- **검증 증거**: `STATUS.md` 서명 및 커밋 SHA.
- **연결된 CHECKLIST.md ID**: `REQ-G5-05`.

### `T5-06` — Reproducible README, 3-Minute Demo Verification & Final Gate Reconciliation
- **구현 목적**: 실제 구현·실측 수치·비교군 예산 차이·실패 사례를 투명하게 담은 `README.md`, 3분 데모 정합성, 최종 `CHECKLIST.md`/`STATUS.md` 감사를 완료한다.
- **선행 작업 및 의존 관계**: `T5-05`.
- **참조할 기술 명세**: `SPEC.md §6, §10`, `docs/BENCHMARK_UX.md §7`, `AGENTS.md`, `AI_POLICY.md`.
- **생성/수정 예정 모듈**: `README.md`, `CHECKLIST.md`, `STATUS.md`.
- **입력 및 출력 계약**: 검증 완료 구현 + `benchmark/results.json` → 재현 가능한 `README.md` + 데모 검증 + 최종 감사.
- **내부 처리 순서**: (1) 키 불필요 단위 테스트와 라이브 통합 테스트 명령 분리 기재, **3자 비교(`일반 AI` vs `AutoRAG` vs `AutoRAG + VeriRAG`) 실측 벤치마크 표(`false_approval_count` 및 충돌 해결 중심)** 및 비교군 설정 차이·실패 사례 투명 공개, AI 활용/인간 검토 내역 기록, (2) 3분 데모("환각 제거 보장" 과장 대신 **오승인 차단 + UNSAT Core 적법 예외 해결** 및 3자 실측 비교) 정직성 점검, (3) `CHECKLIST.md` 전 P0 및 `REQ-REG-*` 실제 증거 확인 후 소유자 제출 승인 대기.
- **필수 예외 처리**: 과장 주장 및 미측정 수치 기재 금지; 소유자 승인 전 push/제출 금지.
- **테스트 방법**: `README.md` 명령 재현 확인 + 최종 감사.
- **완료 판정 기준**: 모든 P0 및 필수 회귀 요구사항 검증 완료 + 소유자 최종 승인.
- **검증 증거**: 최종 `CHECKLIST.md`, `STATUS.md`, `git log` SHA.
- **연결된 CHECKLIST.md ID**: `REQ-REL-01`, `REQ-REL-02`, `REQ-REL-03`.

---

## 3. End-to-End Traceability Matrix (`SPEC.md` ↔ `IMPLEMENTATION_PLAN.md` ↔ `CHECKLIST.md`)

| Phase | Task ID | Target Module(s) | Priority | Linked `CHECKLIST.md` IDs |
|---|---|---|---|---|
| Phase 0 | `T0-01` | Git, `.gitignore`, TS/Vitest skeleton | P0 | `REQ-G0-01` |
| Phase 0 | `T0-02` | Dependencies, `@autorag/librarian` `.d.ts` & config schema audit | P0 | `REQ-G0-02` |
| Phase 0 | `T0-03` | Isolated `AutoRAGLite` search, memory measurement & dispose | P0 | `REQ-G0-03` |
| Phase 0 | `T0-04` | Early Integration Gate: Qwen (structured/thinking) & `AutoRAGAgent` (`sllm` probe) | P0 | `REQ-G0-04` |
| Phase 0 | `T0-05` | Z3 runtime singleton, per-request Solver isolation & dispose smoke | P0 | `REQ-G0-05`, `REQ-REG-08` |
| Phase 0 | `T0-06` | Gate 0 contract freeze & batch/timeout calibration | P0 | `REQ-G0-06` |
| Phase 1 | `T1-01` | `src/core/symbol-registry.ts` (Module #3) | P0 | `REQ-G1-01` |
| Phase 1 | `T1-02` | `src/core/contracts.ts`, `src/core/rule-ir.ts` (`PolicyRef` & fact schemas, Module #4) | P0 | `REQ-G1-02`, `REQ-G1-04` |
| Phase 1 | `T1-03` | `src/verification/evidence-validator.ts` (Rules + Facts + Quote + Scope, Module #5) | P0 | `REQ-G1-03`, `REQ-REG-03`, `REQ-REG-04`, `REQ-REG-05`, `REQ-REG-06`, `REQ-REG-07` |
| Phase 1 | `T1-04` | `src/verification/rule-activation.ts` (`PolicyRef` override & guards, Module #6) | P0 | `REQ-G1-05`, `REQ-G1-06`, `REQ-G1-07`, `REQ-REG-01`, `REQ-REG-02`, `REQ-REG-04`, `REQ-REG-06` |
| Phase 1 | `T1-05` | `src/verification/smt-compiler.ts` (`QF_LIA` linear compiler, Module #7) | P0 | `REQ-G1-08`, `REQ-REG-11` |
| Phase 1 | `T1-06` | `src/verification/z3-engine.ts` (Isolated 3-stage + Stage 4 Repair, Module #8) | P0 | `REQ-G1-09`, `REQ-REG-08`, `REQ-REG-11` |
| Phase 1 | `T1-07` | `src/verification/unsat-core-analyzer.ts` (`PolicyRef` core, Module #9) | P0 | `REQ-G1-10` |
| Phase 1 | `T1-08` | `src/verification/decision-engine.ts` (Module #12) | P0 | `REQ-G1-11`, `REQ-REG-04`, `REQ-REG-06`, `REQ-REG-09` |
| Phase 1 | `T1-09` | `tests/unit/formal-core-gate1.test.ts` (17 Gate 1 Scenarios incl. Project Alpha) | P0 | `REQ-G1-12`, `REQ-REG-01`~`REQ-REG-06`, `REQ-REG-08`, `REQ-REG-11` |
| Phase 1 | `T1-10` | `src/verification/entailment.ts` | P1 | `REQ-G1-13`, `REQ-G1-14` |
| Phase 2 | `T2-01` | `src/telemetry/trace.ts` (Per-run isolated trace, Module #13) | P0 | `REQ-G2-05`, `REQ-REG-08` |
| Phase 2 | `T2-02` | `src/retrieval/autorag-adapter.ts` (Confined singleton + dispose, Module #1) | P0 | `REQ-G2-01` |
| Phase 2 | `T2-03` | `src/extraction/qwen-parser.ts` (Batch, incremental, partial retry, Module #2) | P0 | `REQ-G2-02`, `REQ-REG-07`, `REQ-REG-10` |
| Phase 2 | `T2-04` | `src/retrieval/retrieval-planner.ts` (Module #10) | P0 | `REQ-G2-03`, `REQ-REG-10` |
| Phase 2 | `T2-05` | `src/core/orchestrator.ts` (Isolation, Round-0, repeated stop, Module #11) | P0 | `REQ-G2-04`, `REQ-REG-08`, `REQ-REG-09`, `REQ-REG-10` |
| Phase 2 | `T2-06` | `tests/integration/closed-loop.test.ts` (Gate 2 Live Suite) | P0 | `REQ-G2-05`, `REQ-G2-06`, `REQ-G2-07`, `REQ-REG-08`, `REQ-REG-09`, `REQ-REG-10` |
| Phase 2 | `T2-07` | `src/retrieval/report-persistence.ts` | P2 | `REQ-G2-08` |
| Phase 3 | `T3-01` | `data/policies/*`, `manifest.json` (Authentic synthetic corpus) | P0 | `REQ-G3-01` |
| Phase 3 | `T3-02` | `benchmark/cases.json`, `config.json` (`top_k` & gold freeze) | P0 | `REQ-G3-02` |
| Phase 3 | `T3-03` | `benchmark/autorag-baseline.ts` (`plain_llm_rag` & `autorag_agent`) | P0 | `REQ-G3-03` |
| Phase 3 | `T3-04` | `benchmark/runner.ts` (3-way `BenchmarkSummary` & transparent report, Module #15) | P0 | `REQ-G3-04`, `REQ-REG-09` |
| Phase 3 | `T3-05` | `benchmark/ablations.ts` | P1/P2 | `REQ-G3-05`, `REQ-G3-06` |
| Phase 4 | `T4-01` | `src/api/server.ts`, `src/api/routes.ts` (Isolation & graceful shutdown) | P0 | `REQ-G4-01`, `REQ-REG-08` |
| Phase 4 | `T4-02` | `web/src/*` (Read-only dashboard) | P0 | `REQ-G4-02`, `REQ-G4-03` |
| Phase 4 | `T4-03` | `tests/integration/api.test.ts` (Gate 4 Suite) | P0 | `REQ-G4-01`, `REQ-G4-02`, `REQ-G4-03`, `REQ-REG-08` |
| Phase 4 | `T4-04` | `src/api/sse.ts`, `ExportTrace.tsx` | P1 | `REQ-G4-04` |
| Phase 5 | `T5-01` | Full typecheck & production build | P0 | `REQ-G5-01` |
| Phase 5 | `T5-02` | Complete adversarial, authority-hierarchy & 2-mutation generalization `pytest` suite | P0 | `REQ-G5-02`, `REQ-REG-01`~`REQ-REG-12` |
| Phase 5 | `T5-03` | `tests/e2e/dashboard.spec.ts` | P0 | `REQ-G5-03` |
| Phase 5 | `T5-04` | Secret, privacy, path confinement & license audit | P0 | `REQ-G5-04` |
| Phase 5 | `T5-05` | Human owner semantic review & sign-off | P0 | `REQ-G5-05` |
| Phase 5 | `T5-06` | `README.md`, 3-min demo check & final reconciliation | P0 | `REQ-REL-01`, `REQ-REL-02`, `REQ-REL-03` |
