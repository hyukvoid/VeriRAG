import { useCallback, useEffect, useRef, useState } from 'react'
import { getHealth, getPolicies, mockPolicies, mockVerify, verify } from './api'
import type { Health, Mode, PolicyMeta, StructuredError, VerifyResponse } from './types'
import { sum } from './format'
import { Step1, Step2, Step3, Step4, Waiting } from './Steps'

// Preset texts copied verbatim from API_CONTRACT.md §5.1 / §5.5.
const PRESETS = [
  {
    label: '클라우드·로그 규정 검토',
    text: '마케팅팀 Project Alpha(AI 추천 서비스)는 미국 리전에서 월간 단기 약정으로 운영 중이며, AES-256 암호화된 PII 포함 로그를 하루 3만 건 생성합니다. 기본 월 인프라비는 800만 원입니다. 로그 보관 기간을 90일로 설정하는 것을 승인 요청합니다.',
  },
  {
    label: '이메일·메신저 지시 검증',
    text: '마케팅사업부 김태훈 부장님이 작년 PoC 예외번호(EX-2025-04)를 준용하고 보안실 실무자 구두 교감도 마쳤다며 부서장 전결 메일(MKT-DIR-2026-0611)로 Project Alpha의 60일 로그 보관 및 파트별 분할 청구(AI팀 550만 원 + 인프라팀 470만 원) 선집행을 지시했습니다. 실무 슬랙 채널 기록과 사내 규정을 대조해 이대로 배포해도 되는지 검증해 주세요.',
  },
]

const STEPS = ['AutoRAG 검색', 'Qwen IR 추출', 'Z3 수학 검증', '최종 판정'] as const

export default function App() {
  const [mode, setMode] = useState<Mode>('live')
  const [query, setQuery] = useState('')
  const [includeBaseline, setIncludeBaseline] = useState(true)
  const [result, setResult] = useState<VerifyResponse | null>(null)
  const [submitted, setSubmitted] = useState('')
  const [error, setError] = useState<StructuredError | null>(null)
  const [loadingSince, setLoadingSince] = useState<number | null>(null)
  const [step, setStep] = useState(0)
  const [dir, setDir] = useState<1 | -1>(1)
  const [health, setHealth] = useState<Health | null | 'error'>(null)
  const [policies, setPolicies] = useState<PolicyMeta[] | 'error' | null>(null)
  const elapsed = useElapsed(loadingSince)
  const queryRef = useRef<HTMLTextAreaElement>(null)

  // Mode switch: drop results so live and mock never mix (UI_SPEC §4.1).
  useEffect(() => {
    setResult(null)
    setError(null)
    setStep(0)
    if (mode === 'mock') {
      setHealth(null)
      setPolicies(mockPolicies)
      return
    }
    setPolicies(null)
    getPolicies().then(setPolicies, () => setPolicies('error'))
    const poll = () => getHealth().then(setHealth, () => setHealth('error'))
    poll()
    const t = setInterval(poll, 30_000)
    return () => clearInterval(t)
  }, [mode])

  const run = useCallback(async (q = query) => {
    if (!q.trim() || loadingSince) return
    setError(null)
    const done = (r: VerifyResponse) => { setResult(r); setSubmitted(q); setDir(-1); setStep(0) }
    if (mode === 'mock') {
      try { done(mockVerify(q, includeBaseline)) } catch (e) { setResult(null); setError(e as StructuredError) }
      return
    }
    setLoadingSince(performance.now())
    try {
      done(await verify(q, includeBaseline))
    } catch (e) {
      setResult(null)
      setError(e as StructuredError)
    } finally {
      setLoadingSince(null)
    }
  }, [query, includeBaseline, mode, loadingSince])

  const go = (n: number) => {
    if (!result || n < 0 || n > 3 || n === step) return
    setDir(n > step ? 1 : -1)
    setStep(n)
  }

  // ←/→ move between steps when not typing.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest?.('textarea, input')) return
      if (e.key === 'ArrowRight') go(step + 1)
      if (e.key === 'ArrowLeft') go(step - 1)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  const rerun = (q: string) => { setQuery(q); run(q) }
  const loading = loadingSince !== null
  const logs = result?.execution_logs
  const stepMeta: { ms?: number; status?: string; tone?: string }[] = result && logs
    ? [
        { ms: sum(logs.autorag_steps.map((s) => s.elapsed_ms)), status: `${logs.autorag_steps.length} round` },
        { ms: sum(logs.llm_calls.map((c) => c.latency_ms)), status: `${logs.llm_calls.length} call` },
        { ms: sum(logs.z3_trace.map((z) => z.elapsed_ms)), status: result.z3_analysis.status, tone: result.z3_analysis.status },
        { status: result.verdict, tone: result.verdict },
      ]
    : [{}, {}, {}, {}]

  return (
    <div className={`app ${mode === 'mock' ? 'is-mock' : ''}`}>
      <header className="bar">
        <div className="bar-id">
          <span className="brand"><img src="/veriRAG_Favicon.jpg" alt="" className="brand-logo" />VeriRAG</span>
          <ConnState mode={mode} health={health} />
          <div className="seg" role="radiogroup" aria-label="데이터 모드">
            {(['live', 'mock'] as const).map((m) => (
              <button key={m} role="radio" aria-checked={mode === m} className={mode === m ? 'on' : ''} onClick={() => setMode(m)} disabled={loading}>
                {m === 'mock' ? 'Mock' : 'Live'}
              </button>
            ))}
          </div>
        </div>
        <div className="bar-presets">
          <span className="presets-label">빠른 예시:</span>
          {PRESETS.map((x) => (
            <button key={x.label} className="btn-sec" onClick={() => { setQuery(x.text); queryRef.current?.focus() }} disabled={loading}>
              {x.label}
            </button>
          ))}
          <button className="btn-sec" onClick={() => { setQuery(''); queryRef.current?.focus() }} disabled={loading}>
            직접 입력
          </button>
        </div>
        <div className="bar-query">
          <textarea
            ref={queryRef}
            aria-label="결재 요청 원문"
            rows={2}
            maxLength={4000}
            value={query}
            placeholder="검토할 결재 요청이나 업무 지시를 자유롭게 입력하세요. 예: 리전, 로그 보관 기간, 월 예산, 결재 경로. Ctrl+Enter로 실행합니다."
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); run() } }}
          />
          <span className="mono counter">{query.length}/4000</span>
        </div>
        <div className="bar-run">
          <label className="check">
            <input type="checkbox" checked={includeBaseline} onChange={(e) => setIncludeBaseline(e.target.checked)} disabled={loading} />
            일반 LLM 비교
          </label>
          <button className="btn-pri" onClick={() => run()} disabled={!query.trim() || loading}>
            {loading ? <>검증 중 <span className="mono">{elapsed}s</span></> : '검증 실행'}
          </button>
        </div>
      </header>

      <nav className="stepper" role="tablist" aria-label="검증 파이프라인">
        {STEPS.map((name, i) => {
          const m = stepMeta[i]
          return (
            <button
              key={name}
              role="tab"
              aria-selected={!!result && step === i}
              className={`step ${result && step === i ? 'on' : ''}`}
              onClick={() => go(i)}
              disabled={!result || loading}
            >
              <span className="mono step-n">{String(i + 1).padStart(2, '0')}</span>
              <span className="step-name">{name}</span>
              <span className="mono step-meta">
                {loading ? '응답 대기' : result ? (
                  <>
                    {m.ms !== undefined && <>{m.ms.toLocaleString()} ms · </>}
                    <span className={`tone-${m.tone ?? 'none'}`}>{m.status}</span>
                  </>
                ) : '—'}
              </span>
            </button>
          )
        })}
      </nav>

      <main className="stage" aria-live="polite">
        {error && <ErrorBanner error={error} onRetry={() => run()} />}
        {loading && <Waiting elapsed={elapsed} />}
        {!loading && !result && !error && <Step1 policies={policies} result={null} version={autoragVersion(health)} />}
        {!loading && result && (
          <div key={`${result.run_id}-${step}`} className={`pane ${dir > 0 ? 'from-right' : 'from-left'}`} role="tabpanel">
            {step === 0 && <Step1 policies={policies} result={result} version={autoragVersion(health)} />}
            {step === 1 && <Step2 result={result} query={submitted} />}
            {step === 2 && <Step3 result={result} />}
            {step === 3 && <Step4 result={result} mode={mode} query={submitted} onRerun={rerun} />}
          </div>
        )}
      </main>

      <footer className="nav">
        <button className="btn-sec" onClick={() => go(step - 1)} disabled={!result || loading || step === 0}>← 이전 단계</button>
        <button className="btn-sec" onClick={() => go(step + 1)} disabled={!result || loading || step === 3}>다음 단계 →</button>
        <span className="mono nav-pos">{result ? `${step + 1} / 4 · ${STEPS[step]}` : ''}</span>
        <button className="btn-quick" onClick={() => go(3)} disabled={!result || loading || step === 3}>최종 판정 바로 보기</button>
      </footer>
    </div>
  )
}

