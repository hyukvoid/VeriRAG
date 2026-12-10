# VeriRAG — UI Specification (Compliance Audit Console)

Version 0.2 (Draft, 설계 단계 — 시나리오 2 프리셋 및 10개 문서 동기화) | 2026-12-10 | 대상: `frontend/` (React + Vite + TypeScript) | 데이터 계약: `API_CONTRACT.md`

> 구현 전 설계 사양만 담는다. 화면은 서버 JSON을 **읽기 전용**으로 렌더링하며 판정·수치를 클라이언트에서 계산하거나 바꾸지 않는다(`docs/BENCHMARK_UX.md §5 Integrity`).

---

## 1. 디자인 방향

**엔터프라이즈 컴플라이언스 감사 콘솔.** 감사 보고서와 터미널의 중간 — 정보 밀도가 높고, 장식은 없고, 색은 *상태*에만 쓴다.

| 원칙 | 규칙 |
|---|---|
| 무채색 우선 | 화면의 95%는 잉크/종이/뮤트. 상태 색은 배지·배너·좌측 4px 액센트 바에만 |
| 1px 보더 | 모든 패널 구분은 `1px solid var(--line)`. 그림자 없음 |
| 낮은 라운드 | `border-radius: 2px` (배지·버튼·입력 공통). 카드는 `0` |
| 금지 | 보라/파랑 그라데이션, 글래스모피즘, `rounded-2xl` 카드, 이모지 아이콘, 반짝이는 로딩 애니메이션, 가짜 단계 진행 바 |
| 수치는 모노 | 금액·일수·모델명·ID·CLI·JSON은 전부 `JetBrains Mono` + `font-variant-numeric: tabular-nums` |

### 1.1 컬러 팔레트 (6 HEX)

| 토큰 | HEX | 용도 | 대비 (on `--paper`) |
|---|---|---|---|
| `--ink` | `#111418` | 본문, 헤더 바 배경, 강한 보더 | 18.4 : 1 |
| `--paper` | `#FFFFFF` | 앱 배경, 패널 배경 | — |
| `--mute` | `#5F6670` | 보조 텍스트, `FILTERED_NOISE`/`UNUSED` 배지, 비활성 | 5.9 : 1 |
| `--red` | `#B42318` | `REJECTED`, `CONFLICT`, `UNSAT`, Type A/B 경고 | 6.0 : 1 |
| `--emerald` | `#047857` | `APPROVED`, `CITED`, `SAT` | 5.5 : 1 |
| `--amber` | `#B45309` | `CONDITIONAL_APPROVAL`, `RE_SEARCHED`, `CONDITION` 카드, MOCK 배지 | 5.0 : 1 |

파생값(새 HEX 추가 금지, alpha로만 생성):
- `--line`: `rgb(17 20 24 / 0.14)` — 1px 보더
- `--panel`: `rgb(17 20 24 / 0.03)` — 섹션 헤더 띠, 코드 블록 배경
- 상태 배경 틴트: 해당 상태색 `/ 0.08` (예: `rgb(180 35 24 / 0.08)`)

상태는 **색 + 텍스트 라벨**을 항상 함께 표시한다(색각 이상 대응). 색만으로 의미를 전달하지 않는다.

### 1.2 타이포그래피

| 용도 | 폰트 | 크기 / 굵기 |
|---|---|---|
| 본문, 라벨, 요약 | `Pretendard` | 14px / 400, 줄간격 1.55 |
| 섹션 제목 | `Pretendard` | 12px / 600, `letter-spacing: 0.04em`, 대문자(영문)·`--mute` |
| 판정 배너 | `Pretendard` | 22px / 700 |
| 수치·모델명·ID·CLI·JSON | `JetBrains Mono` | 13px / 400 (배너 수치 20px / 600) |
| 조항 인용(excerpt) | `Pretendard` | 14px / 400, 좌측 2px 상태색 보더 |

폰트는 self-host(둘 다 SIL OFL 1.1) — 설치 방식(npm `pretendard` / `@fontsource/jetbrains-mono` vs 정적 파일)은 13시 구현 시 오너 승인 후 결정. 폴백: `Pretendard, -apple-system, "Segoe UI", sans-serif` / `"JetBrains Mono", Consolas, monospace`.

---

## 2. 레이아웃 — 3단 콘솔

데스크톱 기준 최소 폭 1280px. CSS Grid.

