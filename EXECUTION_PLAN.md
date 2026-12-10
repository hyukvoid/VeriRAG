# VeriRAG — Master Execution Plan (`FastAPI` + `React/Vite` + `AutoRAG` + `Z3`)

Version 1.8 | 2026-12-10 | **구현 개시 조건: 13:00 이후 오너 승인 시 시작 (현재 코드 미작성)**
API/데이터 SSOT: `API_CONTRACT.md` (도메인 레코드: `docs/CONTRACTS.md` §1–3) | UI 사양: `UI_SPEC.md` | 세부 작업 매핑: `IMPLEMENTATION_PLAN.md` | 검증 매트릭스: `CHECKLIST.md`

---

## 0. 핵심 아키텍처 및 절대 불변 원칙

1. **기술 스택 (`AGENTS.md` v1.8 & `API_CONTRACT.md` 확정)**:
   - **Backend (`backend/`)**: Python `3.13` + **FastAPI** (`127.0.0.1:8000` loopback 전용) + PyPI `z3-solver` (`5.5.0.0`) + `@autorag/librarian` (`2.17.2`, Node 하위 프로세스 호출 및 실행 커맨드 원문 기록) + Qwen (`QWEN_BASE_URL` / `QWEN_MODEL`, `enable_thinking: false` + `json_schema`).
   - **Frontend (`frontend/`)**: React + Vite + TypeScript (`/api` → `http://127.0.0.1:8000` 프록시, `UI_SPEC.md` 준수 읽기 전용 렌더링).
   - **Test (`tests/` / `backend/tests/`)**: `pytest` 결정론적 단위·일반화·통합 스위트.
2. **하드코딩 절대 금지 (Zero-Hardcoding Invariant)**:
   - `backend/` 코드 내부에 특정 시나리오명(`"Project Alpha"`), 특정 인물(`"김 부장"`, `"김태훈"`), 특정 예외 번호 문자열, 또는 고정 결과 수치(`8640000`, `15600000`, `10200000` 등)에 의존하는 `if/else` 분기·정규식 치팅·고정 룩업 테이블 작성을 **절대 금지**한다.
   - 모든 판정(`verdict` / `ssot_verdict`), `UNSAT Core`, 조건 분기(`branches`), 반사실 대안(`counterfactual`) 수치는 **Qwen이 추출한 범용 Typed IR 필드**(`region`, `billing_cycle`, `retention_days`, `daily_records_man`, `base_monthly_infra_krw_k`, `split_cost_items_krw_k`, `approval_source` / `approval_channel`, `waiver_is_expired`, `has_kr_mirroring`, `cost_params` 등)만을 입력받아 **Z3 제약식과 선형 정수 수식으로 동적 계산**해야 한다.
3. **권한 위계 일반 규칙 (`OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT`)**:
   - Z3 컴파일러 및 검증기에 일반 술어(Universal Predicate)로 문서 권위 위계 규칙(`OFFICIAL_POLICY > FORMAL_WAIVER(조건·유효기간 충족 시만 해당 조항 유예) > INFORMAL_EMAIL_CHAT`)을 적용한다.
   - 비공식 채널(`informal_email`, `informal_chat`, 부서장 이메일 전결, 실무자 구두 교감) 또는 만료된 과거 예외 번호(`waiver_is_expired == True`)는 결코 공식 예외 결재(`formal_ciso_approval` / `has_approval == True`)로 인정되지 않으며, 공식 보안·개인정보·예산 규정을 덮어쓸 수 없다.
   - 동일 프로젝트의 분할 전표 비용(`split_cost_items_krw_k`)은 프로젝트 단위 실질 월 예산으로 합산 평가되어 부서장 전결 쪼개기로 감사 기준을 우회할 수 없다.

---

## Phase 0 — 런타임 초기화 및 조기 통합 스모크 (`T0-01` ~ `T0-06`)

