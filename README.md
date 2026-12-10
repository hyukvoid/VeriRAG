# VeriRAG

결재 요청이 사내 규정과 맞는지 검증하는 도구입니다. AutoRAG로 근거 문서를 찾고, Qwen이 요청과 문서에서 판단 조건을 구조화하고, Z3가 그 조건들이 동시에 성립할 수 있는지 판정합니다. 공식 규정·예외 승인서·이메일·메신저 지시가 섞여 있을 때 권한 위계(공식 규정 > 공식 예외 > 비공식 지시)를 적용하고, 반려 시에는 조정 가능한 조건(예: 약정 방식, 보관 기간)을 바꿨을 때의 대안을 함께 계산합니다.

같은 질의에 대해 일반 LLM 단독 답변을 함께 받아, 규정 검증 결과와 어긋나는 부분을 화면에 표시합니다.

![시작 화면](docs/screenshots/01-start.png)

## 화면

검증 결과 상단에는 일반 AI 답변과 VeriRAG 판정이 나란히 표시되고, 아래에서 4단계(근거 문서 찾기 → 조건 정리 → 규정 충돌 검사 → 최종 판정)를 차례로 볼 수 있습니다.

![검증 결과 — 일반 AI 답변과 VeriRAG 판정 비교](docs/screenshots/02-result-summary.png)

최종 판정 단계에서는 요청·비공식 채널 문서와 공식 규정·예외 문서가 규정 검증 결과로 어떻게 연결되는지 다이어그램으로 보여 줍니다. 노드를 누르면 해당 문서의 근거 문장이 오른쪽(좁은 화면에서는 아래)에 표시됩니다.

![충돌 구조 다이어그램](docs/screenshots/03-conflict-graph.png)

위 두 화면은 시나리오 1을 Live 백엔드로 실행한 결과입니다. 이 실행에서 일반 AI 답변은 `조건부 승인`, VeriRAG는 `반려`(충돌 조항 7개)로 판정했습니다.

## 구조

```
backend/            FastAPI 서버 (127.0.0.1:8000)
  main.py           HTTP 엔드포인트
  orchestrator.py   검증 파이프라인 (검색 → AST 추출 → Z3 → 재검색 → 판정 매핑)
  autorag_client.py AutoRAG 호출 (Node 하위 프로세스 autorag_worker.mjs)
  llm_client.py     Qwen 호출, 구조화 출력 파싱, 일반 LLM 비교 답변
  z3_engine.py      AST → Z3 제약 컴파일, 검증, 허용 구간·대안 탐색
  manifest.py       data/policies/manifest.json 로딩, 업로드·삭제, 인용 검증
  models.py         요청·응답 스키마 (Pydantic)
  tests/            pytest
frontend/           React + Vite + TypeScript (localhost:5173, /api → :8000 프록시)
  src/App.tsx       시작 화면, 4단계 결과 화면, 업로드·미리보기 대화상자
  src/Summary.tsx   일반 AI 답변 vs VeriRAG 판정 비교
  src/Steps.tsx     단계별 화면
  src/ConflictGraph.tsx  충돌 구조 다이어그램과 근거 인스펙터 (SVG)
  src/ConstraintBar.tsx  보관 기간·월 예산 경계 게이지
  src/Sidebar.tsx   데이터 소스·권한 위계별 문서함, 동기화, 업로드·삭제
data/policies/      합성 정책 코퍼스와 manifest.json (문서별 authority_tier)
API_CONTRACT.md     HTTP API 계약
```

### 검증 흐름 (`backend/orchestrator.py`)

1. AutoRAG로 1차 검색(Round 0, rerank 포함). 요청 시 일반 LLM 답변을 병렬로 생성합니다.
2. Qwen이 질의와 검색 문서에서 변수·사실·규칙을 하나의 구조화 AST로 추출하고, `manifest.json`의 권한 등급과 인용 문장 일치 여부를 확인합니다.
3. Z3가 AST를 제약식으로 컴파일해 사실 일관성 → 규칙 일관성 → 요청 양립성을 차례로 검사합니다. 충돌하면 충돌 조항(UNSAT core)을 돌려줍니다.
4. 충돌 조항이 가리키는 규정으로 최대 2라운드까지 추가 검색해 다시 검증합니다.
5. 결과를 `verdict`(`REJECTED` / `CONDITIONAL_APPROVAL` / `APPROVED`)와 `ssot_verdict`로 매핑합니다. 필요한 사실이 빠져 있으면 승인하지 않고 `INDETERMINATE`(판단 보류)로 반환합니다.
6. 일반 LLM 답변을 검증 결과와 대조해 오류 설명(`hallucination_note`)을 붙입니다.

