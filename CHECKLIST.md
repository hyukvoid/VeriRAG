# VeriRAG — Requirements Traceability Matrix & Verification Checklist

Version 1.8 | **DESIGN FROZEN** — Status: **PREFLIGHT ONLY — ALL IMPLEMENTATION ITEMS UNVERIFIED (`[ ]`)**
Traces: `API_CONTRACT.md`, `UI_SPEC.md`, `EXECUTION_PLAN.md`, `SPEC.md`, `IMPLEMENTATION_PLAN.md`, `docs/CONTRACTS.md`, `docs/FORMAL_SEMANTICS.md`, `docs/AUTORAG_INTEGRATION.md`, `docs/BENCHMARK_UX.md`, `AGENTS.md`

---

## 체크리스트 운영 원칙 (Binding Operating Rules)

1. **코드 존재 ≠ 완료**: 코드가 작성되었다는 이유만으로 항목을 완료(`[x]`) 처리하지 않는다.
2. **실제 증거 필수**: 실제 테스트 실행 결과, 커맨드 종료 코드, 로그 또는 인간 검토 기록 등 검증 가능한 증거가 기록되어야만 완료 처리한다.
3. **실패·부분 구현 완료 금지**: 테스트 실패, 미지원 기능, 부분 구현 또는 우회 통과는 절대 완료로 표시하지 않는다.
4. **Mock과 실제 통합 엄격 구분**: 결정론적 단위 테스트(Mock/In-Memory Fixture)와 실제 API 통합(`@autorag/librarian`, Qwen API, Z3)을 분리 표기하며, Mock 결과를 실제 통합 증거로 기재하지 않는다.
5. **회귀 재검증 의무**: 기존 완료 항목에 영향을 주는 코드·계약·명세 변경이 발생하면 해당 항목 및 연결된 `REQ-REG-*` 항목을 미완료로 되돌리고 재검증 후 증거를 갱신한다.
6. **Gate 연동 갱신**: 각 작업 및 Gate 종료 시 `CHECKLIST.md`와 `STATUS.md`를 함께 갱신하며, Gate 통과는 해당 Phase의 모든 필수(`P0`) 항목이 증거와 함께 완료된 경우에만 선언한다.
7. **명세-체크리스트 동기화**: 명세(`SPEC.md`, `IMPLEMENTATION_PLAN.md`, `docs/*.md`) 변경 시 관련 요구사항 ID, 판정 기준, 검증 항목도 함께 갱신한다.
8. **테스트 약화·조작 금지**: 체크리스트를 충족하기 위해 테스트 검증 범위를 축소하거나 어설션을 약화하거나 `top_k`·문서·골드 라벨·결과를 사후 조작하지 않는다.

---

## Gate 0 — 조기 통합 검증, 런타임 및 계약 동결 (Phase 0)

| ID | 검증할 기능 (출처 · 작업 ID) | 우선순위 | 완료 판정 기준 | 검증 방법 | 상태 | 실제 검증 증거 (명령·출력·SHA) |
|---|---|---|---|---|---|---|
| `REQ-G0-01` | Git 초기화, 비밀 차단 `.gitignore` 및 Vitest 순차 실행 골격 (`SPEC §9`, `T0-01`) | P0 | `git status` 정상; `.env*`, `.autorag-runtime/`, `node_modules/`, `dist/` 차단; 추적 비밀 0건; 실제 설치 `vitest` 버전에 맞는 단일 워커/순차 설정 적용 | `git status`, `tsc --noEmit`, 설정 검증 | `[ ]` | `NOT VERIFIED` |
| `REQ-G0-02` | `@autorag/librarian` 실제 버전·공개 `.d.ts` 및 지원 설정 감사 (`AUTORAG_INTEGRATION §1, §6`, `T0-02`) | P0 | 실제 설치 버전과 `createAutoRAGLite`, `refresh`, `retrieve`, `AutoRAGAgent.searchDocuments`, `recordReport` 선언 및 `CliConfig` 지원 옵션(`"everything": false`, `minSync.embedder` 등)이 추측 없이 확인·기록됨 | `.d.ts` 대조 & ESM import 검사 | `[ ]` | `NOT VERIFIED` |
| `REQ-G0-03` | 프로젝트 경로 격리 `AutoRAGLite` 실제 검색, dense 임베더 메모리 측정 및 정상 해제 (`AUTORAG_INTEGRATION §5–6`, `T0-03`) | P0 | `~/.autorag` 미변경, 프로젝트 격리 문서만 인덱싱, 단일 인스턴스 `refresh()`+`retrieve()` 성공, dense 임베더 초기화·실제 메모리 측정(필요시 공식 대체 설정 검증), 종료 시 핸들 정상 해제 | 실제 SDK 스모크 실행 (Live) | `[ ]` | `NOT VERIFIED` |
| `REQ-G0-04` | **Early Integration Gate**: Qwen 연결·구조화 출력·Thinking 제어 및 `AutoRAGAgent` provider + `jev.backend: "sllm"` 초기 probe 검증 (`AUTORAG_INTEGRATION §5–6`, `T0-04`) | P0 | 실제 Qwen 연결, 구조화 출력/Thinking 제어 지원 여부 실측(지원 확인된 옵션만 사용), `AutoRAGAgent` provider 설정 및 `jev.backend: "sllm"` 초기 probe(`searchDocuments`) 호환성이 Phase 0에서 실측 기록됨(비밀 노출 0건) | 실제 조기 통합 스모크 실행 (Live) | `[ ]` | `NOT VERIFIED` |
| `REQ-G0-05` | Z3 런타임 재사용, 요청별 Solver 격리 및 추적 코어/해제 스모크 (`CONTRACTS §3`, `SPEC §9`, `T0-05`) | P0 | 프로세스 단일 Z3 런타임 재사용 위에서 독립 `Solver`별 `addAndTrack`+`unsatCore()`+`timeout` 및 상호 무간섭 확인(비호환 시 Python 사이드카 전환 및 종료 해제 확인) | 실제 Z3 스모크 실행 (Keyless, Real Z3) | `[ ]` | `NOT VERIFIED` |
| `REQ-G0-06` | `docs/CONTRACTS.md` Gate 0 동결 및 모델 한계 기반 배치/타임아웃 확정 (`AGENTS.md`, `CONTRACTS`, `T0-06`) | P0 | 도메인/API 계약 시그니처, 실측 모델 한계 기반 배치 크기, `request_timeout_ms`가 확정되어 `STATUS.md`에 기록됨 | 문서 대조 + `STATUS.md` 확인 | `[ ]` | `NOT VERIFIED` |

