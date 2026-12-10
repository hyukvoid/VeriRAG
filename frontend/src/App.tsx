import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { getHealth, getPolicies, indexCorpus, loadPolicyText, mockPolicies, mockVerify, uploadPolicy, verify } from './api'
import type { Health, Mode, PolicyMeta, StructuredError, VerifyResponse } from './types'
import { sum } from './format'
import { Step1, Step2, Step3, Step4, Waiting } from './Steps'
import { Sidebar, isPdf, readLocalDoc, type LocalDoc, type SyncState } from './Sidebar'

// Example texts copied verbatim from API_CONTRACT.md §5.1 / §5.5.
const EXAMPLES = [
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

type Preview = { id: string; title: string; filename: string; local?: LocalDoc }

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
  const [localDocs, setLocalDocs] = useState<LocalDoc[]>([])
  const [collapsed, setCollapsed] = useState(false)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [toast, setToast] = useState<string | null>(null)
  const [sync, setSync] = useState<SyncState>({ phase: 'idle' })
  const [uploading, setUploading] = useState<string | null>(null)
  const elapsed = useElapsed(loadingSince)

  const refreshPolicies = useCallback(() => {
    if (mode === 'mock') { setPolicies(mockPolicies); return }
    getPolicies().then(setPolicies, () => setPolicies('error'))
  }, [mode])

  // Mode switch: drop results so live and mock never mix (UI_SPEC §4.1).
  useEffect(() => {
    setResult(null)
    setError(null)
    setStep(0)
    setPolicies(null)
    setSync({ phase: 'idle' })
    refreshPolicies()
    if (mode === 'mock') { setHealth(null); return }
    const poll = () => getHealth().then(setHealth, () => setHealth('error'))
    poll()
    const t = setInterval(poll, 30_000)
    return () => clearInterval(t)
  }, [mode, refreshPolicies])

  useEffect(() => {
    if (!toast) return
    const t = setTimeout(() => setToast(null), 7000)
    return () => clearTimeout(t)
  }, [toast])

  const run = useCallback(async (q = query) => {
    if (!q.trim() || loadingSince) return
    setError(null)
    const done = (r: VerifyResponse) => { setResult(r); setSubmitted(q); setDir(1); setStep(0) }
    if (mode === 'mock') {
      try { done(mockVerify(q, includeBaseline)) } catch (e) { setResult(null); setError(e as StructuredError) }
      return
    }
    setSubmitted(q)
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

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest?.('textarea, input, dialog')) return
      if (e.key === 'ArrowRight') go(step + 1)
      if (e.key === 'ArrowLeft') go(step - 1)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  // Real calls only: POST /api/index, then GET /api/policies for the fresh count.
  const runSync = async () => {
    if (mode !== 'live') return
    setSync({ phase: 'indexing' })
    try {
      const res = await indexCorpus()
      if (res.ok === false) throw { message: 'AutoRAG가 인덱싱 실패를 보고했습니다.' }
      setSync({ phase: 'refreshing' })
      const list = await getPolicies()
      setPolicies(list)
      setSync({ phase: 'done', count: list.length, elapsedMs: res.elapsed_ms ?? 0, at: Date.now() })
    } catch (e) {
      setSync({ phase: 'error', message: (e as StructuredError).message ?? '알 수 없는 오류' })
    }
  }

  const newVerification = () => { if (loadingSince) return; setResult(null); setError(null); setQuery(''); setStep(0) }
  const editQuery = () => { setResult(null); setError(null); setQuery(submitted) }
  const rerun = (q: string) => { setQuery(q); run(q) }

  const onFiles = async (files: File[]) => {
    const notes: string[] = []
    let n = localDocs.length
    let uploadedAny = false
    try {
      for (const f of files) {
        const doc = await readLocalDoc(f, ++n)
        if (typeof doc === 'string') { notes.push(doc); continue }
        if (mode === 'live') {
          // Shown only while the real request is in flight; extraction/indexing happen server-side.
          setUploading(isPdf(f) ? `PDF 텍스트 추출 및 AutoRAG 인덱싱 중... (${f.name})` : `업로드 및 AutoRAG 인덱싱 중... (${f.name})`)
          try {
            await uploadPolicy(f)
            notes.push(`${f.name} 추가 완료.`)
            uploadedAny = true
            if (doc.pdfUrl) URL.revokeObjectURL(doc.pdfUrl)
            continue
          } catch { /* endpoint missing or offline → local fallback below */ }
        }
        setLocalDocs((xs) => [...xs, doc])
        notes.push(mode === 'mock'
          ? `${f.name}: Mock 모드라 이 브라우저에만 임시 추가했습니다. 검증에는 반영되지 않습니다.`
          : `${f.name}: 서버 업로드(POST /api/policies/upload)를 사용할 수 없어 이 브라우저에만 임시 추가했습니다.${isPdf(f) ? ' PDF 텍스트 추출·인덱싱은 수행되지 않았습니다.' : ''} 검증에는 반영되지 않습니다.`)
      }
      if (mode === 'live' && uploadedAny) {
        setUploading('문서 목록 갱신 중...')
        setPolicies(await getPolicies())
      }
    } catch {
      notes.push('문서 목록을 다시 불러오지 못했습니다.')
    } finally {
      setUploading(null)
    }
    setToast(notes.join('\n'))
  }

  const statuses = useMemo(() => new Map((result?.policy_statuses ?? []).map((s) => [s.doc_id, s])), [result])
  const loading = loadingSince !== null
  const version = health && health !== 'error' && health.autorag.version.toLowerCase() !== 'unknown' ? health.autorag.version : null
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
    <div className={`shell ${collapsed ? 'is-collapsed' : ''} ${mode === 'mock' ? 'is-mock' : ''}`}>
      <Sidebar
        collapsed={collapsed}
        onToggle={() => setCollapsed((c) => !c)}
        onNew={newVerification}
        mode={mode}
        setMode={setMode}
        busy={loading}
        health={health}
        policies={policies}
        localDocs={localDocs}
        statuses={statuses}
        onFiles={onFiles}
        onPreview={setPreview}
        sync={sync}
        onSync={runSync}
        uploading={uploading}
      />

      <main className="main">
        {!result && !loading ? (
          <Hero
            query={query}
            setQuery={setQuery}
            includeBaseline={includeBaseline}
            setIncludeBaseline={setIncludeBaseline}
            onRun={() => run()}
            error={error}
          />
        ) : (
          <div className="pipeline-view">
            <header className="run-head">
              <p className="run-query" title={submitted}>{submitted}</p>
              <button className="btn-ghost" onClick={editQuery} disabled={loading}>질의 수정</button>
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

            <section className="stage" aria-live="polite">
              {loading && <Waiting elapsed={elapsed} />}
              {!loading && result && (
                <div key={`${result.run_id}-${step}`} className={`pane ${dir > 0 ? 'from-right' : 'from-left'}`} role="tabpanel">
                  {step === 0 && <Step1 policies={policies} result={result} version={version} />}
                  {step === 1 && <Step2 result={result} query={submitted} />}
                  {step === 2 && <Step3 result={result} />}
                  {step === 3 && <Step4 result={result} mode={mode} query={submitted} onRerun={rerun} policies={Array.isArray(policies) ? policies : null} />}
                </div>
              )}
            </section>

            <footer className="nav">
              <button className="btn-sec" onClick={() => go(step - 1)} disabled={!result || loading || step === 0}>← 이전 단계</button>
              <button className="btn-sec" onClick={() => go(step + 1)} disabled={!result || loading || step === 3}>다음 단계 →</button>
              <span className="mono nav-pos">{result ? `${step + 1} / 4 · ${STEPS[step]}` : ''}</span>
              <button className="btn-quick" onClick={() => go(3)} disabled={!result || loading || step === 3}>최종 판정 바로 보기</button>
            </footer>
          </div>
        )}
      </main>

      {preview && <PreviewDialog doc={preview} onClose={() => setPreview(null)} />}
      {toast && <div className="toast" role="status" onClick={() => setToast(null)}>{toast}</div>}
    </div>
  )
}

