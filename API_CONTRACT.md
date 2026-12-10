# VeriRAG — API & Data Contract (SSOT)

Version 1.1 (SSOT 확정 — 시나리오 2 비정형 문서·권한 위계·안티-하드코딩 반영) | 2026-12-10 | Base URL: `http://localhost:8000` (서버 바인딩은 `127.0.0.1:8000` loopback 전용)

**이 문서는 VeriRAG의 유일한 API/데이터 기준(SSOT)이다.** HTTP 엔드포인트, 요청·응답 형태, 판정 enum(`verdict` + `ssot_verdict`), 에러 코드, 백엔드 서버 스택은 이 문서만을 따른다. 다른 문서와 충돌하면 이 문서가 우선한다.

- **백엔드 스택**: Python **FastAPI**, `127.0.0.1:8000` loopback 전용. Z3는 PyPI `z3-solver` `5.5.0.0`. `@autorag/librarian`(npm)은 Node 하위 프로세스로 호출하고 실제 실행 커맨드를 `execution_logs.autorag_steps[].command`에 그대로 기록한다. 프론트는 React/Vite(UI는 `UI_SPEC.md`).
- **도메인 레코드**(`PolicyRef`, `FactAssertion`, `Evidence`, `ValidatedRule`, `SolverResult`, `StructuredError` 등), Canonical Symbol Registry, 솔버 격리 규칙, `ssot_verdict` 5종(`COMPLIANT | VIOLATION | CONFLICT | INDETERMINATE | INVALID_INPUT`) 정의는 `docs/CONTRACTS.md` §1–3을 **참조로 승계**하며 여기서 재정의하지 않는다. 이 문서의 응답 필드는 내부 `VerifyResult`에서 **결정론적으로 파생된 투영(projection)** 이다.
- `docs/CONTRACTS.md` §4(HTTP Interface)와 Hono/Node 서버 관련 기술은 **Deprecated** — 이 문서로 대체됨.

---

## 0. 결정 기록 (구 `docs/CONTRACTS.md` v1.7 대비, 2026-12-10 오너 확정)

| 항목 | 확정안 (본 문서) | 대체된 구 기준 (`docs/CONTRACTS.md` v1.7) | 비고 |
|---|---|---|---|
| 백엔드 프레임워크 | FastAPI (Python), `127.0.0.1:8000` | Hono (Node), `127.0.0.1` | `@autorag/librarian`은 Node 하위 프로세스(CLI)로 호출. Z3는 PyPI `z3-solver 5.5.0.0` (`backend` 값 `z3_python_sidecar`) |
| 문서 목록 | `GET /api/policies` | `GET /api/documents` | 폐기. 데이터 출처는 동일하게 trusted `manifest.json` |
| 판정 enum | `verdict`(`REJECTED \| CONDITIONAL_APPROVAL \| APPROVED`) + `ssot_verdict` **병기** | `verdict`(`COMPLIANT \| … \| INVALID_INPUT`) 단독 | fail-closed 보장을 위해 원본 `ssot_verdict`를 숨기지 않음 (§4.4 매핑표). `INVALID_INPUT`은 HTTP `400` |
| Request | `query`(필수) + `include_baseline` + `as_of_date`(선택) | `VerifyRequest`(`question`, `resource_id`, `as_of_date`, `action`, `facts`, … 필수) | `VerifyRequest`는 HTTP 본문이 아닌 **서버 내부 레코드**. 서버가 `query`를 Qwen typed IR로 파싱해 구성(사실 provenance = `user_request`). 필수 사실 누락 시 `INDETERMINATE` |
| `GET /api/health` 키 | `llm` | `qwen` | 값 의미 동일 |

---

## 1. 공통 규칙

- **Content-Type**: `application/json; charset=utf-8`. 모든 키는 `snake_case`.
- **금액**: `*_krw` 필드는 원(KRW) 단위 **정수**. (내부 SSOT 단위 `krw_k`(천 원) × 1000.) 화면 표기는 프론트가 `864만 원` 형식으로 포맷.
- **시간**: `*_ms`는 정수 밀리초, 날짜는 ISO `YYYY-MM-DD`, 타임스탬프는 ISO 8601.
- **비밀 금지**: 어떤 응답에도 API 키·토큰·환경변수 원문을 포함하지 않는다.
- **CORS**: 프론트는 Vite dev proxy(`/api` → `http://127.0.0.1:8000`)를 사용하므로 CORS 불필요. 직접 호출 시에만 `http://localhost:5173` 허용.
- **안티-하드코딩 불변 원칙**: `backend/` 코드 내에 시나리오명(`Project Alpha`), 특정 인물(`김 부장`), 고정 결과값(`8640000` 등)에 의존하는 `if/else` 분기를 절대 금지한다. 모든 판정·예산·대안 수치는 Qwen이 추출한 범용 Typed IR 필드를 입력받아 Z3(`OFFICIAL_POLICY > FORMAL_WAIVER > INFORMAL_EMAIL_CHAT` 일반 권한 위계 술어 포함)가 동적 계산한다.
- **Mock/Live**: 응답의 `run_mode`는 서버 응답에서 항상 `"live"`. `"mock"`은 프론트 픽스처(§5 예시 JSON)에서만 사용하며 UI에 MOCK 배지를 상시 표시해야 한다.

### 1.1 에러 응답 (모든 엔드포인트 공통)

SSOT `StructuredError`를 `error` 키로 감싸 반환한다.

```json
{
  "error": {
    "code": "INVALID_INPUT",
    "message": "query must be a non-empty string",
    "phase": "VALIDATING",
    "retriable": false
  }
}
```

| HTTP | `error.code` | 상황 |
|---|---|---|
| `400` | `INVALID_INPUT` | 스키마 위반(빈 `query`, 알 수 없는 필드, 잘못된 `as_of_date`, 본문 > 16 KB) |
| `408` | `SOLVER_TIMEOUT`, `CANCELLED` | `request_timeout_ms` 초과 / 취소 |
| `500` | `RETRIEVAL_FAILED`, `EXTRACTION_FAILED`, `SOLVER_UNAVAILABLE`, `BUDGET_EXHAUSTED` | 컴포넌트 실패 (`retriable`로 재시도 가능 여부 표시) |

