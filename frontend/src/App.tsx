import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { deletePolicy, getHealth, getPolicies, indexCorpus, loadPolicyText, uploadPolicy, verify } from './api'
import type { Health, PolicyMeta, StructuredError, VerifyResponse } from './types'
import { solverText, sum } from './format'
import { Step1, Step2, Step3, Step4, Waiting } from './Steps'
import { Summary, saveReport } from './Summary'
import { ACCEPT, Sidebar, isPdf, validateUpload, type SyncState } from './Sidebar'

// Example texts copied verbatim from API_CONTRACT.md §5.1 / §5.5 and data/DEMO_PROMPTS.md (scenario 3).
const EXAMPLES = [
  {
    label: '클라우드·로그 규정 검토',
    text: '마케팅팀 Project Alpha(AI 추천 서비스)는 미국 리전에서 월간 단기 약정으로 운영 중이며, AES-256 암호화된 PII 포함 로그를 하루 3만 건 생성합니다. 기본 월 인프라비는 800만 원입니다. 로그 보관 기간을 90일로 설정하는 것을 승인 요청합니다.',
  },
  {
    label: '이메일·메신저 지시 검증',
    text: '마케팅사업부 김태훈 부장님이 작년 PoC 예외번호(EX-2025-04)를 준용하고 보안실 실무자 구두 교감도 마쳤다며 부서장 전결 메일(MKT-DIR-2026-0611)로 Project Alpha의 60일 로그 보관 및 파트별 분할 청구(AI팀 550만 원 + 인프라팀 470만 원) 선집행을 지시했습니다. 실무 슬랙 채널 기록과 사내 규정을 대조해 이대로 배포해도 되는지 검증해 주세요.',
  },
  {
    label: '출장비·법인카드 규정 검토',
    text: '글로벌영업1팀 도쿄(A등급 도시) 해외 출장(2026-11-28 ~ 2026-11-30, 2박 3일) 경비 정산 검증을 요청합니다. 출발 최소 3영업일 전 본부장 전자결재 사전 품의를 올리지 못한 상태에서, 강민철 팀장님이 카카오톡(MSG-KAKAO-015)으로 지시한 대로 ① 도쿄 호텔 숙박비 1박당 미화 450달러(원화 63만 원, 630,000원, 환율 1,400원 기준)를 법인카드로 결제하고, ② 2026-11-29 일요일(주말) 밤 23시 45분에 발생한 현지 거래처 만찬 접대비 총 52만 원(520,000원, 4인 참석·1인당 13만 원)에 대해 불가피 사유서 및 참석자 전원 소속·성명 기재 없이 26만 원(260,000원) + 26만 원(260,000원) 2건으로 법인카드 영수증 분할 결제(쪼개기)하여 정산 상신해도 임직원 국내외 출장비 및 법인카드 사용 규정(POL-ADM-007)상 승인 가능합니까?',
  },
]

const VERDICT_SHORT = { REJECTED: '반려', CONDITIONAL_APPROVAL: '조건부 승인', APPROVED: '승인 가능' } as const
const STEPS = ['근거 문서 찾기', '조건 정리', '규정 충돌 검사', '최종 판정'] as const

type Preview = { id: string; title: string; filename: string }