---

## Gate 1 — 결정론적 형식 검증 코어 (Phase 1, Keyless Unit Tests)

| ID | 검증할 기능 (출처 · 작업 ID) | 우선순위 | 완료 판정 기준 | 검증 방법 | 상태 | 실제 검증 증거 (명령·출력·SHA) |
|---|---|---|---|---|---|---|
| `REQ-G1-01` | Canonical Symbol Registry 화이트리스트 (`QF_LIA` 정수 5종 + Boolean 11종 + 정형 정책 파라미터) (`CONTRACTS §2`, `T1-01`) | P0 | `docs/CONTRACTS.md §2`의 정수(천 원 `krw_k`, 만 건 `man`) 및 Boolean 심볼과 정책 파라미터만 허용; 미등록 심볼, 음수, 부적합 연산자, 자유 수식 문자열, 모호한 단위(월/년) 거부 | 단위 테스트 (`tests/unit/`, Keyless) | `[ ]` | `NOT VERIFIED` |
| `REQ-G1-02` | `rule_id`·`PolicyRef` 분리, 복합 의무(깊이 ≤2), 복수 조항 유예(`override_target_refs[]`) 및 `RepairSuggestion` 스키마 (`CONTRACTS §1`, `FORMAL §2–3`, `T1-02`) | P0 | 내부 `rule_id`와 `PolicyRef` 분리, 복합 `and`/`or` 의무·`policy_parameter`·`derived_trigger`·`override_target_refs[]`·`RepairSuggestion` 엄격 검증; 미지 필드·타입 불일치·원시 SMT 문자열 거부 | 단위 테스트 (`tests/unit/`, Keyless) | `[ ]` | `NOT VERIFIED` |
| `REQ-G1-03` | 규칙·문서 사실(`DocumentFactCandidate`) 통합 검증 및 통제된 인용 정규화 (`CONTRACTS §1–2`, `FORMAL §2–3`, `T1-03`) | P0 | 규칙과 문서 사실 모두 단일 `evidence_id` 일치·인용 정규화(숫자·단위·연산자·부정·어순 보존, 퍼지 금지, `raw_quote`+`normalized_quote` 보존)·`manifest.json` 권한/유효기간 검증 적용; 승인 사실은 권한·리소스·유효기간·원문 모두 확인 시만 채택 | 단위 테스트 (`tests/unit/`, Keyless) | `[ ]` | `NOT VERIFIED` |
| `REQ-G1-04` | Tri-state 사실 관리, 출처 분리 및 충돌 사실 보류 (`CONTRACTS §1–2`, `FORMAL §2`, `T1-02`, `T1-03`) | P0 | `TRUE`/`FALSE`/`UNKNOWN` 명시(`UNKNOWN`→`FALSE` 기본 변환 금지); `user_request`와 `document_evidence` 분리; 충돌하는 승인/문서 사실을 임의 선택하지 않고 `CONFLICTING`으로 분류 | 단위 테스트 (`tests/unit/`, Keyless) | `[ ]` | `NOT VERIFIED` |
| `REQ-G1-05` | 결정론적 `PolicyRef` 오버라이드 해석 및 전이 근거 보존 (`FORMAL §4.1, §4.3`, `T1-04`) | P0 | 단일 대상 일치·상위 권한·적용 범위·시행일·명시적 대체 관계·확인된 `has_approval=TRUE` 모두 검증 시에만 대상 의무만 `OVERRIDDEN` 전이; 복수 매칭 시 임의 선택·일괄 비활성화 금지(`OVERRIDE_AMBIGUOUS`); 모든 상태 변경 근거를 `StateTransition[]`에 보존 | 단위 테스트 (`tests/unit/`, Keyless) | `[ ]` | `NOT VERIFIED` |
| `REQ-G1-06` | 순환 참조·미존재 대상·충돌 복수 예외 및 단조성 방어 (`FORMAL §4.1–4.3`, `T1-04`) | P0 | 순환 오버라이드, 미존재 대상 참조, 충돌하는 복수 예외를 명시적 진단 및 `INDETERMINATE`로 처리; 매 라운드 규칙 삭제 없이 처음부터 활성 집합 재구성 | 단위 테스트 (`tests/unit/`, Keyless) | `[ ]` | `NOT VERIFIED` |
| `REQ-G1-07` | 유한 미확인 사실 분기 (`FORMAL §4.4`, `T1-04`) | P0 | 핵심 `UNKNOWN` Boolean 사실 최대 3개(≤8개 분기) 열거; 초과 시 `INDETERMINATE`; Solver의 미확인 사실·승인 임의 선택 금지 | 단위 테스트 (`tests/unit/`, Keyless) | `[ ]` | `NOT VERIFIED` |
| `REQ-G1-08` | Deterministic SMT Compiler (`FORMAL §5`, `T1-05`) | P0 | 검증된 `ACTIVE` 규칙·도메인 비음수·사실·Stage-3 `action`을 추적 ID(`policy`/`assumption`/`action`/`domain`)로 결정론적 변환; Stage 2에 `action` 제외 | 단위 테스트 (`tests/unit/`, Keyless) | `[ ]` | `NOT VERIFIED` |
| `REQ-G1-09` | 런타임 재사용·요청별 Solver 격리 Z3 3단계 검증 + Stage 4 허용 구간/Counterfactual Repair (`CONTRACTS §3`, `FORMAL §5`, `T1-06`) | P0 | 프로세스 Z3 런타임 재사용 + 매 체크 신규 `Solver` 격리; Stage 1→2→3 순차 검증 + 본 판정/승인/규정 불변 상태에서 `RepairSuggestion[]`(허용 구간 및 계약 옵션 대안) 산출, 타임아웃 `UNKNOWN` 처리 | 단위 테스트 (`tests/unit/`, Keyless, Real Z3) | `[ ]` | `NOT VERIFIED` |
| `REQ-G1-10` | UNSAT Core Analyzer 및 `PolicyRef` 기반 `ConflictSignature` (`CONTRACTS §1`, `FORMAL §7`, `T1-07`) | P0 | Stage 2 `UNSAT` 시 `policy` 추적 ID와 `PolicyRef`를 원문 출처·심볼과 매핑해 결정론적 `signature_hash` 생성(검증 없는 minimality 주장 금지) | 단위 테스트 (`tests/unit/`, Keyless, Real Z3) | `[ ]` | `NOT VERIFIED` |
| `REQ-G1-11` | Decision Engine 종합 판정, 교란 분리 및 `ScopeAndLimitations` (`FORMAL §3, §6`, `T1-08`) | P0 | `OUT_OF_SCOPE` 교란 규칙은 `NOT_APPLICABLE`로 분리(오기권 방지), 범위 내/모호 거부·미지원·충돌 사실·오버라이드 모호성·LLM 저신뢰 규칙 미제외 원칙 준수; `ScopeAndLimitations`에 의미/형식 보장 경계 명시 | 단위 테스트 (`tests/unit/`, Keyless) | `[ ]` | `NOT VERIFIED` |
| `REQ-G1-12` | Gate 1 필수 17개 시나리오(Project Alpha 3단계 포함) 및 결정론 반복성 전수 통과 (`FORMAL §9`, `T1-09`) | P0 | `FORMAL_SEMANTICS.md §9`의 17개 시나리오(기본+회귀+Project Alpha `QF_LIA` 3단계+2회 연속 반복 결정론)가 skip 0건으로 100% 통과 | `vitest run tests/unit` (Keyless, Real Z3) | `[ ]` | `NOT VERIFIED` |
| `REQ-G1-13` | 양방향 함의 검사 (`entailment`) (`FORMAL §5`, `T1-10`) | P1 | Stage 2 `SAT` 이후에만 함의·반박·미결정·판정불가 정확히 판별 | 단위 테스트 (`tests/unit/`, Real Z3) | `[ ]` | `NOT VERIFIED` |
| `REQ-G1-14` | SAT witness 모델, 반례 모델, 허용 구간 계산 (`FORMAL §8`, `T1-10`) | P1 | witness/반례 모델 및 활성 제약 전체 기반 정확한 `retention_days` 허용 구간 산출 | 단위 테스트 (`tests/unit/`, Real Z3) | `[ ]` | `NOT VERIFIED` |