```
┌──────────────────────────────────────────────────────────────────────────┐
│ TopBar (48px, --ink 배경, 흰 글자)                                        │
│ VeriRAG │ AutoRAG ● 2.17.2 (10) │ LLM ● <model> │ Z3 ● 5.5.0.0 │ SYNTHETIC │
│                                      [ Mock | Live ]   [실행 로그 보기]   │
├──────────────┬───────────────────────────────────────────────────────────┤
│ PolicyRail   │ Workspace (scroll)                                         │
│ 280px        │ ┌ RequestPanel ─────────────────────────────────────────┐ │
│              │ │ [시나리오 1: Project Alpha] [시나리오 2: 부장님 이메일 지시 검증] │ │
│ 01 POL-SEC   │ │ textarea                    ☑ 일반 LLM 비교 [검증 실행] │ │
│  [CONFLICT]  │ └───────────────────────────────────────────────────────┘ │
│ 02 POL-PII   │ ┌ VerdictBanner (좌측 4px 상태색 바) ───────────────────┐ │
│  [CONFLICT]  │ └───────────────────────────────────────────────────────┘ │
│ …            │ ┌ BaselineColumn ──────┬ VeriRAGColumn ──────────────────┐ │
│ 07 POL-ADM   │ │ 일반 Qwen            │ VeriRAG (AutoRAG + Z3)          │ │
│  [NOISE]     │ └──────────────────────┴─────────────────────────────────┘ │
│ 08 POL-NET   │ ┌ Z3Panel: UNSAT core │ 분기 │ 반사실 대안 ──────────────┐ │
│  [UNUSED]    │ └───────────────────────────────────────────────────────┘ │
│              │ ┌ EvidenceGrid (2열 카드) ──────────────────────────────┐ │
│              │ └───────────────────────────────────────────────────────┘ │
└──────────────┴───────────────────────────────────────────────────────────┘
                                        ┌ LogDrawer (우측 슬라이드, 520px) ┐
                                        │ 탭: AutoRAG │ LLM │ Z3           │
                                        └──────────────────────────────────┘
```

- **Grid**: `grid-template-rows: 48px 1fr; grid-template-columns: 280px 1fr;` TopBar는 2열 span.
- **PolicyRail**과 **Workspace**는 각각 독립 스크롤. 사이 구분 `1px --line`.
- **LogDrawer**는 오버레이(`position: fixed; right: 0; top: 48px; bottom: 0`), `transform: translateX(100%) → 0`, 160ms `ease-out`. `prefers-reduced-motion`이면 전환 없음. 배경 dim 없음(콘솔이 계속 보여야 함).

### 2.1 TopBar

| 요소 | 내용 |
|---|---|
| 제목 | `VeriRAG` (Pretendard 15px/700) |
| 상태 칩 ×3 | `GET /api/health` 결과. `●` 점 색: ok → `--emerald`, 실패 → `--red`. 텍스트는 모노: `AutoRAG 2.17.2 · 10 docs`, `LLM <primary_model>` (+ 폴백 존재 시 `+N`), `Z3 5.5.0.0`. 실패 시 `OFFLINE` 표기 |
| `SYNTHETIC CORPUS` 배지 | `synthetic_corpus: true`일 때 상시 표시 (외곽선 흰색) |
| Mock/Live 토글 | 2칸 세그먼트 컨트롤. Mock 선택 시 TopBar 하단 2px `--amber` 라인 + `MOCK DATA` 배지 상시 표시 |
| `[실행 로그 보기]` | LogDrawer 토글. 결과 없을 때 `disabled` |

health 폴링: 마운트 시 1회 + 30초 간격. Mock 모드에서는 health 칩을 `—`(뮤트)로 표시하고 호출하지 않는다.

### 2.2 PolicyRail (좌측)

- 헤더: `규정 문서 10` (섹션 제목 스타일, `policies.length` 동적 표시).
- 데이터: `GET /api/policies` 목록 + `/api/verify` 결과의 `policy_statuses`를 `doc_id`로 조인. `authority_tier === "INFORMAL_EMAIL_CHAT"`인 행(09·10번)은 `id` 옆에 모노 보조 태그 `INFORMAL`(`--mute`) 표시.
- 행 구성 (높이 ≥ 56px, 하단 1px 보더):
  - 1줄: 번호(`01`, 모노, `--mute`) · `id`(모노 12px) · 우측 정렬 상태 배지
  - 2줄: `title` (13px, 1줄 말줄임, `title` 속성에 전체)
  - 3줄(결과 있을 때만): `reason` (12px, `--mute`, 2줄 말줄임)
