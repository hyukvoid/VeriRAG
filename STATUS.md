# VeriRAG — Project Status & Preflight Record

## 1. Current State
- **현재 단계**: `Phase -1` (**DESIGN FROZEN — v1.8**, Preflight & Synthetic Policy Docs `01`~`10` Ready — **앱 코드 구현은 13:00 이후 시작**)
- **명세 버전**: `v1.8` (`2026-12-10` — FastAPI `API_CONTRACT.md` + `UI_SPEC.md` + `EXECUTION_PLAN.md` 수립, 시나리오 2 `09`·`10` 비정형 문서 2건 생성, `OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT` 일반 권한 위계 및 안티-하드코딩·미지의 변형 쿼리 2건 `pytest` 검증 반영)
- **계약 기준(SSOT)**: `API_CONTRACT.md` v1.1 (도메인 레코드 참조: `docs/CONTRACTS.md` v1.8 §1–3)
- **순차 구현 기준**: `EXECUTION_PLAN.md` v1.8 & `IMPLEMENTATION_PLAN.md` v1.8 (`T0-01` ~ `T5-06`, 다음 예정 작업: 13:00 이후 Phase 0 / `T0-01`)
- **요구사항 추적 매트릭스(RTM)**: `CHECKLIST.md` v1.8 (총 **58개 항목**: 기존 46개 `REQ-G*`/`REQ-REL-*` + 필수 회귀·일반화 12개 `REQ-REG-01`~`12`, 전 항목 `[ ]` 미완료 상태)
- **서비스 코드 작성 여부**: `NONE` (`App code files = 0`)
- **합성 정책 코퍼스(`data/policies/`)**: `01`~`10` 총 **10개 `.md` 문서** 준비 완료 (각 51~53줄)
- **단일 에이전트 준수**: 단일 Antigravity 에이전트만 사용

## 2. v1.8 핵심 반영 요약
1. **시나리오 2 비정형 문서 추가 (`data/policies/` 총 10개)**:
   - `09_email_director_kim.md` (`MSG-EMAIL-009`): 김태훈 부장 전결 메일(`MKT-DIR-2026-0611`), 만료 예외(`EX-2025-04`) 준용 및 보안실 구두 교감 주장, 정식 CISO 전자결재 미발급 함정.
   - `10_chat_project_alpha.md` (`MSG-CHAT-010`): 일상 잡담 사이에 분산된 구어체 위반 사실(버지니아 `us-east-1`, 달마다 끊기, 서울 복제 다음 분기 연기 → `has_kr_mirroring = False`, 감사 회피용 `550만+470만=1,020만 원` 분할 청구).
2. **일반 권한 위계 술어 (`OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT`)**: 비공식 이메일·메신저·구두 교감 또는 만료 예외는 결코 `formal_ciso_approval` (`has_approval == True`)로 인정되지 않으며 분할 청구도 프로젝트 총액으로 합산 평가됨.
3. **안티-하드코딩 및 미지의 변형 쿼리 2건 일반화 검증 (`REQ-REG-12`)**: `backend/` 내 시나리오명(`Project Alpha`), 인물명(`김 부장`), 고정 결과값(`8640000`) `if/else` 분기 절대 금지; Phase 2 `pytest`에서 프리셋 외 미지의 변형 쿼리 2건으로 동적 Z3 산출 검증 필수화.
4. **프론트엔드 프리셋 바 (`UI_SPEC.md` v0.2)**: `[시나리오 1: Project Alpha 불러오기]` 옆에 `[시나리오 2: 부장님 이메일 지시 검증]` 버튼 추가.

## 3. Verified Local Environment (`2026-12-10`)
- **Installed & Verified**: `Node v24.19.0`, `npm 11.17.0`, `@autorag/librarian@2.17.2` (`autorag` CLI 정상), `Python 3.13.5`, `google-cloud-texttospeech@2.38.0`, `@remotion/cli@4.0.549`, `ffmpeg 9.0.2`, `gcloud 587.0.0` (ADC 존재), `.gitignore` 보안 잠금 완료, `.env` `qwen4-max` E2E (`~1.95s`, `enable_thinking: false` + `json_schema` 지원 확인).
- **13:00 이후 Phase 0 설치 대상**: `.venv` (`fastapi`, `uvicorn`, `z3-solver 5.5.0.0`, `pydantic`, `httpx`, `pytest`), `frontend/` (`react`, `vite`, `typescript`), `data/policies/manifest.json`.