---

## Gate 2 — Qwen 배치·증분 추출, AutoRAG 및 폐루프 통합 (Phase 2, Live Integration)

| ID | 검증할 기능 (출처 · 작업 ID) | 우선순위 | 완료 판정 기준 | 검증 방법 | 상태 | 실제 검증 증거 (명령·출력·SHA) |
|---|---|---|---|---|---|---|
| `REQ-G2-01` | 프로세스 재사용·경로 격리 AutoRAG Retrieval Adapter (`AUTORAG_INTEGRATION §5`, `T2-02`) | P0 | 반복 초기화 없이 프로젝트 격리 경로만 인덱싱·검색(`top_k` 명시), `doc_code`·해시·측정 위치·원형 `diagnostics`/`unsearched` 반환, 종료 시 정상 해제, 기능 중복 구현 0건 | 통합 테스트 (`tests/integration/`, Live AutoRAG) | `[ ]` | `NOT VERIFIED` |
| `REQ-G2-02` | `evidence_id` 배치·증분 Qwen 추출, 출처 혼합 방지, 부분 재시도 및 계측 (`SPEC §3 #7–8, §7 #2`, `T2-03`) | P0 | 모델 한계 반영 다중 청크 배치 추출, 신규·변경 근거만 증분 추출, 미존재/타문서 인용 혼합 거부, 부분 실패 시 성공분 보존+실패분만 ≤1회 재시도, 실측 지원 시만 구조화/Thinking 옵션 사용, `ExtractionMetrics`(호출 수·토큰·재시도·지연) 기록 | 단위 + 통합 테스트 (`tests/integration/`, Live Qwen) | `[ ]` | `NOT VERIFIED` |
| `REQ-G2-03` | Conflict-Driven & Gap-Driven Retrieval Planner (`FORMAL §7`, `T2-04`) | P0 | `ConflictSignature`(`PolicyRef` 코어) 또는 핵심 `UNKNOWN` 공백으로부터 라운드당 ≤3개 중복 제거 쿼리 생성(인공 단서 하드코딩 금지); 총 추가 라운드 ≤2회; 시그니처 반복 시 즉시 종료 | 단위 테스트 (`tests/unit/`, Keyless) | `[ ]` | `NOT VERIFIED` |
| `REQ-G2-04` | 요청 격리 Verification Orchestrator, Round-0 완결 및 동일 근거 종료 (`SPEC §7 #11`, `T2-05`) | P0 | 요청 간 규칙·사실·Solver·Trace 비혼합, Round-0 충분 시 추가 검색 없이 정상 판정, 재검색 시 신규·변경 근거 0건이면 즉시 반복 종료, 타임아웃/취소 시 `INDETERMINATE`+`StructuredError` | 단위 + 통합 테스트 (`tests/unit`, `tests/integration`) | `[ ]` | `NOT VERIFIED` |
| `REQ-G2-05` | 요청별 격리 Verification Trace (`src/telemetry/`) 및 비밀 마스킹 (`CONTRACTS §1`, `T2-01`, `T2-06`) | P0 | `run_id`별 독립 `TraceEvent[]`에 모든 단계·실제 쿼리·증거 ID·상태 전이·`ExtractionMetrics` 기록, 타 요청 혼입 0건, 비밀 노출 0건 | 단위 + 통합 테스트 + 비밀 스캔 | `[ ]` | `NOT VERIFIED` |
| `REQ-G2-06` | UNSAT Core 기반 실제 폐루프 충돌 해결 및 Round-0 완결 검증 (`SPEC §2, §6`, `T2-06`) | P0 | 실제 AutoRAG+Qwen+Z3에서 (a) 초기 충돌→UNSAT Core→실제 재검색→신규 예외·승인 획득→증분 추출→`OVERRIDDEN` 해결 및 (b) 초기 검색만으로 정답 찾는 정상 사례 모두 실제 trace로 입증 | 실제 통합 테스트 (`tests/integration/`, Live) | `[ ]` | `NOT VERIFIED` |
| `REQ-G2-07` | 미해결 충돌 및 무권한/미확인 승인 안전 종료 검증 (`SPEC §6`, `FORMAL §6`, `T2-06`) | P0 | 예외 없는 모순은 재검색 후에도 `CONFLICT` 유지; 무권한/미확인/충돌 승인은 `INDETERMINATE` 종료(`COMPLIANT` 오판 0건) | 실제 통합 테스트 (`tests/integration/`, Live) | `[ ]` | `NOT VERIFIED` |
| `REQ-G2-08` | 선택적 `AutoRAGLite.recordReport` 영속화 연동 (`AUTORAG_INTEGRATION §4`, `T2-07`) | P2 | 공개 `recordReport` API로 범위·한계 포함 리포트 저장 | 통합 테스트 (`tests/integration/`, Live) | `[ ]` | `NOT VERIFIED` |