### API

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/api/health` | AutoRAG · LLM · Z3 가용 상태와 버전 |
| GET | `/api/policies` | 문서 목록 (`manifest.json` 기준) |
| POST | `/api/verify` | 검증 실행. 본문: `{ "query": "...", "include_baseline": true }` |
| POST | `/api/policies/upload` | PDF · TXT · MD 업로드(최대 10MB), `data/policies/`에 저장 후 재인덱싱 |
| DELETE | `/api/policies/{doc_id}` | 업로드 문서(`*-UPL-*`) 삭제와 전체 재인덱싱. 기본 코퍼스는 403, 없는 ID는 404 |
| POST | `/api/index` | AutoRAG 인덱스 갱신 |
| GET | `/api/runs/{run_id}` | 기록된 실행 결과 조회 |
| GET | `/api/benchmark/results` | 현재는 `{"status": "not_run"}`만 반환 |

응답 필드와 오류 형식은 [`API_CONTRACT.md`](API_CONTRACT.md)를 따릅니다. 업로드·삭제 엔드포인트는 아직 계약 문서에 반영되지 않았습니다.

## 검증 시나리오

질의문 원문과 문서별 기대 판정은 [`data/DEMO_PROMPTS.md`](data/DEMO_PROMPTS.md)에 있습니다. 시작 화면의 빠른 예시 버튼 3개가 각 시나리오 질의를 입력창에 채웁니다. 아래 판정은 해당 문서에 적힌 기대값입니다.

| 시나리오 | 내용 | 기대 판정 | 대안 |
|---|---|---|---|
| 1. 클라우드·로그 규정 검토 | 미국 리전·월간 약정·90일 보관 요청. 크레딧 축소로 실질 월 예산이 1,000만 원을 넘어 감사 대상(최소 180일)이 되고, 국외 보관 상한과 충돌 | 반려 | 국내 미러링 충족 시 180일, 연간 약정 전환 시 60~90일(90일 기준 월 864만 원) |
| 2. 이메일·메신저 지시 검증 | 부서장 전결 메일·구두 협의·만료된 예외번호로 승인을 주장하고, 비용을 550만 + 470만 원으로 나눠 청구 | 반려 (비공식 지시는 공식 예외로 인정되지 않음, 분할 청구는 합산 평가) | 연간 약정 전환 시 60~90일(60일 기준 월 756만 원) |
| 3. 출장비·법인카드 규정 검토 | 사전 품의 없이 팀장 카카오톡 지시로 해외 숙박비 한도 초과, 주말 심야 접대비를 두 건으로 나눠 결제. 클라우드·보안 규정은 무관 문서로 분리 | 반려 | 숙박비 1박 320달러 이하, 평일 정상 시간대 단일 전표 결제 등 |

일반 LLM 비교에서 확인하는 오류 유형은 두 가지입니다.

- 잘못된 승인: 규정상 반려인데 승인으로 답한 경우 (예: 비공식 지시를 결재로 인정)
- 실행 불가능한 대안 제시: 어떤 값으로도 성립하지 않는 조건을 대안으로 제시한 경우

## 로컬 실행

필요 환경: Python 3.13, Node.js 24, `@autorag/librarian` 전역 설치, Qwen 호환 API 키.

```bash
# 1) AutoRAG
npm install -g @autorag/librarian

# 2) 백엔드
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt      # macOS/Linux: .venv/bin/pip
cp .env.example .env                                # QWEN_BASE_URL, QWEN_API_KEY, QWEN_MODEL 입력
.venv/Scripts/uvicorn backend.main:app --host 127.0.0.1 --port 8000

# 3) 프론트엔드 (다른 터미널)
cd frontend
npm install
npm run dev                                         # http://localhost:5173
```

처음 실행하거나 `data/policies/`의 문서를 바꾼 뒤에는 화면 왼쪽 `데이터 소스`의 `동기화` 버튼(`POST /api/index`)으로 인덱스를 갱신합니다. AutoRAG 작업 파일은 `.autorag-runtime/`에 저장되며 git에서 제외됩니다.

`.env`는 커밋하지 않습니다. 선택 환경 변수는 `backend/config.py`에 있습니다 (`AUTORAG_POLICY_DIR`, `AUTORAG_EMBEDDING_MODEL`, `AUTORAG_RERANK_MODEL`, `VERIRAG_REQUEST_TIMEOUT_MS`, `VERIRAG_Z3_TIMEOUT_MS`).

## 테스트

```bash
.venv/Scripts/python -m pytest backend/tests        # Z3 검증·권한 위계·하드코딩 금지 검사 (5개)
cd frontend && npm run build                        # 타입 검사 + 프로덕션 빌드
node --experimental-strip-types tests/format.test.ts
```

## 범위와 한계

- `data/policies/`의 문서는 시연용 합성 데이터입니다.
- 규정 검증(Z3) 결과는 검색·추출된 규칙 집합 안에서의 논리적 양립성 판단이며, 사실의 정확성이나 법적 승인을 보장하지 않습니다. 검색되지 않은 규정은 반영되지 않을 수 있습니다.
- 검증 1회에 LLM 호출이 여러 번 포함되어 보통 1~2분이 걸립니다.