- 결과 전: 배지 없음, `is_noise_candidate`면 제목 옆 `noise?` 텍스트(뮤트).
- 행 클릭 → 해당 `doc_id`의 EvidenceCard로 스크롤 + 300ms 외곽선 강조(없으면 무동작).

**상태 배지 매핑**

| status | 텍스트 | 색 |
|---|---|---|
| `CONFLICT` | `CONFLICT` | `--red` 텍스트 + red 틴트 배경 + 1px red 보더 |
| `CITED` | `CITED` | `--emerald` 동일 패턴 |
| `RE_SEARCHED` | `RE-SEARCHED R{round}` | `--amber` 동일 패턴 |
| `FILTERED_NOISE` | `NOISE` | `--mute` 텍스트, 점선 1px 보더, 배경 없음 |
| `UNUSED` | `UNUSED` | `--mute` 텍스트, 보더 없음 |

배지: 모노 11px/600, `padding: 2px 6px`, `radius: 2px`.

### 2.3 Workspace (중앙)

**① RequestPanel**
- 프리셋 버튼 바 (보조 버튼 2개 나란히 배치, 1px `--ink` 보더, 실행은 하지 않고 textarea만 채움):
  1. `[시나리오 1: Project Alpha 불러오기]`: textarea를 `API_CONTRACT.md §5.1` 월간 문구로 채움.
  2. **`[시나리오 2: 부장님 이메일 지시 검증]`**: textarea를 `API_CONTRACT.md §5.5` 부서장 전결 메일·슬랙 대조 검증 문구로 채움.
- `textarea`: 최소 4줄, 모노 아님(Pretendard), `maxLength 4000`, 우하단 글자수(모노).
- 체크박스 `일반 LLM 결과 비교` → `include_baseline` (기본 on).
- `[검증 실행]` (주 버튼: `--ink` 배경/흰 글자). 빈 입력 또는 실행 중이면 `disabled`. `Ctrl+Enter` 단축키.
- 실행 중 표시: 버튼 라벨 `검증 중… 12.4s` (실제 경과 시간만, 모노). 가짜 단계 진행 표시 금지.

**② VerdictBanner** (`aria-live="polite"`)
- 좌측 4px 상태 바 + 상태 틴트 배경. 색: `REJECTED` red / `CONDITIONAL_APPROVAL` amber / `APPROVED` emerald.
- 1줄: `verdict_label` (22px/700) + 우측 모노 칩 `SSOT: VIOLATION`, `Z3: UNSAT`.
- 2줄: `summary`.
- 3줄: `scope_notice` (12px, `--mute`, 항상 표시).
- `ssot_verdict === "INDETERMINATE"`이면 라벨 앞에 `판단 보류` 고정 표기(REJECTED와 구분).

**③ 2분할 비교** (`grid-template-columns: 1fr 1fr`, 사이 1px 보더)

| 좌: `BaselineColumn` — `일반 Qwen (plain_llm_rag)` | 우: `VeriRAGColumn` — `AutoRAG + VeriRAG` |
|---|---|
| `verdict_label` 큰 텍스트 (상태색 없음, `--ink`) | 화면 `verdict_label` (상태색) |
| `answer` 원문 (인용 블록, 가공 없음) | `summary` + 허용 구간 `feasible_retention_range` 모노 (`NONE — 전역 UNSAT` 또는 `60 – 90일`) |
| `hallucination_note`가 있으면 하단 red 틴트 박스: 제목 `오류 탐지` + 본문. 없으면 `오류 없음`(뮤트) | 핵심 수치: 실질 월 예산(`counterfactual.calculated_budget_krw`) `864만 원` 포맷 |
| 메타(모노 12px): `used_model · latency_ms` | 메타: `UNSAT core N개 · 검색 라운드 N` |

`baseline_llm === null`이면 좌측 칸에 `일반 LLM 비교 미포함`(뮤트) 표시, 레이아웃은 유지.

**④ Z3Panel** (3개 하위 블록, 가로 3열 / 1280px 미만에서 세로)
1. **UNSAT Core** — 표: `#` · `doc_id clause`(모노) · `constraint`(모노). SAT면 `충돌 없음 (SAT)` emerald 한 줄.
2. **조건 분기** — `branches[]`마다 한 줄: `has_kr_mirroring = TRUE → SAT · 180 – 180일 · 1,560만 원`. 비어 있으면 블록 숨김.
3. **반사실 대안** — `available`이면 amber 좌측 바 박스: `suggested_change`(모노) / `calculated_budget_krw` 큰 모노 수치 / `explanation`. `available=false`면 `explanation`만 뮤트로. 기본 판정과 시각적으로 분리(“대안은 판정을 바꾸지 않음” 캡션 상시).