function Hero(p: {
  query: string
  setQuery: (q: string) => void
  includeBaseline: boolean
  setIncludeBaseline: (b: boolean) => void
  onRun: () => void
  error: StructuredError | null
}) {
  const ta = useRef<HTMLTextAreaElement>(null)
  useEffect(() => { ta.current?.focus() }, [])
  return (
    <div className="hero">
      <img src="/veriRAG_Favicon.jpg" alt="" className="hero-logo" />
      <h1>이 결재, 규정과 정말 맞나요?</h1>
      <p className="hero-sub">요청이나 지시 내용을 그대로 붙여 넣으세요. 사내 문서에서 근거를 찾아 Z3로 모순 여부를 증명합니다.</p>

      <div className="composer">
        <textarea
          ref={ta}
          aria-label="검증할 결재 요청 또는 업무 지시"
          rows={5}
          maxLength={4000}
          value={p.query}
          placeholder="검토할 결재 요청이나 업무 지시를 자유롭게 입력하세요. 예: 리전, 로그 보관 기간, 월 예산, 결재 경로"
          onChange={(e) => p.setQuery(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); p.onRun() } }}
        />
        <div className="composer-bar">
          <label className="check">
            <input type="checkbox" checked={p.includeBaseline} onChange={(e) => p.setIncludeBaseline(e.target.checked)} />
            일반 LLM 답변과 비교
          </label>
          <span className="mono mute counter">{p.query.length}/4000 · Ctrl+Enter</span>
          <button className="btn-pri" onClick={p.onRun} disabled={!p.query.trim()}>검증 실행</button>
        </div>
      </div>

      <div className="examples">
        <span className="mute">빠른 예시</span>
        {EXAMPLES.map((x) => (
          <button key={x.label} className="chip" onClick={() => { p.setQuery(x.text); ta.current?.focus() }}>{x.label}</button>
        ))}
      </div>

      {p.error && (
        <div className="error" role="alert">
          <div>
            <span className="mono">{p.error.code}</span>
            {p.error.phase && <span className="mono mute"> {p.error.phase}</span>}
            <p>{p.error.message}</p>
          </div>
          {p.error.retriable && <button className="btn-sec" onClick={p.onRun}>다시 시도</button>}
        </div>
      )}
    </div>
  )
}

function PreviewDialog({ doc, onClose }: { doc: Preview; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  const [text, setText] = useState<string | null>(doc.local?.text ?? null)
  useEffect(() => {
    ref.current?.showModal()
    if (doc.local) return
    const p = loadPolicyText(doc.filename)
    if (p) p.then(setText, () => setText(''))
    else setText('')
  }, [doc])
  return (
    <dialog ref={ref} className="preview" onClose={onClose} onClick={(e) => e.target === ref.current && ref.current?.close()}>
      <header>
        <div>
          <p className="mono mute">{doc.id} · {doc.filename}{doc.local && ' · 이 브라우저에만 저장됨'}</p>
          <h2>{doc.title}</h2>
        </div>
        <button className="icon-btn" onClick={() => ref.current?.close()} aria-label="닫기">×</button>
      </header>
      {doc.local?.pdfUrl
        ? <object className="preview-pdf" data={doc.local.pdfUrl} type="application/pdf" aria-label={doc.filename}>PDF를 표시할 수 없습니다.</object>
        : <pre className="preview-body">{text === null ? '불러오는 중…' : text || '원문을 찾을 수 없습니다.'}</pre>}
    </dialog>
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