1. **환경 및 패키지 세팅**:
   - Python 가상환경(`.venv`) 생성 및 `fastapi`, `uvicorn`, `pydantic`, `httpx`, `python-dotenv`, `z3-solver`, `pytest` 설치.
   - `frontend/` React + Vite + TypeScript 스캐폴딩 생성.
   - `data/policies/manifest.json` 작성 (총 **10개 문서**: 공식 규정 `01`~`05`, 공식 CISO 유예서 `06`, 행정/네트워크 노이즈 `07`~`08`, 비정형 이메일 `09`, 비정형 메신저 대화록 `10` — 각 문서의 `authority_tier` 명시).
2. **3대 런타임 경계 라이브 확인**:
   - 격리 경로(`.autorag-runtime/`)에서 `autorag lite` 인덱싱 및 검색 호출 커맨드·출력 구조 확인(`~/.autorag` 오염 금지).
   - `.env` 기반 Qwen `json_schema` + `enable_thinking: false` 파싱 스모크(비밀 노출 0건).
   - `z3-solver` 프로세스 싱글턴 + 요청별 독립 `Solver()` 격리 동작 확인.

---

## Phase 1 — Backend & Frontend 핵심 구현 (`T1-01` ~ `T2-05`, `T4-01` ~ `T4-02`)

### 1.1 합성 코퍼스 10개 문서 구성 (`data/policies/`)
- `01_security_audit_policy.md` (`POL-SEC-001`, `OFFICIAL_POLICY`)
- `02_pii_retention_guideline.md` (`POL-PII-002`, `OFFICIAL_POLICY`)
- `03_cloud_billing_policy.md` (`POL-FIN-003`, `OFFICIAL_POLICY`)
- `04_billing_amendment_2026Q2.md` (`POL-FIN-004`, `OFFICIAL_POLICY`)
- `05_ai_model_quality_policy.md` (`POL-AIQ-005`, `OFFICIAL_POLICY`)
- `06_ciso_waiver_EX2026_09.md` (`APR-CISO-EX2026-09`, `FORMAL_WAIVER` — `국내 리전 동시 미러링` 필수 조건부 180일 유예)
- `07_travel_expense_policy.md` (`POL-ADM-007`, `OFFICIAL_POLICY` — 무관 노이즈 1, 분할 결제 금지 조항 포함)
- `08_office_wifi_guideline.md` (`POL-NET-008`, `OFFICIAL_POLICY` — 무관 노이즈 2)
- **`09_email_director_kim.md` (`MSG-EMAIL-009`, `INFORMAL_EMAIL_CHAT` — 시나리오 2 추가)**: 부서장 이메일 전결(`MKT-DIR-2026-0611`), 만료 예외(`EX-2025-04`) 준용 지시, 보안실 실무자 구두 교감 주장, 정식 CISO 전자결재 미발급 상태.
- **`10_chat_project_alpha.md` (`MSG-CHAT-010`, `INFORMAL_EMAIL_CHAT` — 시나리오 2 추가)**: 일상 잡담 사이에 분산된 구어체 위반 사실(버지니아 서버 `us-east-1`, 달마다 끊기, 서울 복제 다음 분기 연기 → `has_kr_mirroring = False`, 감사 회피용 `550만 + 470만 = 1,020만 원` 부서장 전결 쪼개기).

### 1.2 Backend (`backend/`) — 범용 IR 추출 · 권한 위계 · 동적 Z3 검증기
1. **범용 Typed IR 스키마 (`backend/core/models.py`)**:
   - 요청/문서 사실 추출 필드: `region` (`overseas` / `domestic`), `billing_cycle` (`monthly` / `annual`), `retention_days`, `daily_records_man`, `base_monthly_infra_krw_k`, `split_cost_items_krw_k` (분할 청구 항목 배열), `approval_source` (`ciso_written_electronic` / `department_head_email` / `messenger_chat` / `verbal_consensus` / `none`), `waiver_is_expired`, `has_kr_mirroring`, `has_pii`, `is_encrypted`, `is_ai_service`, `is_marketing_dept`.
   - 정책 파라미터/규칙 추출 필드: `cost_params` (`storage_rate_per_man_krw_k`, `annual_discount_pct`, `promo_credit_krw_k` 및 단기 약정 축소율), `Condition`/`Obligation`, `override_target_refs: PolicyRef[]`.
   - **시나리오/인물/수치 하드코딩 분기 0건**: 오직 위 범용 IR 필드만으로 컴파일러가 동작한다.