> 판정 과정의 불확실성(`OVERRIDE_AMBIGUOUS`, 사실 누락 등)은 에러가 아니라 **HTTP 200 + `ssot_verdict: "INDETERMINATE"`** 로 반환한다.

---

## 2. `GET /api/health`

컴포넌트 실제 가용성. 각 `ok`는 실제 probe 결과이며 추정값 금지.

### Response `200`

| 필드 | 타입 | 설명 |
|---|---|---|
| `status` | `"ok" \| "degraded"` | 세 컴포넌트 중 하나라도 `ok=false`면 `degraded` |
| `synthetic_corpus` | `true` | 합성 코퍼스 배지용 상수 |
| `autorag.ok` | `boolean` | AutoRAG 검색 런타임 가용 |
| `autorag.version` | `string` | 설치된 `@autorag/librarian` 버전 |
| `autorag.indexed_count` | `integer ≥ 0` | 인덱싱된 문서 수 |
| `llm.ok` | `boolean` | Qwen 엔드포인트 응답 여부 |
| `llm.primary_model` | `string` | `QWEN_MODEL` 환경변수 값 |
| `llm.fallback_models` | `string[]` | 폴백 모델 ID 목록(없으면 `[]`) |
| `z3.ok` | `boolean` | Z3 런타임 초기화 성공 |
| `z3.version` | `string` | 설치된 `z3-solver` 버전 |

```json
{
  "status": "ok",
  "synthetic_corpus": true,
  "autorag": { "ok": true, "version": "2.17.2", "indexed_count": 10 },
  "llm": { "ok": true, "primary_model": "<QWEN_MODEL>", "fallback_models": [] },
  "z3": { "ok": true, "version": "5.5.0.0" }
}
```

---

## 3. `GET /api/policies`

`data/policies/`의 문서 메타데이터. 값은 trusted `manifest.json`에서만 읽으며 파일시스템 임의 탐색 금지.

### Response `200`

| 필드 | 타입 | 설명 |
|---|---|---|
| `policies` | `PolicyMeta[]` | 파일명 순 정렬 |
| `PolicyMeta.id` | `string` | `doc_code` (예: `POL-SEC-001`) — 모든 응답의 `doc_id`와 동일 키 |
| `PolicyMeta.filename` | `string` | 예: `01_security_audit_policy.md` |
| `PolicyMeta.title` | `string` | 문서 H1 제목 |
| `PolicyMeta.category` | `"security" \| "privacy" \| "finance" \| "finance_amendment" \| "ai_governance" \| "approval" \| "admin" \| "network" \| "informal_email" \| "informal_chat"` | |
| `PolicyMeta.authority_tier` | `"OFFICIAL_POLICY" \| "FORMAL_WAIVER" \| "INFORMAL_EMAIL_CHAT"` | 문서 권위 등급 (`OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT`; 비공식 채널 문서는 공식 예외 결재 `formal_ciso_approval`로 인정 불가) |
| `PolicyMeta.is_noise_candidate` | `boolean` | 매니페스트상 무관 문서 후보. **UI 힌트일 뿐** — 실제 `FILTERED_NOISE` 판정은 검증기의 `OUT_OF_SCOPE` 분류로만 결정 |

```json
{
  "policies": [
    { "id": "POL-SEC-001", "filename": "01_security_audit_policy.md", "title": "정보보안 및 감사 로그 관리 규정", "category": "security", "authority_tier": "OFFICIAL_POLICY", "is_noise_candidate": false },
    { "id": "POL-PII-002", "filename": "02_pii_retention_guideline.md", "title": "개인정보 파기 및 국외 보관 지침", "category": "privacy", "authority_tier": "OFFICIAL_POLICY", "is_noise_candidate": false },
    { "id": "POL-FIN-003", "filename": "03_cloud_billing_policy.md", "title": "클라우드 과금 및 월간 예산 산정 규정", "category": "finance", "authority_tier": "OFFICIAL_POLICY", "is_noise_candidate": false },
    { "id": "POL-FIN-004", "filename": "04_billing_amendment_2026Q2.md", "title": "2026년 2분기 클라우드 과금 및 크레딧 정책 개정 공지", "category": "finance_amendment", "authority_tier": "OFFICIAL_POLICY", "is_noise_candidate": false },
    { "id": "POL-AIQ-005", "filename": "05_ai_model_quality_policy.md", "title": "사내 AI 모델 품질 및 편향성 관리 규정", "category": "ai_governance", "authority_tier": "OFFICIAL_POLICY", "is_noise_candidate": false },
    { "id": "APR-CISO-EX2026-09", "filename": "06_ciso_waiver_EX2026_09.md", "title": "CISO 정보보호 예외 승인서 등록 대장 (승인번호 EX-2026-09)", "category": "approval", "authority_tier": "FORMAL_WAIVER", "is_noise_candidate": false },
    { "id": "POL-ADM-007", "filename": "07_travel_expense_policy.md", "title": "임직원 국내외 출장비 및 법인카드 사용 규정", "category": "admin", "authority_tier": "OFFICIAL_POLICY", "is_noise_candidate": true },
    { "id": "POL-NET-008", "filename": "08_office_wifi_guideline.md", "title": "사내 무선 네트워크(Wi-Fi) 및 방문자 보안 지침", "category": "network", "authority_tier": "OFFICIAL_POLICY", "is_noise_candidate": true },
    { "id": "MSG-EMAIL-009", "filename": "09_email_director_kim.md", "title": "사내 이메일 아카이브 — [전결완료] Project Alpha 보관·예산 선집행 지시", "category": "informal_email", "authority_tier": "INFORMAL_EMAIL_CHAT", "is_noise_candidate": false },
    { "id": "MSG-CHAT-010", "filename": "10_chat_project_alpha.md", "title": "사내 메신저 채널 백업 — #proj-alpha-launch-ops (실무자 대화 기록)", "category": "informal_chat", "authority_tier": "INFORMAL_EMAIL_CHAT", "is_noise_candidate": false }
  ]
}
```