**⑤ EvidenceGrid** — 2열 카드 그리드(gap 0, 카드끼리 1px 보더 공유).
- 카드: 상단 1줄 `doc_id · clause`(모노) + 우측 `highlight_tag` 라벨, 2줄 `title`(뮤트), 본문 `excerpt`를 좌측 2px 보더 인용 블록으로.
- `highlight_tag` 색: `CONFLICT` red / `SUPPORT` emerald / `AMENDMENT` ink / `CONDITION` amber.
- `excerpt`는 원문 그대로 텍스트 렌더(마크다운 해석·HTML 삽입 금지 → `**`, 백틱도 그대로 노출).
- 카드 하단 `evidence_id`(모노 11px 뮤트) 클릭 → LogDrawer `AutoRAG` 탭의 해당 hit로 이동·강조.

### 2.4 LogDrawer (우측)

- 헤더: `실행 로그` + `run_id`(모노) + `run_mode` 배지 + 닫기 `×`. `Esc`로 닫힘, 열릴 때 포커스를 헤더로 이동, 닫히면 `[실행 로그 보기]`로 복귀.
- 탭 3개 (`role="tablist"`):
  - **AutoRAG**: 라운드별 블록. `R0 initial` / `R1 unsat_core_conflict` 헤더 → `command`를 터미널 스타일 블록(`--ink` 배경, 흰 모노, `$ ` 프롬프트) → `query`, `top_k`, `elapsed_ms` → hits 표(`doc_id`, `section`, `evidence_id`).
  - **LLM**: 호출별 행: `purpose` · `used_model` · `fallback_triggered`(true면 amber `FALLBACK` 배지) · `latency_ms` · 토큰. 펼침 시 `extracted_ir`를 `JSON.stringify(_, null, 2)` 모노 블록(`--panel` 배경).
  - **Z3**: `z3_trace` 표: `stage` · `branch_id` · `status`(상태색 텍스트) · `tracked_core_ids` · `elapsed_ms` · `backend`.
- 각 블록 우상단 `복사` 버튼(클립보드). 그 외 기능 없음.

---

## 3. 컴포넌트 트리

```
App                         state: mode, query, includeBaseline, result, error, loading, drawerOpen, health, policies
├─ TopBar                   props: health, mode, onModeChange, onToggleDrawer, hasResult
│  ├─ HealthChip ×3
│  └─ ModeToggle
├─ PolicyRail               props: policies, statuses(Map<doc_id, PolicyStatus>), onSelect
│  └─ PolicyRow ×10         (policies.length 동적 렌더)
│     └─ StatusBadge        (공용: status → 텍스트/색 단일 매핑 테이블)
├─ Workspace
│  ├─ RequestPanel          props: query, includeBaseline, loading, onLoadPreset, onChange, onSubmit
│  ├─ ErrorBanner           props: error (StructuredError: code, message, retriable)
│  ├─ VerdictBanner         props: result
│  ├─ CompareSplit
│  │  ├─ BaselineColumn     props: baseline_llm | null
│  │  └─ VeriRAGColumn      props: result
│  ├─ Z3Panel
│  │  ├─ CoreTable
│  │  ├─ BranchList
│  │  └─ CounterfactualBox
│  └─ EvidenceGrid
│     └─ EvidenceCard ×N
└─ LogDrawer                props: open, result, onClose, focusEvidenceId
   ├─ AutoRagTab
   ├─ LlmTab
   └─ Z3Tab
```

- 상태 관리: React `useState`만 사용 (전역 스토어·라우터·데이터 페칭 라이브러리 불필요 — 단일 화면).
- API 호출: `fetch` 래퍼 1개 (`api.ts`: `getHealth`, `getPolicies`, `verify`). 비-2xx면 `body.error`(StructuredError)를 그대로 throw.
- 타입: `API_CONTRACT.md` §2–4의 필드를 `types.ts` 하나에 그대로 옮김(이름 변경 금지).
- 금액 포맷 함수 1개: `formatKrw(8640000) → "864만 원"`, `15600000 → "1,560만 원"`. 만 원으로 나누어떨어지지 않으면 절삭 없이 `8,642,500원`으로 표기.
- 빈/오류 상태: 결과 전 Workspace 하단에 `요청을 입력하고 검증을 실행하세요`(뮤트). 에러 시 ErrorBanner(red 보더) + `retriable`이면 `[다시 시도]`.