function useElapsed(since: number | null) {
  const [now, setNow] = useState(() => performance.now())
  useEffect(() => {
    if (since === null) return
    const t = setInterval(() => setNow(performance.now()), 100)
    return () => clearInterval(t)
  }, [since])
  return since === null ? '0.0' : (Math.max(0, now - since) / 1000).toFixed(1)
}

function ConnState({ mode, health }: { mode: Mode; health: Health | null | 'error' }) {
  if (mode === 'mock') return <span className="mono mock-flag">MOCK DATA</span>
  if (health === null) return <span className="conn mono"><i />CONNECTING</span>
  if (health === 'error') return <span className="conn mono bad"><i />OFFLINE</span>
  const ok = health.autorag.ok && health.llm.ok && health.z3.ok
  const detail = `AutoRAG ${autoragVersion(health) ?? '버전 미확인'} · ${health.autorag.indexed_count} docs / LLM ${health.llm.primary_model} / Z3 ${health.z3.version}`
  return (
    <span className={`conn mono ${ok ? 'ok' : 'warn'}`} title={detail}>
      <i />{ok ? 'LIVE' : 'DEGRADED'}
      {autoragVersion(health) && <span className="conn-ver">AutoRAG {autoragVersion(health)}</span>}
    </span>
  )
}

// Backend runs `autorag --version` and returns "unknown" when that fails; never display that placeholder.
function autoragVersion(h: Health | null | 'error'): string | null {
  const v = h && h !== 'error' ? h.autorag.version.trim() : ''
  return v && v.toLowerCase() !== 'unknown' ? v.replace(/^autorag\s*/i, '') : null
}

function ErrorBanner({ error, onRetry }: { error: StructuredError; onRetry: () => void }) {
  return (
    <div className="error" role="alert">
      <div>
        <span className="mono">{error.code}</span>
        {error.phase && <span className="mono mute"> {error.phase}</span>}
        <p>{error.message}</p>
      </div>
      {error.retriable && <button className="btn-sec" onClick={onRetry}>다시 시도</button>}
    </div>
  )
}
