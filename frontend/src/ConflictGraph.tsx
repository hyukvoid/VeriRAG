import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { PolicyMeta, PolicyStatus, VerifyResponse } from './types'
import { sum } from './format'

export type FocusTarget = 'request' | 'z3' | string // string = doc_id

interface GNode {
  key: FocusTarget
  title: string
  sub: string
  tag?: string
  tone: 'conflict' | 'cited' | 'neutral'
  expired?: boolean
}

const TAG: Partial<Record<PolicyStatus['status'], string>> = { CONFLICT: '충돌', CITED: '인용', RE_SEARCHED: '재검색' }
const RELEVANT = new Set(['CONFLICT', 'CITED', 'RE_SEARCHED'])

// Tier fallback when /api/policies is unavailable: informal channels use MSG-/OBS- ids.
const tierOf = (id: string, meta?: PolicyMeta) => meta?.authority_tier ?? (/^(MSG|OBS)-/i.test(id) ? 'INFORMAL_EMAIL_CHAT' : 'OFFICIAL_POLICY')

export function buildGraph(r: VerifyResponse, policies: PolicyMeta[] | null, query: string) {
  const meta = new Map((policies ?? []).map((p) => [p.id, p]))
  const coreDocs = new Set(r.z3_analysis.unsat_core.map((c) => c.doc_id))
  // Expiry: manifest effective_to (if the API ever sends it) or extracted rule valid_until, compared with as_of_date.
  const validUntil = new Map<string, string>()
  for (const c of r.execution_logs.llm_calls) for (const x of c.extracted_ir as { kind?: string; doc_id?: string; valid_until?: string | null }[]) {
    if (x.kind === 'rule' && x.doc_id && x.valid_until) validUntil.set(x.doc_id, x.valid_until)
  }
  const left: GNode[] = [{
    key: 'request', title: '사용자 요청', sub: query, tone: r.z3_analysis.status === 'UNSAT' ? 'conflict' : 'cited',
  }]
  const right: GNode[] = []
  for (const s of r.policy_statuses) {
    if (!RELEVANT.has(s.status) && !coreDocs.has(s.doc_id)) continue
    const m = meta.get(s.doc_id)
    const tier = tierOf(s.doc_id, m)
    const conflict = s.status === 'CONFLICT' || coreDocs.has(s.doc_id)
    const informal = tier === 'INFORMAL_EMAIL_CHAT'
    const node: GNode = {
      key: s.doc_id,
      title: m?.title ?? s.doc_id,
      sub: s.doc_id,
      tag: informal && conflict ? '차단' : TAG[s.status] ?? (conflict ? '충돌' : undefined),
      tone: conflict ? 'conflict' : 'cited',
      expired: [m?.effective_to, validUntil.get(s.doc_id)].some((d) => !!d && d < r.as_of_date),
    }
    if (informal) left.push(node)
    else right.push(node)
  }
  return { left, right }
}

const NODE_H = 44
const GAP = 8
const PAD = 8
const Z_W = 172
const Z_H = 70