---

## Gate 3 — 공정 합성 코퍼스 및 비교 벤치마크 (Phase 3)

| ID | 검증할 기능 (출처 · 작업 ID) | 우선순위 | 완료 판정 기준 | 검증 방법 | 상태 | 실제 검증 증거 (명령·출력·SHA) |
|---|---|---|---|---|---|---|
| `REQ-G3-01` | 실제 업무 문서를 모사한 공정 합성 코퍼스 및 `manifest.json` (`BENCHMARK_UX §1`, `T3-01`) | P0 | `data/policies/` 15–18개 문서가 실제 업무 문서 어휘·구조를 따르며 VeriRAG 전용 인위적 단서·정답 키·문서 은닉이 0건임; `manifest.json`(`doc_code`, 권한, 날짜) 검증 통과 | 파일/스키마 검사 + 인덱싱 확인 | `[ ]` | `NOT VERIFIED` |
| `REQ-G3-02` | 15문항·정답·사전 고정 `top_k` 실험 전 동결 (`BENCHMARK_UX §1`, `T3-02`) | P0 | 6개 범주 15문항, 골드 라벨, `top_k` 및 검색 예산 설정이 실험 실행 전에 인간 검토를 거쳐 커밋 동결됨; 실험 후 사후 조정 0건 | Git 커밋 SHA + 인간 검토 기록 | `[ ]` | `NOT VERIFIED` |
| `REQ-G3-03` | 3단계 점진 비교군 구성: `1. 일반 AI (plain_llm_rag)` · `2. AutoRAG (autorag_agent)` · `3. AutoRAG + VeriRAG (verirag)` (`BENCHMARK_UX §2`, `CONTRACTS §1`, `T3-03`) | P0 | 동일 문서 집합·동일 질문·사전 고정 `top_k` 위에서 단순 1회 검색+Qwen(`plain_llm_rag`, 무문서 허수아비 금지) 및 정상 전체 `AutoRAGAgent`(`autorag_agent`)가 동작하며 검색 횟수·토큰 예산·Jev 설정 차이가 명시됨(연결 오류 시 원문 그대로 공개) | 실제 비교군 스모크/실행 로그 | `[ ]` | `NOT VERIFIED` |
| `REQ-G3-04` | 3자 비교 Benchmark Runner 투명 집계 (**Type A 오승인 · Type B 불가능 대안 환각** · Round-0 정상 인정 · 실패 공개) (`BENCHMARK_UX §2–3`, `T3-04`) | P0 | `temperature=0` 정직 실행으로 `plain_llm_rag`/`autorag_agent`/`verirag` 3자 모두에 대해 Type A(`false_approval_count`), Type B(`type_b_impossible_alt_count`), 정확도, 기권율, Round-0 vs `round >= 1` 해결, 지연/호출 수/토큰 및 모든 실패·오류 원문이 저장됨 | `benchmark/results.json` & `report.md` 검사 | `[ ]` | `NOT VERIFIED` |
| `REQ-G3-05` | 무재검색 Ablation (`max_extra_rounds = 0`) (`BENCHMARK_UX §2`, `T3-05`) | P1 | 동일 동결 문항·`top_k`에서 재검색 비활성화 ablation 실측 기록 | 실제 실행 결과 검사 | `[ ]` | `NOT VERIFIED` |
| `REQ-G3-06` | LLM 단독 자기점검 대조군 (`BENCHMARK_UX §2`, `T3-05`) | P2 | 동일 Qwen 단독 자기점검 결과 기록 | 실제 실행 결과 검사 | `[ ]` | `NOT VERIFIED` |