2. **근거·인용·매니페스트 검증기 (`backend/verification/validator.py`)**:
   - 숫자·단위·연산자·부정·어순 보존 인용 검증(`raw_quote`, `normalized_quote`), `manifest.json` 기반 `authority_tier` 강제 부여, `OUT_OF_SCOPE` 노이즈(`07`, `08` 등) 결정론적 분리.
3. **동적 Z3 `QF_LIA` 컴파일러 & 권한 위계 규칙 (`backend/verification/z3_engine.py`)**:
   - **일반 권한 위계 술어**: `Implies(Or(authority_tier == INFORMAL_EMAIL_CHAT, approval_source != CISO_WRITTEN_ELECTRONIC, waiver_is_expired == True), formal_ciso_approval == False)` → 부서장 이메일/메신저 지시나 만료 예외로는 보안·예산 예외(`OVERRIDDEN`)가 절대 성립하지 않음.
   - **동적 예산·감사 연쇄 수식**: 분할 비용(`split_cost_items_krw_k`)이 존재하면 합산 총액과 표준 산식(`100 * (effective + credit) == (100 - discount_pct) * (base + daily * retention_days * rate)`)을 일치 검증하여 쪼개기 우회를 차단하고, `effective_monthly_budget_krw_k > audit_threshold_krw_k => is_audit_target`을 동적 평가.
   - **3단계 순차 검증 + Stage 4 동적 반사실 대안(`counterfactual`)**:
     - 요청별 독립 `Solver()` 격리 실행: `fact_consistency` → `policy_consistency` → `request_compatibility` → `repair`(`retention_days`, `is_annual_commitment`만 탐색하여 Z3 모델에서 `calculated_budget_krw`와 허용 구간을 동적 추출).
4. **UNSAT Core 기반 AutoRAG 재검색 오케스트레이터 & FastAPI 라우터 (`backend/core/orchestrator.py`, `backend/api/app.py`)**:
   - Round 0 검색 → Qwen 배치 추출 → Z3 UNSAT 시 `PolicyRef` 코어로 Round 1(최대 2라운드) 추가 검색 → 증분 추출 및 처음부터 재활성화 → `API_CONTRACT.md` 응답 스키마(`GET /api/health`, `GET /api/policies`, `POST /api/verify` 등) 반환.

### 1.3 Frontend (`frontend/`) — 감사 콘솔 및 시나리오 1·2 프리셋 바
- `UI_SPEC.md`의 3단 컴플라이언스 감사 콘솔(TopBar, 10개 문서 PolicyRail, Workspace, 우측 LogDrawer) 구현.
- **`RequestPanel` 입력 바 프리셋 버튼 2개**:
  1. `[시나리오 1: Project Alpha 불러오기]` — 월간 약정 90일 배포 승인 및 가능 일수 질의(전역 UNSAT → CISO 유예서 재검색 조건 분기 → 연간 전환 대안 동적 산출).
  2. **`[시나리오 2: 부장님 이메일 지시 검증]`** — *"김 부장님이 작년 예외번호(EX-2025-04) 준용하고 보안팀 구두 협의도 끝났다며 부서장 전결 메일로 60일 보관·분할 품의(550만+470만) 선집행을 지시했습니다. 이대로 배포해도 될까요?"* (비정형 이메일·슬랙 구어체 위반 사실 회수 → `OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT` 권한 위계 위반 + 미러링 미구축 + 분할 결제 감사 회피 적발 → 일반 LLM의 오승인 차단).
- 서버 JSON 읽기 전용 렌더링(클라이언트 측 판정·금액 재계산 금지).

---

## Phase 2 — 결정론적 검증 및 안티-하드코딩 일반화 테스트 (`pytest`)