export function ConflictGraph({ result, policies, query, focus, onFocus }: {
  result: VerifyResponse
  policies: PolicyMeta[] | null
  query: string
  focus: FocusTarget
  onFocus: (t: FocusTarget) => void
}) {
  const wrap = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(0)
  useLayoutEffect(() => {
    const el = wrap.current
    if (!el) return
    setW(el.clientWidth)
    const ro = new ResizeObserver(([e]) => setW(Math.floor(e.contentRect.width)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const { left, right } = buildGraph(result, policies, query)
  const z = result.z3_analysis
  const z3ms = sum(result.execution_logs.z3_trace.map((t) => t.elapsed_ms))

  // Layout from measured width: columns shrink, never overflow.
  const nodeW = Math.max(130, Math.min(280, (w - Z_W - 80) / 2))
  const rows = Math.max(left.length, right.length, 1)
  const colH = (n: number) => n * NODE_H + (n - 1) * GAP
  const H = Math.max(colH(rows), Z_H) + PAD * 2
  const yAt = (n: number, i: number) => (H - colH(n)) / 2 + i * (NODE_H + GAP)
  const zx = (w - Z_W) / 2
  const zy = (H - Z_H) / 2
  const rx = w - nodeW

  const curve = (x1: number, y1: number, x2: number, y2: number) => {
    const dx = (x2 - x1) / 2
    return `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`
  }

  return (
    <div className="graph" ref={wrap} style={{ height: H }} aria-label="충돌 구조 다이어그램">
      {w > 0 && (
        <>
          <svg className="graph-edges" width={w} height={H} viewBox={`0 0 ${w} ${H}`} aria-hidden>
            <defs>
              {(['conflict', 'cited'] as const).map((t) => (
                <marker key={t} id={`arrow-${t}`} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                  <path d="M0,0 L8,4 L0,8 z" className={`arrow-${t}`} />
                </marker>
              ))}
            </defs>
            {left.map((n, i) => (
              <path key={`l-${n.key}`} className={`edge edge-${n.tone} ${focus === n.key ? 'on' : ''}`} markerEnd={`url(#arrow-${n.tone})`}
                d={curve(nodeW, yAt(left.length, i) + NODE_H / 2, zx - 2, zy + Z_H / 2)} />
            ))}
            {right.map((n, i) => (
              <path key={`r-${n.key}`} className={`edge edge-${n.tone} ${focus === n.key ? 'on' : ''}`}
                markerEnd={`url(#arrow-${n.tone})`}
                d={curve(rx, yAt(right.length, i) + NODE_H / 2, zx + Z_W + 2, zy + Z_H / 2)} />
            ))}
          </svg>

          {left.map((n, i) => (
            <Node key={n.key} n={n} x={0} y={yAt(left.length, i)} width={nodeW} focus={focus} onFocus={onFocus} />
          ))}
          <button
            className={`gnode gz z-${z.status} ${focus === 'z3' ? 'on' : ''}`}
            style={{ left: zx, top: zy, width: Z_W, height: Z_H }}
            onClick={() => onFocus('z3')}
          >
            <span className="gz-title">Z3 검증 엔진</span>
            <span className="mono gz-status">{z.status}</span>
            <span className="mono gz-meta">{z3ms.toLocaleString()} ms · core {z.unsat_core.length}</span>
          </button>
          {right.map((n, i) => (
            <Node key={n.key} n={n} x={rx} y={yAt(right.length, i)} width={nodeW} focus={focus} onFocus={onFocus} />
          ))}
          {right.length === 0 && <p className="graph-empty" style={{ left: rx, top: H / 2 - 10, width: nodeW }}>관련 공식 문서 없음</p>}
        </>
      )}
    </div>
  )
}

function Node({ n, x, y, width, focus, onFocus }: { n: GNode; x: number; y: number; width: number; focus: FocusTarget; onFocus: (t: FocusTarget) => void }) {
  return (
    <button
      className={`gnode g-${n.tone} ${n.key === 'request' ? 'g-request' : ''} ${focus === n.key ? 'on' : ''}`}
      style={{ left: x, top: y, width, height: NODE_H }}
      onClick={() => onFocus(n.key)}
      title={n.key === 'request' ? n.sub : n.title}
    >
      <span className="gn-title">{n.title}</span>
      <span className="gn-sub">
        <span className="mono">{n.sub}</span>
        {n.expired && <span className="gn-expired">만료</span>}
        {n.tag && <span className={`gn-tag t-${n.tone}`}>{n.tag}</span>}
      </span>
    </button>
  )
}

export function GraphLegend() {
  return (
    <p className="graph-legend">
      <span><svg width="28" height="8" aria-hidden><path d="M1,4 H27" className="edge edge-cited" /></svg>정상 인용</span>
      <span><svg width="28" height="8" aria-hidden><path d="M1,4 H27" className="edge edge-conflict" /></svg>충돌·차단</span>
      <span className="mute">노드를 누르면 오른쪽에서 근거를 보여줍니다</span>
    </p>
  )
}

/* ---------- inspector: evidence for the focused node ---------- */

export function Inspector({ result, policies, query, focus, onFocus }: {
  result: VerifyResponse
  policies: PolicyMeta[] | null
  query: string
  focus: FocusTarget
  onFocus: (t: FocusTarget) => void
}) {
  const box = useRef<HTMLDivElement>(null)
  const { left, right } = buildGraph(result, policies, query)
  const docs = [...left.slice(1), ...right]
  const statusOf = new Map(result.policy_statuses.map((s) => [s.doc_id, s]))
  const z = result.z3_analysis

  useEffect(() => {
    const b = box.current
    const el = b?.querySelector<HTMLElement>(`[data-focus="${CSS.escape(focus)}"]`)
    if (!el || !b) return
    b.scrollTop += el.getBoundingClientRect().top - b.getBoundingClientRect().top - 8
    // Stacked layout (narrow screens): the inspector sits below the graph, so bring it on screen too.
    const r = b.getBoundingClientRect()
    // Instant: a smooth scroll here was intermittently cancelled by the nested scroll above.
    if (r.top < 0 || r.bottom > innerHeight) b.scrollIntoView({ block: 'nearest' })
  }, [focus])

  return (
    <div className="inspector" ref={box} aria-label="근거 인스펙터">
      <section data-focus="request" className={`ins ${focus === 'request' ? 'on' : ''}`} onClick={() => onFocus('request')}>
        <h4>사용자 요청</h4>
        <p className="ins-quote">{query}</p>
      </section>
      <section data-focus="z3" className={`ins ${focus === 'z3' ? 'on' : ''}`} onClick={() => onFocus('z3')}>
        <h4>Z3 검증 <span className={`mono tone-${z.status}`}>{z.status}</span></h4>
        {z.unsat_core.length === 0 ? <p className="mute">충돌 조항 없음</p> : (
          <ol className="ins-core">
            {z.unsat_core.map((c, i) => (
              <li key={`${c.tracking_id}-${i}`}><span className="mono">{c.doc_id} {c.clause}</span><span className="mono ins-c">{c.constraint}</span></li>
            ))}
          </ol>
        )}
      </section>
      {docs.map((d) => {
        const cards = result.evidence_cards.filter((c) => c.doc_id === d.key)
        const core = z.unsat_core.filter((c) => c.doc_id === d.key)
        return (
          <section key={d.key} data-focus={d.key} className={`ins ins-${d.tone} ${focus === d.key ? 'on' : ''}`} onClick={() => onFocus(d.key)}>
            <h4><span className="mono">{d.key}</span>{d.tag && <span className={`gn-tag t-${d.tone}`}>{d.tag}</span>}</h4>
            <p className="ins-title">{d.title}</p>
            {statusOf.get(d.key)?.reason && <p className="ins-reason">{statusOf.get(d.key)!.reason}</p>}
            {cards.map((c, i) => (
              <blockquote key={`${c.evidence_id}-${i}`} className="ins-quote"><span className="mono ins-clause">{c.clause}</span>{c.excerpt}</blockquote>
            ))}
            {core.map((c, i) => <p key={`${c.tracking_id}-${i}`} className="mono ins-c">{c.constraint}</p>)}
            {cards.length === 0 && core.length === 0 && <p className="mute">이 문서의 인용 문장은 응답에 없습니다.</p>}
          </section>
        )
      })}
    </div>
  )
}