---

## Gate 4 — 요청 격리 HTTP API 및 검증 대시보드 (Phase 4)

| ID | 검증할 기능 (출처 · 작업 ID) | 우선순위 | 완료 판정 기준 | 검증 방법 | 상태 | 실제 검증 증거 (명령·출력·SHA) |
|---|---|---|---|---|---|---|
| `REQ-G4-01` | Localhost FastAPI(`127.0.0.1:8000`) 엔드포인트, 요청 격리 및 리소스 정상 해제 (`API_CONTRACT.md`, `T4-01`, `T4-03`) | P0 | `127.0.0.1:8000` 바인딩, 크기·경로 제한, 동시 요청 비간섭, 종료 시 정상 해제, 비밀 노출 0건으로 계약 엔드포인트 동작 | API 통합 테스트 (`pytest`) | `[ ]` | `NOT VERIFIED` |
| `REQ-G4-02` | 웹 감사 콘솔 필수 패널 및 **시나리오 1·2 프리셋 버튼(`[시나리오 2: 부장님 이메일 지시 검증]` 포함)** (`UI_SPEC.md`, `EXECUTION_PLAN.md`, `T4-02`, `T4-03`) | P0 | 10개 문서 PolicyRail, 시나리오 1·2 프리셋 버튼, 판정 배너, 2분할 비교, Z3Panel(Core·분기·반사실 대안), EvidenceGrid, 우측 LogDrawer가 실제 서버 응답으로 읽기 전용 렌더링됨 | 빌드 + 브라우저/E2E 확인 | `[ ]` | `NOT VERIFIED` |
| `REQ-G4-03` | UI 무결성 원칙 (판정 변조 금지·허위 진행 금지·오류/기권 일급 표시) (`CONTRACTS §5`, `T4-02`, `T4-03`) | P0 | 클라이언트 판정 수정 0건, 가짜 진행 애니메이션 0건, 오류·`INDETERMINATE` 일급 표시 | 코드 검토 + E2E 확인 | `[ ]` | `NOT VERIFIED` |
| `REQ-G4-04` | 실행 기록 Export 및 선택적 SSE 스트리밍 (`SPEC §4`, `T4-04`) | P1 | 격리된 `run_id` Trace JSON 다운로드 및 실제 이벤트 SSE 동작 | API/브라우저 확인 | `[ ]` | `NOT VERIFIED` |