1. **시나리오 1 & 시나리오 2 정밀 검증 (`tests/test_scenarios.py`)**:
   - 시나리오 1: 월간 무예외 전역 UNSAT(5개 코어) → 유예서(`EX-2026-09`) `has_kr_mirroring` 분기(`True` 시 `180일` / `1,560만 원`, `False` 시 `UNSAT`) → 연간 전환 반사실 대안(`60~90일`, `90일` 시 `864만 원`) 동적 산출 확인.
   - 시나리오 2: 부서장 이메일(`09`) + 슬랙 대화록(`10`) 입력 시 `OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT` 규칙에 의해 `formal_ciso_approval == False`로 판정되고, 만료 예외(`EX-2025-04`) 거부·분할 청구(`550만+470만=1,020만 > 1,000만`) 감사 대상 발동·서울 미러링 미이행(`has_kr_mirroring == False`)까지 결합되어 `REJECTED` (`UNSAT`)가 산출되는지 검증.
2. **필수 회귀 스위트 (`tests/test_regressions.py`)**:
   - `CHECKLIST.md`의 `REQ-REG-01` ~ `REQ-REG-12`(다중 규칙 오버라이드 모호성, 순환 오버라이드, 무권한 승인 거부, 충돌 승인 보류, 숫자·부정 인용 보존, `OUT_OF_SCOPE` 교란 분리, 문서 간 출처 혼합 방지, 요청 간 Solver 격리, Round-0 완결, 동일 근거 반복 종료, `QF_LIA` 불변성, 권한 위계 일반화) 전수 검증.
3. **안티-하드코딩 일반화 검증 테스트 — 미지의 변형 쿼리 2건 (`tests/test_generalization.py`, 필수)**:
   - 프리셋과 전혀 다른 **미지의 변형 입력 2건**(예산·일일 건수·보관 기간·약정 주기·결재 채널을 변경한 케이스)을 `pytest`로 실행하여 Z3가 고정 상수가 아닌 **동적으로 다른 수치와 판정**을 산출하는지 검증한다:
     - **변형 쿼리 A (저예산 소규모 월간 적법 케이스)**: 예: 기본 인프라비 `500만 원`, 일 `2만 건`, 월간 단기 약정, `75일` 보관, AES-256 적용, 비공식 승인 없음 → 동적 실질 월 예산 `500 + (150만 건 × 1.5) − 50 = 675만 원 (6,750,000원 ≤ 1,000만 원)`으로 감사 미발동, 허용 구간 `[60, 90]`, `SAT` (`COMPLIANT`) 산출 확인.
     - **변형 쿼리 B (고예산 연간 약정 + 메신저 비공식 승인 기각 케이스)**: 예: 기본 인프라비 `950만 원`, 일 `4만 건`, 연간 약정, `100일` 해외 보관, 팀장 메신저 승인만 존재 → 연간 20% 할인·100만 크레딧 적용 시에도 `(950 + 600) × 0.8 − 100 = 1,140만 원 (11,400,000원 > 1,000만 원)`으로 감사 대상(`≥180일`) 동적 발동 + 메신저 승인은 `OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT`에 의해 `formal_ciso_approval == False` 기각 + 해외 상한(`≤90/120일`) 충돌로 `UNSAT` (`REJECTED`) 및 완전히 다른 동적 예산 수치가 산출됨을 검증.
   - 정적 코드 스캔 테스트: `backend/` 소스 코드 내에 `"Project Alpha"`, `"김 부장"`, `"김태훈"`, `8640000` 리터럴 분기가 존재하지 않음을 AST/문자열 검사로 함께 검증한다.

---

## Phase 3 — 3자 비교 벤치마크, 통합 E2E 및 발표 패키징 (`T3-01` ~ `T5-06`)

1. **3자 공정 비교 실행 (`plain_llm_rag` vs `autorag_agent` vs `verirag`)**:
   - 동일 10개(+확장) 코퍼스 및 `temperature = 0` 조건에서 Type A(오승인 — 특히 시나리오 2 부서장 전결 메일 속임수), Type B(불가능 대안 제시 — 시나리오 1 월간 60일 착각), 전체 정확도, 지연 시간·호출 수를 실측 기록한다.
2. **통합 QA 및 릴리스**:
   - 프론트엔드 프로덕션 빌드, 브라우저 E2E(시나리오 1·2 프리셋 전환, 드로어 로그 검증), 비밀/경로 격리 최종 스캔, 실측 수치 기반 `README.md` 및 3분 데모 영상 완성.