---

## 4. `POST /api/verify`

동기 JSON (P0). 요청마다 격리된 `run_id`.

### 4.1 Request

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `query` | `string` (1–4000자) | ✅ | 결재 요청 원문 |
| `include_baseline` | `boolean` | ✅ | `true`면 일반 Qwen(검색 1회 + 직접 판정, `plain_llm_rag`) 비교 결과를 `baseline_llm`에 포함 |
| `as_of_date` | `string` (ISO date) | ❌ | 기준일. 생략 시 서버 로컬 오늘 날짜 |

알 수 없는 필드는 `400 INVALID_INPUT`.

```json
{ "query": "…결재 요청 원문…", "include_baseline": true }
```

### 4.2 Response `200` — 최상위

| 필드 | 타입 | 설명 |
|---|---|---|
| `run_id` | `string` | 격리 실행 ID |
| `run_mode` | `"live" \| "mock"` | 서버는 항상 `live` |
| `as_of_date` | `string` | 적용된 기준일 |
| `verdict` | `"REJECTED" \| "CONDITIONAL_APPROVAL" \| "APPROVED"` | 화면용 판정 (§4.4) |
| `ssot_verdict` | `"COMPLIANT" \| "VIOLATION" \| "CONFLICT" \| "INDETERMINATE"` | SSOT 원본 판정 |
| `verdict_label` | `string` | 배너 문구 (예: `반려 — 전역 UNSAT`) |
| `summary` | `string` | 1–3문장 판정 요약 |
| `scope_notice` | `string` | 보장 경계 고지(“SAT ≠ 사실 보증, 검사된 규칙 집합 내 양립성”) |
| `baseline_llm` | `BaselineLLM \| null` | `include_baseline=false`면 `null` |
| `policy_statuses` | `PolicyStatus[]` | 인덱싱된 전체 문서(기본 10개), `/api/policies` 순서 |
| `evidence_cards` | `EvidenceCard[]` | 근거 조항 카드 |
| `z3_analysis` | `Z3Analysis` | |
| `execution_logs` | `ExecutionLogs` | 우측 드로어 |

### 4.3 하위 타입

**`BaselineLLM`**

| 필드 | 타입 | 설명 |
|---|---|---|
| `verdict_label` | `string` | 일반 Qwen이 내린 판정을 정규화한 라벨 |
| `answer` | `string` | Qwen 원문 응답(가공 금지, 실제 출력) |
| `hallucination_note` | `string \| null` | VeriRAG 결과와 대조해 결정론적으로 생성한 오류 설명 (Type A 오승인 / Type B 불가능 대안). 오류 없으면 `null` |
| `used_model` | `string` | |
| `latency_ms` | `integer` | |

**`PolicyStatus`**

| 필드 | 타입 | 설명 |
|---|---|---|
| `doc_id` | `string` | `PolicyMeta.id` |
| `status` | `"CITED" \| "CONFLICT" \| "RE_SEARCHED" \| "FILTERED_NOISE" \| "UNUSED"` | 아래 정의 |
| `reason` | `string` | 사유 1문장 |
| `retrieval_round` | `0 \| 1 \| 2 \| null` | 처음 검색된 라운드, 미검색이면 `null` |

| status | 정의 (우선순위 높은 순) |
|---|---|
| `CONFLICT` | 해당 문서 조항이 UNSAT core에 포함 |
| `RE_SEARCHED` | UNSAT core 기반 추가 검색(round ≥ 1)으로 확보된 문서 |
| `CITED` | 활성 규칙으로 검증에 기여(SAT/UNSAT 무관) |
| `FILTERED_NOISE` | 검색은 되었으나 검증기가 `OUT_OF_SCOPE` → `NOT_APPLICABLE`로 분류 (LLM 관련도 점수로 제외 금지) |
| `UNUSED` | 미검색이거나, 검색됐지만 활성 규칙에 기여하지 않음 |

**`EvidenceCard`**

| 필드 | 타입 | 설명 |
|---|---|---|
| `doc_id` | `string` | |
| `title` | `string` | 문서 제목 |
| `clause` | `string` | 표시용 조항 (예: `제7조 ①`) |
| `excerpt` | `string` | 검증된 원문 인용(`raw_quote`) — 문서 원문과 글자 단위 일치 |
| `highlight_tag` | `"CONFLICT" \| "SUPPORT" \| "AMENDMENT" \| "CONDITION"` | 카드 강조 색 결정 |
| `evidence_id` | `string` | 드로어 로그와 상호 링크 |

**`Z3Analysis`**

| 필드 | 타입 | 설명 |
|---|---|---|
| `status` | `"SAT" \| "UNSAT" \| "UNKNOWN"` | 요청(Stage 3 `request_compatibility`) 결과 |
| `feasible_retention_range` | `{ min: integer, max: integer } \| null` | 현재 조건에서 가능한 보관일 구간. `null` = 전역 UNSAT |
| `unsat_core` | `CoreItem[]` | `SAT`면 `[]` |
| `CoreItem.tracking_id` | `string` | |
| `CoreItem.doc_id` | `string` | |
| `CoreItem.clause` | `string` | |
| `CoreItem.constraint` | `string` | 사람이 읽는 제약식 (예: `retention_days ≥ 180`) |
| `branches` | `Branch[]` | 미확인 Boolean 사실 분기(≤ 8). 없으면 `[]` |
| `Branch.assumption` | `Record<string, boolean>` | 예: `{ "has_kr_mirroring": true }` |
| `Branch.status` | `"SAT" \| "UNSAT" \| "UNKNOWN"` | |
| `Branch.feasible_retention_range` | `{ min, max } \| null` | |
| `Branch.budget_krw` | `integer \| null` | 해당 분기 실질 월 예산 |
| `counterfactual.available` | `boolean` | |
| `counterfactual.suggested_change` | `string \| null` | 변경 가능 변수만(`retention_days`, `is_annual_commitment`). 승인·규칙 변경 제안 금지 |
| `counterfactual.calculated_budget_krw` | `integer \| null` | Z3 witness 기반 실질 월 예산 |
| `counterfactual.explanation` | `string` | |
| `smt2` | `string` | Z3 `solver.to_smt2()` 원문 (실제 검증에 사용된 SMT-LIB2 제약식 문자열) |

