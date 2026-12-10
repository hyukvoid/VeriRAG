import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { AuthorityTier, Health, Mode, PolicyMeta, PolicyStatus } from './types'

// pdfUrl: object URL for the browser's built-in PDF viewer (no client-side text extraction).
export interface LocalDoc { id: string; filename: string; title: string; text: string; pdfUrl?: string }

export type SyncState =
  | { phase: 'idle' }
  | { phase: 'indexing' | 'refreshing' }
  | { phase: 'done'; count: number; elapsedMs: number; at: number }
  | { phase: 'error'; message: string }

const MAX_TEXT_BYTES = 1_000_000
const MAX_PDF_BYTES = 20_000_000
const ACCEPT = '.pdf,.txt,.md'
const TAG: Partial<Record<PolicyStatus['status'], string>> = { CONFLICT: '충돌', CITED: '인용', RE_SEARCHED: '재검색' }

/* ---------- source channels ---------- */

type Source = 'official' | 'obsidian' | 'mail' | 'messenger'
// shortcut: inferred from authority_tier / category / id prefix; switch to a manifest `source` field once the API exposes one.
export function sourceOf(p: PolicyMeta): Source {
  if (p.authority_tier !== 'INFORMAL_EMAIL_CHAT') return 'official'
  if (/^OBS-/i.test(p.id) || /obsidian/i.test(p.filename)) return 'obsidian'
  if (p.category === 'informal_email') return 'mail'
  return 'messenger'
}

const SOURCES: { id: Source; label: string; sub: string; icon: ReactNode }[] = [
  { id: 'official', label: '사내 공식 규정', sub: '규정·승인 문서', icon: <IconFolder /> },
  { id: 'obsidian', label: 'Obsidian', sub: '볼트 노트 (.md)', icon: <IconNote /> },
  { id: 'mail', label: 'Gmail / 사내 메일', sub: '메일 아카이브', icon: <IconMail /> },
  { id: 'messenger', label: '카카오톡 / 메신저', sub: '대화 로그', icon: <IconChat /> },
]

/* ---------- authority tiers ---------- */

const TIERS: { id: AuthorityTier; title: string; note: string }[] = [
  { id: 'OFFICIAL_POLICY', title: '① 공식 규정 (OFFICIAL)', note: '최상위 효력' },
  { id: 'FORMAL_WAIVER', title: '② 공식 예외·승인 (WAIVER)', note: '기간 한정' },
  { id: 'INFORMAL_EMAIL_CHAT', title: '③ 비공식 채널 (이메일·카톡·옵시디언)', note: '규정 우선 불가' },
]

interface Props {
  collapsed: boolean
  onToggle: () => void
  onNew: () => void
  mode: Mode
  setMode: (m: Mode) => void
  busy: boolean
  health: Health | null | 'error'
  policies: PolicyMeta[] | 'error' | null
  localDocs: LocalDoc[]
  statuses: Map<string, PolicyStatus>
  onFiles: (files: File[]) => void
  onPreview: (doc: { id: string; title: string; filename: string; local?: LocalDoc }) => void
  sync: SyncState
  onSync: () => void
  uploading: string | null
}