---

## 4. Mock / Live 모드 및 시나리오 전환 규칙

### 4.1 모드 정의

| 모드 | 데이터 출처 | 표시 |
|---|---|---|
| `Live` (기본값) | `/api/health`, `/api/policies`, `POST /api/verify` 실제 호출 | 표준 |
| `Mock` | `frontend/src/mocks/` 정적 JSON (`API_CONTRACT.md §5.2`, `§5.4` 응답 + §3 policies 목록 그대로 복사) | TopBar `MOCK DATA` amber 배지 상시 + VerdictBanner 우상단 `MOCK` 워터마크 + LogDrawer `run_mode: mock` |

- Mock은 **백엔드 미완성 상태의 UI 개발·리허설 전용**이다. 라이브 데모·벤치마크·영상에서 Mock 결과를 실제 결과로 제시하지 않는다(`AGENTS.md` Invariant 1, `docs/BENCHMARK_UX.md §6`).
- 모드 전환 시 `result`, `error`를 초기화한다(모드 간 결과 혼합 금지). `query`는 유지.
- Mock 응답은 실제 지연을 흉내 내지 않는다(즉시 반환, 가짜 로딩 금지).

### 4.2 Mock 시나리오 선택 규칙 (`월간` → `연간`)

`[검증 실행]` 시 `query` 문자열 검사 (위에서부터 첫 매칭):

| # | 조건 | 반환 픽스처 |
|---|---|---|
| 1 | `query.includes("김태훈") \|\| query.includes("전결 메일") \|\| query.includes("EX-2025-04")` | `verify_scenario2_informal.json` (시나리오 2 — `REJECTED`, 권한 위계 위반 + 분할 청구 + 미러링 미구축) |
| 2 | `query.includes("연간")` | `verify_annual.json` (§5.4 — `CONDITIONAL_APPROVAL`, SAT, 864만 원) |
| 3 | `query.includes("월간")` | `verify_monthly.json` (§5.2 — `REJECTED`, UNSAT) |
| 4 | 그 외 | 결과 없음 + ErrorBanner: `Mock 모드는 프리셋 시나리오(시나리오 1 월간/연간, 시나리오 2)만 지원합니다. 임의 질의는 Live 모드로 전환하세요.` (`code: "INVALID_INPUT"`, `retriable: false`) |

- `include_baseline=false`이면 픽스처의 `baseline_llm`을 `null`로 바꿔 렌더(그 외 필드는 수정하지 않음).

### 4.3 데모 흐름 (리허설 기준)

1. `[Project Alpha 불러오기]` → 월간 문구 입력됨.
2. `[검증 실행]` → **REJECTED** 배너(red). 좌측 Qwen은 “60일로 줄이면 승인” + `오류 탐지: Type B` 박스. PolicyRail: 01·02·04·05 `CONFLICT`, 03 `CITED`, 06 `RE-SEARCHED R1`, 07 `NOISE`, 08 `UNUSED`. Z3Panel: core 5개 · 분기(`has_kr_mirroring`) · 반사실 대안 `연간 약정 전환 → 864만 원`.
3. 사용자가 textarea에서 `월간` → `연간`으로 직접 수정 후 재실행.
4. → **CONDITIONAL_APPROVAL** 배너(amber), 허용 구간 `60 – 90일`, 실질 월 예산 `864만 원`. PolicyRail: 01–05 `CITED`, 06 `UNUSED`, 07 `NOISE`, 08 `UNUSED`.
5. `[실행 로그 보기]` → 드로어에서 R0/R1 검색 커맨드, LLM IR JSON, Z3 stage trace 확인.

---

## 5. 접근성·품질 체크 (구현 완료 기준)

- 모든 상태는 텍스트 라벨 동반, 본문 대비 ≥ 4.5 : 1 (§1.1 표).
- 키보드만으로 전체 흐름 가능: Tab 순서 TopBar → Rail → RequestPanel → 결과, `Ctrl+Enter` 실행, `Esc` 드로어 닫기, 포커스 링 `2px solid var(--ink)` + `outline-offset: 2px`.
- `prefers-reduced-motion` 존중(드로어 전환 제거).
- 서버 텍스트(`answer`, `excerpt`, `reason`, `command`)는 전부 텍스트 노드로 렌더 — `dangerouslySetInnerHTML` 금지.
- 화면에서 verdict/수치 재계산 금지. 표시값은 응답 필드 그대로(포맷만 적용).