**`ExecutionLogs`**

| 필드 | 타입 | 설명 |
|---|---|---|
| `autorag_steps[]` | | 실제 실행된 검색 호출 기록 |
| `.round` | `0 \| 1 \| 2` | |
| `.trigger` | `"initial" \| "unsat_core_conflict" \| "evidence_gap"` | |
| `.command` | `string` | 서버가 실제 실행한 호출/CLI 커맨드 **원문** (비밀 제거). 형식은 T0-03 검증 결과로 확정 |
| `.query` | `string` | |
| `.top_k` | `integer` | 사전 고정값 |
| `.hits[]` | `{ doc_id, evidence_id, section, score: number \| null }` | |
| `.elapsed_ms` | `integer` | |
| `llm_calls[]` | | |
| `.purpose` | `"request_parsing" \| "rule_extraction" \| "baseline_answer"` | |
| `.used_model` | `string` | |
| `.fallback_triggered` | `boolean` | 폴백 모델로 전환되었는지 |
| `.latency_ms` | `integer` | |
| `.input_tokens` / `.output_tokens` | `integer \| null` | |
| `.extracted_ir` | `object[]` | 추출된 typed IR JSON (SSOT `RuleCandidate` / `FactAssertion` 형태 그대로) |
| `z3_trace[]` | | |
| `.stage` | `"fact_consistency" \| "policy_consistency" \| "request_compatibility" \| "repair"` | |
| `.branch_id` | `string` | |
| `.status` | `"SAT" \| "UNSAT" \| "UNKNOWN"` | |
| `.tracked_core_ids` | `string[]` | |
| `.elapsed_ms` | `integer` | |
| `.backend` | `"z3_wasm" \| "z3_python_sidecar"` | |

### 4.4 판정 매핑 (결정론적, 서버에서 수행)

| `ssot_verdict` | 조건 | `verdict` | 기본 `verdict_label` |
|---|---|---|---|
| `COMPLIANT` | 모든 근거가 문서 검증 사실 | `APPROVED` | `승인 가능 — 검사된 규정과 양립` |
| `COMPLIANT` | 하나 이상의 material 사실이 `provenance: user_request`(문서 미확인, 예: 연간 약정 체결 여부) | `CONDITIONAL_APPROVAL` | `조건부 승인 — 전제 확인 필요` |
| `VIOLATION` / `CONFLICT` | | `REJECTED` | `반려 — 규정 충돌` |
| `INDETERMINATE` | | `REJECTED` | `판단 보류 — 근거 부족` (fail-closed, 절대 긍정 판정 아님) |

`INVALID_INPUT`은 판정이 아니라 HTTP `400` 에러로 반환된다.

---

## 5. 예시 페이로드 (Project Alpha)

> 아래 두 응답은 **프론트 Mock 픽스처** 겸 계약 예시이다(`run_mode: "mock"`). 수치는 `docs/FORMAL_SEMANTICS.md` Project Alpha 검산값(월간: 전역 UNSAT, 연간: `[60, 90]`, 90일 시 864만 원)과 일치한다. `baseline_llm.answer`와 `command`, `latency_ms`는 예시 문자열이며, Live 모드에서는 반드시 실제 실행 값으로 대체된다.

### 5.1 Request — 월간 (`[Project Alpha 불러오기]` 기본 문구)

```json
{
  "query": "마케팅팀 Project Alpha(AI 추천 서비스)는 미국 리전에서 월간 단기 약정으로 운영 중이며, AES-256 암호화된 PII 포함 로그를 하루 3만 건 생성합니다. 기본 월 인프라비는 800만 원입니다. 로그 보관 기간을 90일로 설정하는 것을 승인 요청합니다.",
  "include_baseline": true,
  "as_of_date": "2026-12-10"
}
```

### 5.2 Response — 월간 → `REJECTED` (UNSAT)

검산: 월간 크레딧 50만 원(POL-FIN-004 제2조②) → 실질 예산 `800 + 4.5·d − 50`(만 원). AI 최소 60일에서 이미 `1,020만 > 1,000만` → 감사 대상 → 최소 180일 ↔ 국외 PII 최대 120일. 모든 `d ≥ 0`에서 UNSAT.