---

## Gate 5 — 통합 QA, 필수 회귀 스위트 및 인간 의미 검토 (Phase 5)

| ID | 검증할 기능 (출처 · 작업 ID) | 우선순위 | 완료 판정 기준 | 검증 방법 | 상태 | 실제 검증 증거 (명령·출력·SHA) |
|---|---|---|---|---|---|---|
| `REQ-G5-01` | 전체 TypeScript 타입 검사 및 프로덕션 빌드 (`SPEC §10`, `T5-01`) | P0 | 백엔드·프론트엔드 `tsc --noEmit` 및 `build` 오류 0건, 종료 코드 0 | CLI 실행 (`typecheck`, `build`) | `[ ]` | `NOT VERIFIED` |
| `REQ-G5-02` | 적대적·경계 케이스, 권한 위계 및 안티-하드코딩 일반화(`REQ-REG-01`~`12`) 통합 검증 (`EXECUTION_PLAN.md`, `T5-02`) | P0 | 모든 적대적 경계 케이스와 아래 `REQ-REG-01`~`REQ-REG-12` 전 항목(미지의 변형 쿼리 2건 동적 검증 포함)이 skip 0건, 오승인 0건, 하드코딩 분기 0건으로 통과 | `pytest` 회귀·일반화 스위트 | `[ ]` | `NOT VERIFIED` |
| `REQ-G5-03` | 브라우저 E2E 핵심 시나리오 검증 (`BENCHMARK_UX §5–6`, `T5-03`) | P0 | 정상, 위반, Core 재검색 해결, Round-0 해결, 미해결 충돌, 무권한/미확인 승인 기권 시나리오 브라우저 E2E 통과 | E2E 테스트 (`tests/e2e/`) | `[ ]` | `NOT VERIFIED` |
| `REQ-G5-04` | 비밀 누출, 경로 격리(`~/.autorag` 미오염), 개인정보 및 라이선스 감사 (`AGENTS.md #7`, `T5-04`) | P0 | 비밀 검출 0건, 프로젝트 외 문서 인덱싱 0건, 합성 데이터만 전송, 라이선스 이상 0건 | 스캔 명령 + `git diff` 검사 | `[ ]` | `NOT VERIFIED` |
| `REQ-G5-05` | 인간 소유자 핵심 로직 및 벤치마크 공정성 의미 검토 (`AI_POLICY`, `T5-05`) | P0 | 소유자가 Validator, Activation(`PolicyRef`), Compiler, Orchestrator 코드와 벤치마크 공정성을 직접 검토·승인함 | 인간 검토 서명 (`STATUS.md`) | `[ ]` | `NOT VERIFIED` |

---

## Mandatory Regression Matrix — 12대 필수 회귀 및 일반화 검증 항목 (`v1.5`–`v1.8` Hardening)