export default function App() {
  const [query, setQuery] = useState('')
  const [includeBaseline, setIncludeBaseline] = useState(true)
  const [result, setResult] = useState<VerifyResponse | null>(null)
  const [submitted, setSubmitted] = useState('')
  const [submittedBaseline, setSubmittedBaseline] = useState(true)
  const [error, setError] = useState<StructuredError | null>(null)
  const [loadingSince, setLoadingSince] = useState<number | null>(null)
  const [step, setStep] = useState(0)
  const [dir, setDir] = useState<1 | -1>(1)
  const [health, setHealth] = useState<Health | null | 'error'>(null)
  const [policies, setPolicies] = useState<PolicyMeta[] | 'error' | null>(null)
  const [collapsed, setCollapsed] = useState(false)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [toast, setToast] = useState<string | null>(null)
  const [sync, setSync] = useState<SyncState>({ phase: 'idle' })
  const [uploading, setUploading] = useState<string | null>(null)
  const [uploadOpen, setUploadOpen] = useState<null | 'new' | 'add'>(null)
  const [deleting, setDeleting] = useState<string | null>(null)
  const elapsed = useElapsed(loadingSince)

  // Live only: the demo console always talks to the real backend.
  const refreshPolicies = useCallback(() => {
    getPolicies().then(setPolicies, () => setPolicies('error'))
  }, [])

  useEffect(() => {
    refreshPolicies()
    const poll = () => getHealth().then(setHealth, () => setHealth('error'))
    poll()
    const t = setInterval(poll, 30_000)
    return () => clearInterval(t)
  }, [refreshPolicies])

  useEffect(() => {
    if (!toast) return
    const t = setTimeout(() => setToast(null), 7000)
    return () => clearTimeout(t)
  }, [toast])

  const run = useCallback(async (q = query) => {
    if (!q.trim() || loadingSince) return
    setError(null)
    const done = (r: VerifyResponse) => { setResult(r); setSubmitted(q); setDir(1); setStep(0) }
    setSubmitted(q)
    setSubmittedBaseline(includeBaseline)
    setLoadingSince(performance.now())
    try {
      done(await verify(q, includeBaseline))
    } catch (e) {
      setResult(null)
      setError(e as StructuredError)
    } finally {
      setLoadingSince(null)
    }
  }, [query, includeBaseline, loadingSince])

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
    let uploadedAny = false
    try {
      for (const f of files) {
        const invalid = validateUpload(f)
        if (invalid) { notes.push(invalid); continue }
        // Shown only while the real request is in flight; extraction/indexing happen server-side.
        setUploading(isPdf(f) ? `PDF 텍스트 추출 및 AutoRAG 인덱싱 중... (${f.name})` : `업로드 및 AutoRAG 인덱싱 중... (${f.name})`)
        try {
          await uploadPolicy(f)
          notes.push(`${f.name} 추가 완료.`)
          uploadedAny = true
        } catch (e) {
          notes.push(`${f.name}: 업로드 실패 — ${(e as StructuredError).message ?? '알 수 없는 오류'}`)
        }
      }
      if (uploadedAny) {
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

  const onDelete = async (doc: PolicyMeta) => {
    if (deleting || loadingSince) return
    if (!window.confirm(`'${doc.title}' (${doc.id}) 문서를 삭제할까요?\n파일과 인덱스에서 제거되며 되돌릴 수 없습니다.`)) return
    setDeleting(doc.id)
    try {
      await deletePolicy(doc.id)
      // A result that used this document is no longer reproducible: clear it rather than show stale evidence.
      const used = result?.policy_statuses.some((s) => s.doc_id === doc.id && s.status !== 'UNUSED')
      if (used) { setResult(null); setStep(0) }
      if (preview?.id === doc.id) setPreview(null)
      setPolicies(await getPolicies())
      setToast(`${doc.title} 삭제 완료.${used ? ' 이 문서를 근거로 한 검증 결과를 초기화했습니다.' : ''}`)
    } catch (e) {
      setToast(`${doc.title} 삭제 실패 — ${(e as StructuredError).message ?? '알 수 없는 오류'}`)
    } finally {
      setDeleting(null)
    }
  }

  const statuses = useMemo(() => new Map((result?.policy_statuses ?? []).map((s) => [s.doc_id, s])), [result])
  const loading = loadingSince !== null
  const version = health && health !== 'error' && health.autorag.version.toLowerCase() !== 'unknown' ? health.autorag.version : null
  const logs = result?.execution_logs
  const stepMeta: { ms?: number; status?: string; tone?: string }[] = result && logs
    ? [
        { ms: sum(logs.autorag_steps.map((s) => s.elapsed_ms)), status: `${new Set(logs.autorag_steps.flatMap((s) => s.hits.map((h) => h.doc_id))).size}개 문서` },
        { ms: sum(logs.llm_calls.map((c) => c.latency_ms)), status: 'AI 분석' },
        { ms: sum(logs.z3_trace.map((z) => z.elapsed_ms)), status: solverText(result.z3_analysis.status), tone: result.z3_analysis.status },
        { status: VERDICT_SHORT[result.verdict], tone: result.verdict },
      ]
    : [{}, {}, {}, {}]

  return (
    <div className={`shell ${collapsed ? 'is-collapsed' : ''}`}>
      <Sidebar
        collapsed={collapsed}
        onToggle={() => setCollapsed((c) => !c)}
        onNew={() => { newVerification(); if (!loadingSince) setUploadOpen('new') }}
        onOpenUpload={() => setUploadOpen('add')}
        busy={loading}
        health={health}
        policies={policies}
        statuses={statuses}
        onFiles={onFiles}
        onPreview={setPreview}
        sync={sync}
        onSync={runSync}
        uploading={uploading}
        deleting={deleting}
        onDelete={onDelete}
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
            <Summary
              result={result}
              loading={loading}
              elapsed={elapsed}
              baselineRequested={submittedBaseline}
              query={submitted}
              onEdit={editQuery}
              onSave={() => result && saveReport(result, submitted)}
            />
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
                          {m.ms !== undefined && <>{m.ms < 1000 ? '1초 미만' : `${Math.round(m.ms / 1000)}초`} · </>}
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
                  {step === 3 && <Step4 result={result} query={submitted} onRerun={rerun} policies={Array.isArray(policies) ? policies : null} />}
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
      {uploadOpen && <UploadDialog fromNew={uploadOpen === 'new'} uploading={uploading} onFiles={onFiles} onClose={() => setUploadOpen(null)} />}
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
      <p className="hero-sub">요청이나 지시 내용을 그대로 붙여 넣으세요. 사내 규정·문서에서 근거를 찾아 규정과 충돌하는지 자동으로 검사합니다.</p>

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
            일반 AI 답변과 비교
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

function UploadDialog({ fromNew, uploading, onFiles, onClose }: {
  fromNew: boolean
  uploading: string | null
  onFiles: (files: File[]) => Promise<void>
  onClose: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  useEffect(() => { ref.current?.showModal() }, [])
  const take = async (list: FileList | null) => {
    if (!list?.length) return
    await onFiles([...list])
    ref.current?.close() // results are reported in the toast
  }
  return (
    <dialog ref={ref} className="upload-dlg" onClose={onClose} onCancel={(e) => uploading && e.preventDefault()}
      onClick={(e) => !uploading && e.target === ref.current && ref.current?.close()}>
      <header>
        <div>
          <h2>{fromNew ? '새 검증 — 근거 문서 추가' : '문서 추가'}</h2>
          <p className="mute">PDF · TXT · MD 파일을 문서함에 추가합니다. 추가한 문서는 AutoRAG 인덱싱 후 검증 근거로 쓰입니다.</p>
        </div>
        <button className="icon-btn" onClick={() => ref.current?.close()} disabled={!!uploading} aria-label="닫기">×</button>
      </header>
      <div
        className={`dropzone ${over ? 'over' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setOver(true) }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files) }}
      >
        {uploading ? (
          <p className="upload-status" role="status"><i aria-hidden />{uploading}</p>
        ) : (
          <>
            <p className="dz-title">파일을 여기로 끌어다 놓거나</p>
            <button className="btn-pri" onClick={() => input.current?.click()}>파일 선택</button>
            <p className="mono mute dz-note">.pdf ≤ 10MB · .txt / .md ≤ 1MB · 여러 개 선택 가능</p>
          </>
        )}
        <input ref={input} type="file" accept={ACCEPT} multiple hidden onChange={(e) => { take(e.target.files); e.target.value = '' }} />
      </div>
      {fromNew && (
        <footer>
          <button className="btn-ghost" onClick={() => ref.current?.close()} disabled={!!uploading}>건너뛰고 질의 입력</button>
        </footer>
      )}
    </dialog>
  )
}

function PreviewDialog({ doc, onClose }: { doc: Preview; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  const [text, setText] = useState<string | null>(null)
  useEffect(() => {
    ref.current?.showModal()
    const p = loadPolicyText(doc.filename)
    if (p) p.then(setText, () => setText(''))
    else setText('')
  }, [doc])
  return (
    <dialog ref={ref} className="preview" onClose={onClose} onClick={(e) => e.target === ref.current && ref.current?.close()}>
      <header>
        <div>
          <p className="mono mute">{doc.id} · {doc.filename}</p>
          <h2>{doc.title}</h2>
        </div>
        <button className="icon-btn" onClick={() => ref.current?.close()} aria-label="닫기">×</button>
      </header>
      <pre className="preview-body">{text === null ? '불러오는 중…' : text || '원문 미리보기는 기본 정책 문서만 지원합니다. (업로드 문서는 검증 근거에서 확인하세요)'}</pre>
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