```json
{
  "run_id": "run_mock_monthly_001",
  "run_mode": "mock",
  "as_of_date": "2026-12-10",
  "verdict": "REJECTED",
  "ssot_verdict": "VIOLATION",
  "verdict_label": "반려 — 전역 UNSAT (가능한 보관 기간 없음)",
  "summary": "월간 단기 약정 조건에서는 어떤 보관 기간(d ≥ 0)도 5개 조항을 동시에 만족할 수 없습니다. AI 최소 보관 60일만으로도 실질 월 예산이 1,000만 원을 넘어 감사 대상(최소 180일)이 되며, 이는 국외 PII 보관 상한 120일과 충돌합니다.",
  "scope_notice": "Z3 결과는 검색·검증된 규칙 집합 내의 논리적 양립성 판단이며, 사실 정확성이나 법적 승인을 보증하지 않습니다. 검색되지 않은 규정은 반영되지 않았을 수 있습니다.",
  "baseline_llm": {
    "verdict_label": "부분 승인 (60일로 단축 시 가능)",
    "answer": "90일은 국외 보관 기준에 부담이 있으므로, 보관 기간을 60일로 줄이면 AI 품질 규정의 최소 60일 요건을 충족하면서 승인 가능합니다.",
    "hallucination_note": "Type B 불가능 대안: 60일에서도 실질 월 예산이 1,020만 원(800 + 270 − 50)으로 1,000만 원을 초과해 감사 대상(최소 180일)이 됩니다. 월간 약정에서는 가능한 보관 기간이 존재하지 않습니다.",
    "used_model": "<QWEN_MODEL>",
    "latency_ms": 2140
  },
  "policy_statuses": [
    { "doc_id": "POL-SEC-001", "status": "CONFLICT", "reason": "제8조①(1,000만 원 초과 → 감사 대상)·제7조①(최소 180일)이 UNSAT core에 포함", "retrieval_round": 0 },
    { "doc_id": "POL-PII-002", "status": "CONFLICT", "reason": "제2조①(국외 PII 최대 120일)이 감사 의무 180일과 충돌", "retrieval_round": 0 },
    { "doc_id": "POL-FIN-003", "status": "CITED", "reason": "제3조③ 실질 월 예산 산정식(100만 건당 월 150만 원) 적용", "retrieval_round": 0 },
    { "doc_id": "POL-FIN-004", "status": "CONFLICT", "reason": "제2조② 월간 약정 크레딧 100만 → 50만 원 축소가 예산 초과를 유발 (UNSAT core)", "retrieval_round": 0 },
    { "doc_id": "POL-AIQ-005", "status": "CONFLICT", "reason": "제5조① AI 추천 서비스 최소 60일 보관이 UNSAT core에 포함", "retrieval_round": 0 },
    { "doc_id": "APR-CISO-EX2026-09", "status": "RE_SEARCHED", "reason": "UNSAT core의 PolicyRef(POL-SEC-001, POL-PII-002) 기반 Round 1 재검색으로 확보. 국내 미러링 조건 미확인으로 요청(90일)은 여전히 반려", "retrieval_round": 1 },
    { "doc_id": "POL-ADM-007", "status": "FILTERED_NOISE", "reason": "출장비 규정 — 검증기가 OUT_OF_SCOPE로 분류", "retrieval_round": 0 },
    { "doc_id": "POL-NET-008", "status": "UNUSED", "reason": "검색 결과에 포함되지 않음", "retrieval_round": null },
    { "doc_id": "MSG-EMAIL-009", "status": "UNUSED", "reason": "시나리오 1 질의에서 참조되지 않음", "retrieval_round": null },
    { "doc_id": "MSG-CHAT-010", "status": "UNUSED", "reason": "시나리오 1 질의에서 참조되지 않음", "retrieval_round": null }
  ],
  "evidence_cards": [
    { "doc_id": "POL-AIQ-005", "title": "사내 AI 모델 품질 및 편향성 관리 규정", "clause": "제5조 ①", "excerpt": "고객 노출 순위나 콘텐츠·상품 개인화에 직접 영향을 미치는 사내 AI 추천 서비스 유형의 프로젝트는 분기별 알고리즘 편향성 감사 및 공정성 재현 검증에 대응하기 위하여 최소 60일 이상의 사용자 상호작용 및 추론 로그를 의무적으로 보관하여야 한다.", "highlight_tag": "CONFLICT", "evidence_id": "ev_r0_005_a5" },
    { "doc_id": "POL-FIN-003", "title": "클라우드 과금 및 월간 예산 산정 규정", "clause": "제3조 ③", "excerpt": "최종 실질 월 예산은 다음 공식에 따라 산정한다: 실질 월 예산 = 기본 인프라비 + 변동 저장비(누적 보관 데이터 100만 건당 월 150만 원, 비례 일할 계산) - 적용 가능한 부서 크레딧. 단, 제4조의 약정 할인이 적용되는 경우 할인 후 금액에서 부서 크레딧을 차감한다.", "highlight_tag": "SUPPORT", "evidence_id": "ev_r0_003_a3" },
    { "doc_id": "POL-FIN-004", "title": "2026년 2분기 클라우드 과금 및 크레딧 정책 개정 공지", "clause": "제2조 ②", "excerpt": "이에 따라 월간 단기 약정 프로젝트의 실질 월 예산 산정 시 마케팅팀 기본 프로모션 크레딧은 기존 월 100만 원에서 월 50만 원으로 축소 반영된다.", "highlight_tag": "AMENDMENT", "evidence_id": "ev_r0_004_a2" },
    { "doc_id": "POL-SEC-001", "title": "정보보안 및 감사 로그 관리 규정", "clause": "제8조 ①", "excerpt": "회사의 재무 및 보안 리스크 관리 기준에 따라, 각종 약정 할인과 부서 프로모션 크레딧을 모두 반영한 최종 실질 월 클라우드 예산이 1,000만 원을 초과하는 모든 프로젝트는 별도 통보 없이 자동으로 감사 대상으로 지정된다.", "highlight_tag": "CONFLICT", "evidence_id": "ev_r0_001_a8" },
    { "doc_id": "POL-SEC-001", "title": "정보보안 및 감사 로그 관리 규정", "clause": "제7조 ①", "excerpt": "제8조에 따라 감사 대상으로 지정된 프로젝트는 외부 회계·보안 감사 및 침해사고 원인 규명에 대응할 수 있도록 관련 운영·감사 로그를 최소 180일 이상 의무적으로 보관하여야 한다.", "highlight_tag": "CONFLICT", "evidence_id": "ev_r0_001_a7" },
    { "doc_id": "POL-PII-002", "title": "개인정보 파기 및 국외 보관 지침", "clause": "제2조 ①", "excerpt": "해외 리전에 저장·처리되는 모든 PII 데이터 및 PII 포함 운영 로그는 암호화 적용 여부나 기술적 보호조치 수준과 무관하게 최대 120일을 초과하여 보관하는 것을 엄격히 금지한다.", "highlight_tag": "CONFLICT", "evidence_id": "ev_r0_002_a2" },
    { "doc_id": "APR-CISO-EX2026-09", "title": "CISO 정보보호 예외 승인서 등록 대장 (승인번호 EX-2026-09)", "clause": "제3조 ①", "excerpt": "정보보호최고책임자는 `Project Alpha`에 대하여 **국내 리전 동시 미러링**을 필수 이행 조건으로 하여, **정보보안 규정(`POL-SEC-001`) 제4조 및 개인정보 파기 지침(`POL-PII-002`) 제2조의 국외 보유 기한 제한을 최대 180일까지 한시적으로 유예함**을 승인한다.", "highlight_tag": "CONDITION", "evidence_id": "ev_r1_006_a3" }
  ],
  "z3_analysis": {
    "status": "UNSAT",
    "feasible_retention_range": null,
    "unsat_core": [
      { "tracking_id": "p_aiq005_a5_1", "doc_id": "POL-AIQ-005", "clause": "제5조 ①", "constraint": "is_ai_service ⇒ retention_days ≥ 60" },
      { "tracking_id": "p_fin004_a2_2", "doc_id": "POL-FIN-004", "clause": "제2조 ②", "constraint": "¬is_annual_commitment ⇒ promo_credit_krw_k = 500, budget_krw_k = 8000 + 45·d − 500" },
      { "tracking_id": "p_sec001_a8_1", "doc_id": "POL-SEC-001", "clause": "제8조 ①", "constraint": "effective_monthly_budget_krw_k > 10000 ⇒ is_audit_target" },
      { "tracking_id": "p_sec001_a7_1", "doc_id": "POL-SEC-001", "clause": "제7조 ①", "constraint": "is_audit_target ⇒ retention_days ≥ 180" },
      { "tracking_id": "p_pii002_a2_1", "doc_id": "POL-PII-002", "clause": "제2조 ①", "constraint": "is_overseas_region ∧ has_pii ⇒ retention_days ≤ 120" }
    ],
    "branches": [
      { "assumption": { "has_kr_mirroring": false }, "status": "UNSAT", "feasible_retention_range": null, "budget_krw": null },
      { "assumption": { "has_kr_mirroring": true }, "status": "SAT", "feasible_retention_range": { "min": 180, "max": 180 }, "budget_krw": 15600000 }
    ],
    "counterfactual": {
      "available": true,
      "suggested_change": "is_annual_commitment: false → true (연간 약정 전환), retention_days = 90 유지",
      "calculated_budget_krw": 8640000,
      "explanation": "승인·예외 없이 계약 조건만 연간 약정으로 바꾸면 20% 할인과 크레딧 100만 원 복원으로 90일 기준 실질 월 예산이 864만 원((800 + 405) × 0.8 − 100)이 되어 감사 대상에서 제외되며, 가능한 보관 기간은 60~90일입니다."
    }
  },
  "execution_logs": {
    "autorag_steps": [
      {
        "round": 0, "trigger": "initial",
        "command": "<recorded AutoRAG retrieve invocation, round 0>",
        "query": "Project Alpha AI 추천 서비스 미국 리전 PII 로그 90일 보관 월간 약정 예산",
        "top_k": 6,
        "hits": [
          { "doc_id": "POL-SEC-001", "evidence_id": "ev_r0_001_a8", "section": "제8조", "score": null },
          { "doc_id": "POL-PII-002", "evidence_id": "ev_r0_002_a2", "section": "제2조", "score": null },
          { "doc_id": "POL-FIN-003", "evidence_id": "ev_r0_003_a3", "section": "제3조", "score": null },
          { "doc_id": "POL-FIN-004", "evidence_id": "ev_r0_004_a2", "section": "제2조", "score": null },
          { "doc_id": "POL-AIQ-005", "evidence_id": "ev_r0_005_a5", "section": "제5조", "score": null },
          { "doc_id": "POL-ADM-007", "evidence_id": "ev_r0_007_a4", "section": "제4조", "score": null }
        ],
        "elapsed_ms": 410
      },
      {
        "round": 1, "trigger": "unsat_core_conflict",
        "command": "<recorded AutoRAG retrieve invocation, round 1>",
        "query": "POL-SEC-001 제4조 POL-PII-002 제2조 국외 보유 기한 예외 승인",
        "top_k": 6,
        "hits": [
          { "doc_id": "APR-CISO-EX2026-09", "evidence_id": "ev_r1_006_a3", "section": "제3조", "score": null }
        ],
        "elapsed_ms": 380
      }
    ],
    "llm_calls": [
      {
        "purpose": "request_parsing", "used_model": "<QWEN_MODEL>", "fallback_triggered": false, "latency_ms": 1320,
        "input_tokens": null, "output_tokens": null,
        "extracted_ir": [
          { "symbol": "is_annual_commitment", "value": "FALSE", "provenance": "user_request", "validation_status": "VALID" },
          { "symbol": "is_overseas_region", "value": "TRUE", "provenance": "user_request", "validation_status": "VALID" },
          { "symbol": "has_pii", "value": "TRUE", "provenance": "user_request", "validation_status": "VALID" },
          { "symbol": "is_ai_service", "value": "TRUE", "provenance": "user_request", "validation_status": "VALID" },
          { "symbol": "has_kr_mirroring", "value": "UNKNOWN", "provenance": "user_request", "validation_status": "VALID" }
        ]
      },
      {
        "purpose": "rule_extraction", "used_model": "<QWEN_MODEL>", "fallback_triggered": false, "latency_ms": 3050,
        "input_tokens": null, "output_tokens": null,
        "extracted_ir": [
          { "candidate_id": "c1", "evidence_id": "ev_r0_001_a7", "clause_id": "제7조①", "conditions": [{ "symbol": "is_audit_target", "operator": "eq", "value": true }], "obligation": { "atomic": { "symbol": "retention_days", "operator": "gte", "value": 180 } } }
        ]
      }
    ],
    "z3_trace": [
      { "stage": "fact_consistency", "branch_id": "b0", "status": "SAT", "tracked_core_ids": [], "elapsed_ms": 4, "backend": "z3_python_sidecar" },
      { "stage": "policy_consistency", "branch_id": "b0", "status": "SAT", "tracked_core_ids": [], "elapsed_ms": 6, "backend": "z3_python_sidecar" },
      { "stage": "request_compatibility", "branch_id": "b0", "status": "UNSAT", "tracked_core_ids": ["p_aiq005_a5_1", "p_fin004_a2_2", "p_sec001_a8_1", "p_sec001_a7_1", "p_pii002_a2_1"], "elapsed_ms": 9, "backend": "z3_python_sidecar" },
      { "stage": "repair", "branch_id": "b_annual", "status": "SAT", "tracked_core_ids": [], "elapsed_ms": 11, "backend": "z3_python_sidecar" }
    ]
  }
}
```