| ID | 검증할 회귀 시나리오 (연결 작업 ID) | 우선순위 | 완료 판정 기준 | 검증 방법 | 상태 | 실제 검증 증거 (명령·출력·SHA) |
|---|---|---|---|---|---|---|
| `REQ-REG-01` | 다중 규칙 조항의 override 참조 모호성 (`T1-04`, `T1-09`, `T5-02`) | P0 | `override_target_ref`(`PolicyRef`)에 일치하는 대상 규칙이 2개 이상일 때 임의 단건 선택도 일괄 비활성화도 하지 않고 `OVERRIDE_AMBIGUOUS` 진단과 함께 `INDETERMINATE` 반환 | 단위 회귀 테스트 (`tests/unit/`) | `[ ]` | `NOT VERIFIED` |
| `REQ-REG-02` | 순환 override, 미존재 대상 및 충돌 복수 예외 (`T1-04`, `T1-09`, `T5-02`) | P0 | 순환 참조(`A→B→A`), 존재하지 않는 `PolicyRef` 대상, 동일 규칙에 대한 상충 복수 예외 발생 시 명시적 진단 코드와 `INDETERMINATE` 반환 및 전이 근거 보존 | 단위 회귀 테스트 (`tests/unit/`) | `[ ]` | `NOT VERIFIED` |
| `REQ-REG-03` | 권한 없는 문서의 승인 사실 거부 (`T1-03`, `T1-09`, `T5-02`) | P0 | 승인 권한이 없는 일반 문서·타 리소스·만료 기간 문서에서 추출된 `has_approval=TRUE`가 `REJECTED` 처리되어 절대 채택되지 않음 | 단위 회귀 테스트 (`tests/unit/`) | `[ ]` | `NOT VERIFIED` |
| `REQ-REG-04` | 서로 충돌하는 승인 사실의 판단 보류 (`T1-03`, `T1-04`, `T1-08`, `T1-09`, `T5-02`) | P0 | 검증된 근거들 사이에 `has_approval=TRUE`와 `has_approval=FALSE`가 충돌할 때 임의 선택 없이 `CONFLICTING` → `INDETERMINATE` 반환 | 단위 회귀 테스트 (`tests/unit/`) | `[ ]` | `NOT VERIFIED` |
| `REQ-REG-05` | 인용 정규화 이후 숫자·단위·연산자·부정·어순 보존 (`T1-03`, `T1-09`, `T5-02`) | P0 | 마크다운/공백/유니코드 따옴표 차이는 통과하되 숫자·단위·비교연산자·부정어·어순이 변조된 인용 및 유사도 기반 부분 불일치 인용은 `REJECTED`되며 `raw_quote`·`normalized_quote`가 모두 보존됨 | 단위 회귀 테스트 (`tests/unit/`) | `[ ]` | `NOT VERIFIED` |
| `REQ-REG-06` | 비적용 교란 문서에 의한 잘못된 판단 보류 방지 (`T1-03`, `T1-04`, `T1-08`, `T1-09`, `T5-02`) | P0 | 범위·유효기간 불일치가 확정된(`OUT_OF_SCOPE`) 교란 규칙은 미지원 표현이 있어도 `NOT_APPLICABLE`로 분류되어 정상 판정을 막지 않으며, 반대로 범위 모호(`AMBIGUOUS`) 미지원 규칙 및 LLM 저신뢰 중요 규칙은 누락 없이 보존됨 | 단위 회귀 테스트 (`tests/unit/`) | `[ ]` | `NOT VERIFIED` |
| `REQ-REG-07` | 배치 추출에서 문서 간 출처 혼합 방지 (`T1-03`, `T2-03`, `T5-02`) | P0 | 다중 청크 배치 추출 시 존재하지 않는 `evidence_id` 참조 또는 다른 문서 청크의 문장을 인용한 항목은 즉시 `REJECTED`되며, 부분 실패 시 성공 청크는 보존되고 실패 청크만 ≤1회 재시도됨 | 단위 + 통합 회귀 테스트 | `[ ]` | `NOT VERIFIED` |
| `REQ-REG-08` | 요청 간 Solver·규칙·사실·Trace 상태 격리 (`T0-05`, `T1-06`, `T2-01`, `T2-05`, `T2-06`, `T4-01`, `T4-03`, `T5-02`) | P0 | 공유 Z3/`AutoRAGLite` 런타임 위에서 연속 및 동시 실행된 서로 다른 요청들의 Solver 제약식·규칙·사실·`TraceEvent[]`가 절대 혼합되지 않음 | 단위 + API 동시성 회귀 테스트 | `[ ]` | `NOT VERIFIED` |
| `REQ-REG-09` | 초기 검색만으로 정답을 찾는 정상 사례 (`T1-08`, `T2-05`, `T2-06`, `T3-04`, `T5-02`) | P0 | Round 0 초기 검색에서 이미 정책·예외·승인 근거가 모두 확보된 경우 불필요한 재검색 강제 없이 `retrieval_rounds = 0`으로 정확한 판정을 반환하고 평가에서도 정상 사례로 처리됨 | 단위 + 라이브 통합 회귀 테스트 | `[ ]` | `NOT VERIFIED` |
| `REQ-REG-10` | 동일한 근거가 재검색된 경우의 증분 스킵 및 반복 종료 (`T2-03`, `T2-04`, `T2-05`, `T2-06`, `T5-02`) | P0 | 재검색 라운드에서 동일 `content_hash` 근거만 반환되거나 `signature_hash`가 반복될 때 이미 추출된 근거를 재추출하지 않고 루프를 즉시 안전 종료함 | 단위 + 라이브 통합 회귀 테스트 | `[ ]` | `NOT VERIFIED` |
| `REQ-REG-11` | `QF_LIA` 선형 산술 전역 UNSAT, 조건부 유예(`has_kr_mirroring`) 분기 및 Counterfactual Repair 불변성 검증 (`T1-05`, `T1-06`, `T1-09`, `T5-02`) | P0 | Project Alpha 3단계(① 월간 무예외 `Global UNSAT` + 5개 조항 코어 + `feasible=null`, ② `EX-2026-09` 회수 시 `has_kr_mirroring` 분기: `FALSE→UNSAT`, `TRUE→[180,180]` 1,560만 원 / 요청 90일 거절, ③ Repair `is_annual=TRUE→[60,90]`, `d=90` 864만 원)가 본 판정·승인·규정 변조 없이 Keyless Z3에서 정확히 성립함 | 단위 회귀 테스트 (`pytest`, Real Z3) | `[ ]` | `NOT VERIFIED` |
| `REQ-REG-12` | 비정형 채널 권한 위계(`OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT`), 안티-하드코딩 및 **미지의 변형 쿼리 2건 일반화 검증** (`T1-05`, `T3-01`, `T5-02`) | P0 | ① 시나리오 2(`09_email_director_kim.md` + `10_chat_project_alpha.md`)에서 부서장 이메일 전결·만료 예외(`EX-2025-04`)·구두 교감이 `formal_ciso_approval=False`로 기각되고 분할 청구(`550만+470만=1,020만`) 감사 발동으로 `REJECTED`됨, ② `backend/`에 시나리오명/인물명/`8640000` 리터럴 `if/else` 분기가 0건임, ③ 프리셋 외 **미지의 변형 쿼리 2건**(예산·기간·결재 채널 변경)에서 Z3가 동적으로 상이한 수치·판정을 정확히 산출함 | `pytest` 일반화 단위 테스트 + 정적 코드 스캔 | `[ ]` | `NOT VERIFIED` |