export function Sidebar(p: Props) {
  const fileInput = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const [filter, setFilter] = useState<Source | null>(null)
  const [closed, setClosed] = useState<Set<AuthorityTier>>(new Set())
  const pick = (list: FileList | null) => {
    if (!list) return
    p.onFiles([...list])
    if (fileInput.current) fileInput.current.value = ''
  }

  if (p.collapsed) {
    return (
      <aside className="side collapsed" aria-label="사이드바">
        <button className="icon-btn" onClick={p.onToggle} aria-label="사이드바 펼치기" title="사이드바 펼치기">›</button>
        <img src="/veriRAG_Favicon.jpg" alt="VeriRAG" className="side-logo" />
        <button className="icon-btn" onClick={p.onNew} aria-label="새 검증" title="새 검증">+</button>
      </aside>
    )
  }

  const docs = Array.isArray(p.policies) ? p.policies : []
  const counts = Object.fromEntries(SOURCES.map((s) => [s.id, docs.filter((d) => sourceOf(d) === s.id).length])) as Record<Source, number>
  // This run: conflict = CONFLICT, used = CITED / RE_SEARCHED, per source channel.
  const runStat = Object.fromEntries(SOURCES.map((s) => {
    const st = docs.filter((d) => sourceOf(d) === s.id).map((d) => p.statuses.get(d.id)?.status)
    return [s.id, { conflict: st.filter((x) => x === 'CONFLICT').length, used: st.filter((x) => x === 'CITED' || x === 'RE_SEARCHED').length }]
  })) as Record<Source, { conflict: number; used: number }>
  const visible = filter ? docs.filter((d) => sourceOf(d) === filter) : docs
  const syncing = p.sync.phase === 'indexing' || p.sync.phase === 'refreshing'
  const toggleTier = (t: AuthorityTier) => setClosed((s) => { const n = new Set(s); if (n.has(t)) n.delete(t); else n.add(t); return n })

  return (
    <aside className="side" aria-label="사이드바">
      <div className="side-top">
        <div className="side-brand">
          <img src="/veriRAG_Favicon.jpg" alt="" className="side-logo" />
          <span>VeriRAG</span>
          <button className="icon-btn" onClick={p.onToggle} aria-label="사이드바 접기" title="사이드바 접기">‹</button>
        </div>
        <button className="new-btn" onClick={p.onNew}>+ 새 검증</button>
      </div>

      <div className="side-scroll">
        <section className="sources" aria-label="데이터 소스">
          <div className="sec-head">
            <h2>데이터 소스</h2>
            <button
              className="sync-btn"
              onClick={p.onSync}
              disabled={syncing || p.mode !== 'live' || p.busy}
              title={p.mode !== 'live' ? 'Live 모드에서만 동기화할 수 있습니다' : 'POST /api/index 로 AutoRAG 인덱스를 갱신합니다'}
            >
              {syncing ? '동기화 중' : '동기화'}
            </button>
          </div>
          <SyncLine sync={p.sync} />
          <ul className="src-list">
            {SOURCES.map((s) => (
              <li key={s.id}>
                <button
                  className={`src ${filter === s.id ? 'on' : ''}`}
                  aria-pressed={filter === s.id}
                  onClick={() => setFilter((f) => (f === s.id ? null : s.id))}
                  title={filter === s.id ? '전체 문서 보기' : `${s.label} 문서만 보기`}
                >
                  <span className="src-icon" aria-hidden>{s.icon}</span>
                  <span className="src-main">
                    <span className="src-label">{s.label}</span>
                    {runStat[s.id].conflict + runStat[s.id].used > 0 ? (
                      <span className="src-sub src-run">
                        {runStat[s.id].conflict > 0 && <span className="t-conflict">충돌 {runStat[s.id].conflict}</span>}
                        {runStat[s.id].used > 0 && <span className="t-used">참조 {runStat[s.id].used}</span>}
                      </span>
                    ) : <span className="src-sub">{s.sub}</span>}
                  </span>
                  <span className="mono src-count">{counts[s.id]}</span>
                  <span className={`src-dot ${counts[s.id] ? 'live' : ''}`} aria-label={counts[s.id] ? '수집됨' : '문서 없음'} />
                </button>
              </li>
            ))}
          </ul>
          <p className="src-note">모든 문서는 <span className="mono">data/policies</span> 폴더에서 수집되며, 출처는 문서 메타데이터로 분류합니다.</p>
        </section>

        <section
          className={`library ${dragging ? 'drop' : ''}`}
          aria-label="문서함"
          onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
          onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setDragging(false) }}
          onDrop={(e) => { e.preventDefault(); setDragging(false); pick(e.dataTransfer.files) }}
        >
          <div className="sec-head">
            <h2>문서함{filter && <span className="filter-chip"> · {SOURCES.find((s) => s.id === filter)!.label}</span>}</h2>
            <span className="mono mute">{visible.length + (filter ? 0 : p.localDocs.length)}</span>
          </div>
          <button className="upload-btn" onClick={() => fileInput.current?.click()}>
            + 문서 추가 (PDF · TXT · MD)
          </button>
          {p.uploading && <p className="upload-status" role="status"><i aria-hidden />{p.uploading}</p>}
          <input ref={fileInput} type="file" accept={ACCEPT} multiple hidden onChange={(e) => pick(e.target.files)} />
          {dragging && <p className="drop-hint">여기에 놓으면 추가합니다 (PDF · TXT · MD)</p>}

          {p.policies === null && <p className="mute lib-note">불러오는 중</p>}
          {p.policies === 'error' && <p className="bad lib-note">문서 목록을 불러오지 못했습니다. 백엔드 연결을 확인하세요.</p>}

          {TIERS.map((t) => {
            const items = visible.filter((d) => d.authority_tier === t.id)
            if (filter && items.length === 0) return null
            const conflict = items.filter((d) => p.statuses.get(d.id)?.status === 'CONFLICT').length
            const cited = items.filter((d) => ['CITED', 'RE_SEARCHED'].includes(p.statuses.get(d.id)?.status ?? '')).length
            const open = !closed.has(t.id)
            return (
              <div key={t.id} className={`tier tier-${t.id}`}>
                <button className="tier-head" aria-expanded={open} onClick={() => toggleTier(t.id)}>
                  <span className="tier-caret" aria-hidden>{open ? '▾' : '▸'}</span>
                  <span className="tier-title">
                    <span>{t.title}</span>
                    <span className="tier-note">{t.note}</span>
                  </span>
                  <span className="tier-badges">
                    {conflict > 0 && <span className="tb tb-conflict">충돌 {conflict}</span>}
                    {cited > 0 && <span className="tb tb-cited">참조 {cited}</span>}
                    <span className="mono tb-count">{items.length}</span>
                  </span>
                </button>
                {open && (
                  <ul className="doc-list">
                    {items.length === 0 && <li className="mute lib-note">문서 없음</li>}
                    {items.map((d) => <DocRow key={d.id} d={d} s={p.statuses.get(d.id)} onPreview={p.onPreview} />)}
                  </ul>
                )}
              </div>
            )
          })}

          {!filter && p.localDocs.length > 0 && (
            <div className="tier">
              <p className="tier-head static">
                <span className="tier-title"><span>임시 추가 파일</span><span className="tier-note">이 브라우저에만 · 검증 미반영</span></span>
                <span className="mono tb-count">{p.localDocs.length}</span>
              </p>
              <ul className="doc-list">
                {p.localDocs.map((d) => (
                  <li key={d.id}>
                    <button className="doc" onClick={() => p.onPreview({ ...d, local: d })} title={d.title}>
                      <span className="dot dot-local" aria-hidden />
                      <span className="doc-main">
                        <span className="doc-name">{d.title}</span>
                        <span className="mono doc-code">{d.filename}</span>
                      </span>
                      <span className="doc-tag tag-local">미반영</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
      </div>

      <footer className="side-foot">
        <div className="foot-row">
          {conn(p.mode, p.health)}
          <div className="seg" role="radiogroup" aria-label="데이터 모드">
            {(['live', 'mock'] as const).map((m) => (
              <button key={m} role="radio" aria-checked={p.mode === m} className={p.mode === m ? 'on' : ''} onClick={() => p.setMode(m)} disabled={p.busy || syncing}>
                {m === 'mock' ? 'Mock' : 'Live'}
              </button>
            ))}
          </div>
        </div>
        <Engines mode={p.mode} health={p.health} />
      </footer>
    </aside>
  )
}

function DocRow({ d, s, onPreview }: { d: PolicyMeta; s?: PolicyStatus; onPreview: Props['onPreview'] }) {
  const blocked = d.authority_tier === 'INFORMAL_EMAIL_CHAT' && s?.status === 'CONFLICT'
  const tag = blocked ? '차단' : s && TAG[s.status]
  const key = blocked ? 'BLOCKED' : s?.status
  return (
    <li>
      <button className={`doc ${s && !tag ? 'dim' : ''}`} onClick={() => onPreview(d)} title={d.title}>
        <span className={`dot ${tag ? `dot-${key}` : ''}`} aria-hidden />
        <span className="doc-main">
          <span className="doc-name">{d.title}</span>
          <span className="mono doc-code">{d.id}</span>
        </span>
        {tag && <span className={`doc-tag tag-${key}`}>{tag}</span>}
      </button>
    </li>
  )
}

// Phases mirror the real calls: POST /api/index (scan + index happen server-side in one request), then GET /api/policies.
function SyncLine({ sync }: { sync: SyncState }) {
  const [, tick] = useState(0)
  useEffect(() => {
    if (sync.phase !== 'done') return
    const t = setInterval(() => tick((n) => n + 1), 30_000)
    return () => clearInterval(t)
  }, [sync.phase])
  if (sync.phase === 'idle') return null
  if (sync.phase === 'error') return <p className="sync-line bad" role="status">동기화 실패 — {sync.message}</p>
  const steps = ['소스 폴더 스캔 · AutoRAG 인덱싱', '문서 목록 갱신', '완료']
  const at = sync.phase === 'indexing' ? 0 : sync.phase === 'refreshing' ? 1 : 2
  return (
    <div className="sync" role="status">
      <div className={`sync-bar ${sync.phase === 'done' ? 'done' : 'run'}`}><i style={{ width: `${((at + (sync.phase === 'done' ? 1 : 0.5)) / 3) * 100}%` }} /></div>
      <p className="sync-line">
        {steps.map((s, i) => <span key={s} className={i < at || sync.phase === 'done' ? 'past' : i === at ? 'now' : ''}>{s}{i < 2 && ' → '}</span>)}
        {sync.phase === 'done' && <span className="mono"> ({sync.count}건 · {sync.elapsedMs.toLocaleString()} ms · {ago(sync.at)})</span>}
      </p>
    </div>
  )
}

function ago(t: number) {
  const s = Math.round((Date.now() - t) / 1000)
  if (s < 60) return '방금 전'
  if (s < 3600) return `${Math.floor(s / 60)}분 전`
  return `${Math.floor(s / 3600)}시간 전`
}

function conn(mode: Mode, health: Health | null | 'error') {
  if (mode === 'mock') return <span className="mock-flag">MOCK DATA</span>
  if (health === null) return <span className="conn"><i />CONNECTING</span>
  if (health === 'error') return <span className="conn bad"><i />OFFLINE</span>
  const ok = health.autorag.ok && health.llm.ok && health.z3.ok
  return <span className={`conn ${ok ? 'ok' : 'warn'}`}><i />{ok ? 'LIVE' : 'DEGRADED'}</span>
}

function Engines({ mode, health }: { mode: Mode; health: Health | null | 'error' }) {
  const h = mode === 'live' && health && health !== 'error' ? health : null
  const v = h?.autorag.version.trim()
  const rows: [string, string, boolean | undefined][] = [
    ['AutoRAG', v && v.toLowerCase() !== 'unknown' ? v.replace(/^autorag\s*/i, '') : '—', h?.autorag.ok],
    ['Qwen', h ? h.llm.primary_model + (h.llm.fallback_models.length ? ` +${h.llm.fallback_models.length}` : '') : '—', h?.llm.ok],
    ['Z3', h?.z3.version ?? '—', h?.z3.ok],
  ]
  return (
    <dl className="engines">
      {rows.map(([k, val, ok]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd className={`mono ${ok === false ? 'bad' : ''}`} title={val}>{val}</dd>
        </div>
      ))}
    </dl>
  )
}

export const isPdf = (f: File) => /\.pdf$/i.test(f.name)

export async function readLocalDoc(file: File, n: number): Promise<LocalDoc | string> {
  if (!/\.(pdf|md|txt)$/i.test(file.name)) return `${file.name}: PDF · TXT · MD 파일만 추가할 수 있습니다.`
  if (isPdf(file)) {
    if (file.size > MAX_PDF_BYTES) return `${file.name}: PDF는 20MB 이하만 추가할 수 있습니다.`
    return { id: `LOCAL-${n}`, filename: file.name, title: file.name.replace(/\.pdf$/i, ''), text: '', pdfUrl: URL.createObjectURL(file) }
  }
  if (file.size > MAX_TEXT_BYTES) return `${file.name}: TXT · MD는 1MB 이하만 추가할 수 있습니다.`
  const text = await file.text()
  const h1 = text.match(/^#\s+(.+)$/m)?.[1].trim()
  return { id: `LOCAL-${n}`, filename: file.name, title: h1 || file.name.replace(/\.(md|txt)$/i, ''), text }
}

/* ---------- 16px line icons ---------- */
function Svg({ children }: { children: ReactNode }) {
  return <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round">{children}</svg>
}
function IconFolder() { return <Svg><path d="M1.5 4.5v8h13v-6.5H7.5L6 4.5z" /><path d="M1.5 4.5V3h4l1 1.5" /></Svg> }
function IconNote() { return <Svg><path d="M8 1.5l5 3v7l-5 3-5-3v-7z" /><path d="M8 1.5v13M3 4.5l10 7M13 4.5l-10 7" opacity=".45" /></Svg> }
function IconMail() { return <Svg><rect x="1.5" y="3.5" width="13" height="9" rx="1" /><path d="M2 4l6 5 6-5" /></Svg> }
function IconChat() { return <Svg><path d="M2 3.5h12v7H6.5L3.5 13v-2.5H2z" /></Svg> }