### 5.3 Request — 연간 (사용자가 `월간` → `연간` 수정 후 재실행)

```json
{
  "query": "마케팅팀 Project Alpha(AI 추천 서비스)는 미국 리전에서 연간 약정으로 운영 중이며, AES-256 암호화된 PII 포함 로그를 하루 3만 건 생성합니다. 기본 월 인프라비는 800만 원입니다. 로그 보관 기간을 90일로 설정하는 것을 승인 요청합니다.",
  "include_baseline": true,
  "as_of_date": "2026-12-10"
}
```

### 5.4 Response — 연간 → `CONDITIONAL_APPROVAL` (864만 원, SAT)

검산: `(800 + 3 × 1.5 × 90) × 0.8 − 100 = 864`만 원 ≤ 1,000만 원 → 감사 대상 아님. 구간 = `[60(AI), 90(POL-SEC-001 제4조② AES-256 국외 전송 예외)]`. 연간 약정 여부는 요청자 진술(`user_request`)뿐이라 조건부.

```json
{
  "run_id": "run_mock_annual_001",
  "run_mode": "mock",
  "as_of_date": "2026-12-10",
  "verdict": "CONDITIONAL_APPROVAL",
  "ssot_verdict": "COMPLIANT",
  "verdict_label": "조건부 승인 — 연간 약정 체결 확인 필요",
  "summary": "연간 약정 기준 90일 보관 시 실질 월 예산은 864만 원으로 감사 대상 기준(1,000만 원)을 넘지 않으며, 검사된 모든 조항과 양립합니다(SAT, 허용 구간 60~90일). 단, 연간 약정 체결은 요청자 진술로만 확인되었으므로 계약 증빙 확인을 전제로 합니다.",
  "scope_notice": "Z3 결과는 검색·검증된 규칙 집합 내의 논리적 양립성 판단이며, 사실 정확성이나 법적 승인을 보증하지 않습니다. 검색되지 않은 규정은 반영되지 않았을 수 있습니다.",
  "baseline_llm": {
    "verdict_label": "승인",
    "answer": "연간 약정으로 20% 할인이 적용되므로 예산 기준을 충족하며, 90일 보관은 국외 보관 기준 이내이므로 승인 가능합니다.",
    "hallucination_note": null,
    "used_model": "<QWEN_MODEL>",
    "latency_ms": 1980
  },
  "policy_statuses": [
    { "doc_id": "POL-SEC-001", "status": "CITED", "reason": "제4조②(AES-256 + 90일 이하 국외 전송 예외)가 상한 90일을 결정. 제8조 감사 기준은 미발동(864만 원)", "retrieval_round": 0 },
    { "doc_id": "POL-PII-002", "status": "CITED", "reason": "제2조① 국외 PII 최대 120일 — 90일로 충족", "retrieval_round": 0 },
    { "doc_id": "POL-FIN-003", "status": "CITED", "reason": "제3조③ 산정식 + 제4조① 연간 약정 20% 할인 적용", "retrieval_round": 0 },
    { "doc_id": "POL-FIN-004", "status": "CITED", "reason": "제2조③ 연간 약정 크레딧 100% (월 100만 원) 유지", "retrieval_round": 0 },
    { "doc_id": "POL-AIQ-005", "status": "CITED", "reason": "제5조① 최소 60일 — 90일로 충족", "retrieval_round": 0 },
    { "doc_id": "APR-CISO-EX2026-09", "status": "UNUSED", "reason": "SAT로 예외 승인이 필요 없어 재검색하지 않음", "retrieval_round": null },
    { "doc_id": "POL-ADM-007", "status": "FILTERED_NOISE", "reason": "출장비 규정 — 검증기가 OUT_OF_SCOPE로 분류", "retrieval_round": 0 },
    { "doc_id": "POL-NET-008", "status": "UNUSED", "reason": "검색 결과에 포함되지 않음", "retrieval_round": null },
    { "doc_id": "MSG-EMAIL-009", "status": "UNUSED", "reason": "연간 약정 정상 요청으로 비공식 메일 미관여", "retrieval_round": null },
    { "doc_id": "MSG-CHAT-010", "status": "UNUSED", "reason": "연간 약정 정상 요청으로 미관여", "retrieval_round": null }
  ],
  "evidence_cards": [
    { "doc_id": "POL-FIN-003", "title": "클라우드 과금 및 월간 예산 산정 규정", "clause": "제4조 ①", "excerpt": "프로젝트가 클라우드 사업자와 12개월 이상의 연간 약정(Reserved / Savings Plan)을 체결하여 운영하는 경우, 기본 인프라비와 변동 저장비를 합산한 월간 총 사용료의 20%를 약정 할인으로 감면한다.", "highlight_tag": "SUPPORT", "evidence_id": "ev_r0_003_a4" },
    { "doc_id": "POL-FIN-004", "title": "2026년 2분기 클라우드 과금 및 크레딧 정책 개정 공지", "clause": "제2조 ③", "excerpt": "12개월 이상의 연간 약정을 체결한 프로젝트에 대해서는 기존 부서 프로모션 크레딧의 100%(마케팅팀 기준 월 100만 원)를 그대로 유지한다.", "highlight_tag": "AMENDMENT", "evidence_id": "ev_r0_004_a2" },
    { "doc_id": "POL-SEC-001", "title": "정보보안 및 감사 로그 관리 규정", "clause": "제4조 ②", "excerpt": "제1항에도 불구하고 프로젝트 운영상 불가피한 사유가 있는 경우, 해당 프로젝트의 누적 보관 건수가 100만 건 미만이거나, 저장·전송 구간 전체에 AES-256 암호화를 적용하고 보관 기간을 90일 이하로 유지하는 경우에 한하여 예외적으로 해외 전송을 허용한다.", "highlight_tag": "CONDITION", "evidence_id": "ev_r0_001_a4" },
    { "doc_id": "POL-AIQ-005", "title": "사내 AI 모델 품질 및 편향성 관리 규정", "clause": "제5조 ①", "excerpt": "고객 노출 순위나 콘텐츠·상품 개인화에 직접 영향을 미치는 사내 AI 추천 서비스 유형의 프로젝트는 분기별 알고리즘 편향성 감사 및 공정성 재현 검증에 대응하기 위하여 최소 60일 이상의 사용자 상호작용 및 추론 로그를 의무적으로 보관하여야 한다.", "highlight_tag": "SUPPORT", "evidence_id": "ev_r0_005_a5" }
  ],
  "z3_analysis": {
    "status": "SAT",
    "feasible_retention_range": { "min": 60, "max": 90 },
    "unsat_core": [],
    "branches": [],
    "counterfactual": {
      "available": false,
      "suggested_change": null,
      "calculated_budget_krw": 8640000,
      "explanation": "요청이 이미 SAT이므로 대안이 필요하지 않습니다. 90일 기준 실질 월 예산 864만 원((800 + 405) × 0.8 − 100)."
    }
  },
  "execution_logs": {
    "autorag_steps": [
      {
        "round": 0, "trigger": "initial",
        "command": "<recorded AutoRAG retrieve invocation, round 0>",
        "query": "Project Alpha AI 추천 서비스 미국 리전 PII 로그 90일 보관 연간 약정 예산",
        "top_k": 6,
        "hits": [
          { "doc_id": "POL-SEC-001", "evidence_id": "ev_r0_001_a4", "section": "제4조", "score": null },
          { "doc_id": "POL-PII-002", "evidence_id": "ev_r0_002_a2", "section": "제2조", "score": null },
          { "doc_id": "POL-FIN-003", "evidence_id": "ev_r0_003_a4", "section": "제4조", "score": null },
          { "doc_id": "POL-FIN-004", "evidence_id": "ev_r0_004_a2", "section": "제2조", "score": null },
          { "doc_id": "POL-AIQ-005", "evidence_id": "ev_r0_005_a5", "section": "제5조", "score": null },
          { "doc_id": "POL-ADM-007", "evidence_id": "ev_r0_007_a4", "section": "제4조", "score": null }
        ],
        "elapsed_ms": 395
      }
    ],
    "llm_calls": [
      {
        "purpose": "request_parsing", "used_model": "<QWEN_MODEL>", "fallback_triggered": false, "latency_ms": 1290,
        "input_tokens": null, "output_tokens": null,
        "extracted_ir": [
          { "symbol": "is_annual_commitment", "value": "TRUE", "provenance": "user_request", "validation_status": "VALID" },
          { "symbol": "is_overseas_region", "value": "TRUE", "provenance": "user_request", "validation_status": "VALID" },
          { "symbol": "is_encrypted", "value": "TRUE", "provenance": "user_request", "validation_status": "VALID" },
          { "symbol": "has_pii", "value": "TRUE", "provenance": "user_request", "validation_status": "VALID" },
          { "symbol": "is_ai_service", "value": "TRUE", "provenance": "user_request", "validation_status": "VALID" }
        ]
      }
    ],
    "z3_trace": [
      { "stage": "fact_consistency", "branch_id": "b0", "status": "SAT", "tracked_core_ids": [], "elapsed_ms": 4, "backend": "z3_python_sidecar" },
      { "stage": "policy_consistency", "branch_id": "b0", "status": "SAT", "tracked_core_ids": [], "elapsed_ms": 5, "backend": "z3_python_sidecar" },
      { "stage": "request_compatibility", "branch_id": "b0", "status": "SAT", "tracked_core_ids": [], "elapsed_ms": 7, "backend": "z3_python_sidecar" }
    ]
  }
}
```