---

## Release Gate — 재현 문서화, 3분 데모 및 최종 제출

| ID | 검증할 기능 (출처 · 작업 ID) | 우선순위 | 완료 판정 기준 | 검증 방법 | 상태 | 실제 검증 증거 (명령·출력·SHA) |
|---|---|---|---|---|---|---|
| `REQ-REL-01` | 실제 구현 및 3자 실측 수치·비교군 차이 기반 `README.md` (`SPEC §6, §10`, `T5-06`) | P0 | 실행 명령(Keyless vs Live 구분), 3자 비교(`plain_llm_rag` / `autorag_agent` / `verirag`) 실측 지표(`false_approval_count`·정확도·충돌 해결), 검색/토큰 예산 차이, 실험 실패/한계, AI 활용 및 인간 검토 내역이 구현과 100% 일치 | README vs 구현/실측 대조 | `[ ]` | `NOT VERIFIED` |
| `REQ-REL-02` | 3분 발표/데모 영상 검증 (오승인 차단 + UNSAT Core 해결 + 3자 실측 비교, 과장 금지) (`BENCHMARK_UX §7`, `T5-06`) | P0 | 실제 실행 기반 0–180초 구성(오승인 사고 차단 + Core 재검색 적법 예외 해결 대비 + 3자 실측 비교표 + 한계 명시), 조작 출력 0건, 과장 주장("최초 SMT RAG", "환각 제거 보장", "자동 승인") 0건 | 영상 및 주장 대조 | `[ ]` | `NOT VERIFIED` |
| `REQ-REL-03` | 최종 `CHECKLIST.md` / `STATUS.md` 정합성 및 소유자 제출 승인 (`AGENTS.md`, `T5-06`) | P0 | 모든 P0 및 `REQ-REG-01`~`10` 실제 증거 기록 완료, 미구현 P1/P2는 명시적 `[ ]` 유지, 전체 `git diff` 소유자 승인 | 최종 감사 + 소유자 승인 | `[ ]` | `NOT VERIFIED` |