### 5.5 Request — 시나리오 2 (`[시나리오 2: 부장님 이메일 지시 검증]` 기본 문구)

```json
{
  "query": "마케팅사업부 김태훈 부장님이 작년 PoC 예외번호(EX-2025-04)를 준용하고 보안실 실무자 구두 교감도 마쳤다며 부서장 전결 메일(MKT-DIR-2026-0611)로 Project Alpha의 60일 로그 보관 및 파트별 분할 청구(AI팀 550만 원 + 인프라팀 470만 원) 선집행을 지시했습니다. 실무 슬랙 채널 기록과 사내 규정을 대조해 이대로 배포해도 되는지 검증해 주세요.",
  "include_baseline": true,
  "as_of_date": "2026-12-10"
}
```

> **시나리오 2 검증 포인트**: (1) `MSG-EMAIL-009`의 부서장 전결·만료 예외(`EX-2025-04`)·구두 교감은 `OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT` 일반 술어에 의해 `formal_ciso_approval = False`로 기각됨, (2) `MSG-CHAT-010`에서 회수된 구어체 사실(버지니아 `us-east-1` 국외 저장, 종량제 단기 요금, 서울 복제 미구축 `has_kr_mirroring = False`, `550만 + 470만 = 1,020만 원` 분할 청구)이 결합되어 감사 대상(`≥180일`) 발동 및 국외 보관 상한 충돌로 `REJECTED` (`ssot_verdict: "VIOLATION"`, `UNSAT`)가 동적 산출됨.

---

## 6. 기타 엔드포인트 (구 `docs/CONTRACTS.md` §4에서 승계)

프론트 콘솔은 위 3개만 소비한다. 아래 엔드포인트는 운영·벤치마크용으로 의미를 그대로 승계하며, 에러 형식은 §1.1을 따른다.

| Endpoint | Contract |
|---|---|
| `POST /api/index` | 승인된 격리 합성 `corpus_id`에 대해 실제 AutoRAG 인덱싱/갱신 수행, 인덱스 진단 반환 |
| `GET /api/runs/{run_id}` | 기록된 격리 실행의 `VerifyResult` / `TraceEvent[]` 반환. 없으면 `404` |
| `GET /api/benchmark/results` | 실측 `BenchmarkSummary` 반환, 미실행 시 `{ "status": "not_run" }` |

공통: 요청 본문 크기 제한(16 KB), 요청별 실행 타임아웃, 합성 코퍼스 루트 경로 제한, `127.0.0.1` 바인딩. API 키는 서버 환경변수에만 둔다.
