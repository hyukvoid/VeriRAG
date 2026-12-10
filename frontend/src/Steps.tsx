import { useState, type ReactNode } from 'react'
import { ConflictGraph, GraphLegend, Inspector, type FocusTarget } from './ConflictGraph'
import { ConstraintBar } from './ConstraintBar'
import type { Mode, PolicyMeta, PolicyStatusKind, VerifyResponse } from './types'
import { formatKrw, formatRange, sum } from './format'

function StepHead({ n, title, meta }: { n: number; title: string; meta?: ReactNode }) {
  return (
    <header className="step-head">
      <h2><span className="mono">{String(n).padStart(2, '0')}</span>{title}</h2>
      {meta && <p className="mono mute">{meta}</p>}
    </header>
  )
}

export function Waiting({ elapsed }: { elapsed: string }) {
  // Single synchronous request: the client cannot know which stage is running, so no per-stage progress is faked.
  return (
    <div className="waiting">
      <p>AutoRAG 검색 → Qwen IR 추출 → Z3 수학 검증을 서버에서 실행하고 있습니다.</p>
      <p className="mono mute">{elapsed}s 경과</p>
    </div>
  )
}

/* ---------------- Step 1 — AutoRAG ---------------- */

const STATUS_KO: Record<PolicyStatusKind, string> = {
  CONFLICT: '충돌',
  CITED: '채택',
  RE_SEARCHED: '재검색',
  FILTERED_NOISE: '노이즈 제외',
  UNUSED: '미사용',
}
const TIER_KO = { OFFICIAL_POLICY: '공식 규정', FORMAL_WAIVER: '공식 예외', INFORMAL_EMAIL_CHAT: '비공식' } as const

export function Step1({ policies, result, version }: { policies: PolicyMeta[] | 'error' | null; result: VerifyResponse | null; version: string | null }) {
  const statuses = new Map((result?.policy_statuses ?? []).map((s) => [s.doc_id, s]))
  const docs: { id: string; title: string; tier?: PolicyMeta['authority_tier'] }[] = Array.isArray(policies)
    ? policies.map((p) => ({ id: p.id, title: p.title, tier: p.authority_tier }))
    : (result?.policy_statuses ?? []).map((s) => ({ id: s.doc_id, title: '' }))
  const steps = result?.execution_logs.autorag_steps ?? []

  return (
    <>
      <StepHead
        n={1}
        title={`AutoRAG${version ? ` ${version}` : ''} 검색`}
        meta={result ? `${steps.length} round · ${sum(steps.map((s) => s.elapsed_ms)).toLocaleString()} ms · top_k ${steps[0]?.top_k ?? '—'}` : '검증을 실행하면 문서별 검색·검증 상태가 표시됩니다.'}
      />
      <div className={result ? 'cols cols-1' : ''}>
        <section>
          <h3 className="sub">규정 문서 {docs.length || ''}</h3>
          {policies === 'error' && !result && <p className="bad">GET /api/policies 실패 — 백엔드 연결을 확인하세요.</p>}
          {policies === null && !result && <p className="mute">목록 불러오는 중</p>}
          <table className="docs">
            <tbody>
              {docs.map((d, i) => {
                const s = statuses.get(d.id)
                const blocked = d.tier === 'INFORMAL_EMAIL_CHAT' && s?.status === 'CONFLICT'
                const dim = s && (s.status === 'FILTERED_NOISE' || s.status === 'UNUSED')
                return (
                  <tr key={d.id} className={`${dim ? 'dim' : ''} ${s ? `row-${blocked ? 'BLOCKED' : s.status}` : ''}`}>
                    <td className="mono mute">{String(i + 1).padStart(2, '0')}</td>
                    <td>
                      <span className="mono doc-id">{d.id}</span>
                      {d.tier && <span className={`tier ${d.tier === 'INFORMAL_EMAIL_CHAT' ? 'informal' : ''}`}>{TIER_KO[d.tier]}</span>}
                      {d.title && <span className="doc-title">{d.title}</span>}
                      {s && <span className="doc-reason">{s.reason}</span>}
                    </td>
                    <td className="doc-status">
                      {s && (
                        <>
                          <span className={`st st-${blocked ? 'BLOCKED' : s.status}`}>
                            {blocked ? '비공식 차단' : STATUS_KO[s.status]}
                            {s.status === 'RE_SEARCHED' && s.retrieval_round !== null && ` R${s.retrieval_round}`}
                          </span>
                          <span className="mono mute st-code">{s.status}</span>
                        </>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </section>

        {result && (
          <section>
            <h3 className="sub">실행 기록</h3>
            {steps.map((s, si) => (
              <div key={`${s.round}-${si}`} className="round">
                <p className="round-head">
                  <span className="mono">R{s.round}</span> {s.trigger === 'initial' ? '초기 검색' : s.trigger === 'unsat_core_conflict' ? 'UNSAT core 기반 재검색' : '근거 보강 검색'}
                  <span className="mono mute"> · {s.elapsed_ms} ms</span>
                </p>
                <Code text={s.command} terminal />
                <p className="mono mute round-q">query: {s.query}</p>
                <table className="tbl">
                  <thead><tr><th>doc_id</th><th>section</th><th>evidence_id</th><th className="num">score</th></tr></thead>
                  <tbody>
                    {s.hits.map((h, hi) => (
                      <tr key={`${h.evidence_id}-${hi}`}>
                        <td className="mono">{h.doc_id}</td>
                        <td>{h.section}</td>
                        <td className="mono mute">{h.evidence_id}</td>
                        <td className="mono num">{h.score === null ? '—' : h.score.toFixed(4)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
          </section>
        )}
      </div>
    </>
  )
}

/* ---------------- Step 2 — Qwen IR ---------------- */

const PURPOSE_KO = { request_parsing: '요청 파싱', rule_extraction: '규칙 추출', baseline_answer: '일반 LLM 답변' } as const

export function Step2({ result, query }: { result: VerifyResponse; query: string }) {
  const calls = result.execution_logs.llm_calls
  return (
    <>
      <StepHead n={2} title="Qwen IR 추출" meta={`${calls.length} call · llm_ms ${sum(calls.map((c) => c.latency_ms)).toLocaleString()}`} />
      <div className="cols">
        <section>
          <h3 className="sub">입력 질의</h3>
          <p className="prose quote">{query}</p>
          <h3 className="sub">핵심 발췌 원문 {result.evidence_cards.length}</h3>
          <ul className="excerpts">
            {result.evidence_cards.map((c, ci) => (
              <li key={`${c.evidence_id}-${ci}`} className={`ex tag-${c.highlight_tag}`}>
                <p className="mono ex-ref">{c.doc_id} · {c.clause}<span className="ex-tag">{c.highlight_tag}</span></p>
                <blockquote className="prose">{c.excerpt}</blockquote>
              </li>
            ))}
          </ul>
        </section>
        <section>
          <h3 className="sub">추출된 정규화 IR</h3>
          {calls.map((c, i) => (
            <div key={i} className="call">
              <dl className="mono call-meta">
                <div><dt>purpose</dt><dd>{PURPOSE_KO[c.purpose]} <span className="mute">({c.purpose})</span></dd></div>
                <div><dt>model</dt><dd>{c.used_model}{c.fallback_triggered && <span className="mock-flag">FALLBACK</span>}</dd></div>
                <div><dt>llm_ms</dt><dd>{c.latency_ms.toLocaleString()}</dd></div>
                <div><dt>tokens</dt><dd>{c.input_tokens ?? '—'} in / {c.output_tokens ?? '—'} out</dd></div>
              </dl>
              <Code text={JSON.stringify(c.extracted_ir, null, 2)} />
            </div>
          ))}
        </section>
      </div>
    </>
  )
}

/* ---------------- Step 3 — Z3 ---------------- */

export function Step3({ result }: { result: VerifyResponse }) {
  const z = result.z3_analysis
  const trace = result.execution_logs.z3_trace
  return (
    <>
      <StepHead
        n={3}
        title="Z3 수학 검증"
        meta={<>z3_ms {sum(trace.map((t) => t.elapsed_ms)).toLocaleString()} · request_compatibility <span className={`tone-${z.status}`}>{z.status}</span> · {[...new Set(trace.map((t) => t.backend))].join(', ')}</>}
      />
      <div className="cols">
        <section>
          <h3 className="sub">{z.unsat_core.length ? `충돌 원인 — UNSAT Core ${z.unsat_core.length}` : '충돌 원인'}</h3>
          {z.unsat_core.length === 0 ? (
            <p className="tone-SAT">충돌 없음 — 검사된 조항이 모두 양립합니다 ({z.status}).</p>
          ) : (
            <ol className="core">
              {z.unsat_core.map((c, i) => (
                <li key={`${c.tracking_id}-${i}`}>
                  <span className="mono mute core-n">{i + 1}</span>
                  <div>
                    <p className="core-ref"><span className="mono">{c.doc_id}</span> {c.clause}</p>
                    <p className="mono core-c">{c.constraint}</p>
                    <p className="mono mute core-id">{c.tracking_id}</p>
                  </div>
                </li>
              ))}
            </ol>
          )}
          {z.branches.length > 0 && (
            <>
              <h3 className="sub">미확인 사실 분기</h3>
              <ul className="branches">
                {z.branches.map((b, i) => (
                  <li key={i} className="mono">
                    {Object.entries(b.assumption).map(([k, v]) => `${k} = ${String(v).toUpperCase()}`).join(', ')}
                    <span className={`tone-${b.status}`}> → {b.status}</span>
                    {b.feasible_retention_range && ` · ${formatRange(b.feasible_retention_range)}`}
                    {b.budget_krw !== null && ` · ${formatKrw(b.budget_krw)}`}
                  </li>
                ))}
              </ul>
            </>
          )}
          <h3 className="sub">단계별 검사</h3>
          <table className="tbl">
            <thead><tr><th>stage</th><th>branch</th><th>status</th><th className="num">ms</th></tr></thead>
            <tbody>
              {trace.map((t, i) => (
                <tr key={i}>
                  <td className="mono">{t.stage}</td>
                  <td className="mono mute">{t.branch_id}</td>
                  <td className={`mono tone-${t.status}`}>{t.status}</td>
                  <td className="mono num">{t.elapsed_ms}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <section>
          <h3 className="sub">SMT-LIB2</h3>
          {z.smt2 ? <Code text={z.smt2} tall /> : <p className="mute">응답에 z3_analysis.smt2가 없습니다.</p>}
        </section>
      </div>
    </>
  )
}

/* ---------------- Step 4 — Verdict ---------------- */

const TONE = { REJECTED: 'REJECTED', CONDITIONAL_APPROVAL: 'CONDITIONAL_APPROVAL', APPROVED: 'APPROVED' } as const

export function Step4({ result: r, mode, query, onRerun, policies }: { result: VerifyResponse; mode: Mode; query: string; onRerun: (q: string) => void; policies: PolicyMeta[] | null }) {
  const [focus, setFocus] = useState<FocusTarget>('z3')
  const z = r.z3_analysis
  const cf = z.counterfactual
  const repair = r.execution_logs.z3_trace.find((t) => t.stage === 'repair')
  const b = r.baseline_llm
  // The user's own edit, offered as one click: only when the server's alternative is a commitment change and the query states 월간.
  const annualQuery = cf.available && cf.suggested_change?.includes('is_annual_commitment') && query.includes('월간')
    ? (query.includes('월간 단기 약정') ? query.replace('월간 단기 약정', '연간 약정') : query.replace('월간', '연간'))
    : null

  const save = () => {
    const report = {
      report_type: 'verirag_audit_report',
      exported_at: new Date().toISOString(),
      run_id: r.run_id,
      run_mode: r.run_mode,
      as_of_date: r.as_of_date,
      query,
      verdict: r.verdict,
      ssot_verdict: r.ssot_verdict,
      verdict_label: r.verdict_label,
      summary: r.summary,
      scope_notice: r.scope_notice,
      cited_clauses: r.evidence_cards.map(({ doc_id, clause, excerpt, highlight_tag, evidence_id }) => ({ doc_id, clause, excerpt, highlight_tag, evidence_id })),
      z3_status: z.status,
      unsat_core: z.unsat_core,
      smt2: z.smt2 ?? null,
    }
    const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' }))
    const a = Object.assign(document.createElement('a'), { href: url, download: `verirag-audit-${r.run_id}.json` })
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <>
      <section className={`verdict v-${TONE[r.verdict]}`}>
        <div className="v-top">
          <p className="mono v-code">{r.verdict} · Z3 {z.status} · SSOT {r.ssot_verdict}</p>
          {mode === 'mock' && <span className="mock-flag">MOCK</span>}
        </div>
        <h1>
          {r.ssot_verdict === 'INDETERMINATE' && <span className="v-hold">판단 보류 </span>}
          {r.verdict_label}
        </h1>
        <p className="prose v-summary">{r.summary}</p>
        <div className="v-foot">
          <p className="v-scope">{r.scope_notice}</p>
          <button className="btn-sec" onClick={save}>감사 리포트 저장 (.json)</button>
        </div>
      </section>

      <section className="arch" aria-label="충돌 구조">
        <div className="arch-graph">
          <h3 className="sub">충돌 구조</h3>
          <ConflictGraph result={r} policies={policies} query={query} focus={focus} onFocus={setFocus} />
          <GraphLegend />
        </div>
        <div className="arch-ins">
          <h3 className="sub">근거 인스펙터</h3>
          <Inspector result={r} policies={policies} query={query} focus={focus} onFocus={setFocus} />
        </div>
      </section>

      <ConstraintBar result={r} />

      <div className="cols">
        <section>
          <h3 className="sub">현재 요청</h3>
          <dl className="kv">
            <div><dt>Z3</dt><dd className={`mono tone-${z.status}`}>{z.status}</dd></div>
            <div><dt>허용 보관 구간</dt><dd className="mono big">{formatRange(z.feasible_retention_range)}</dd></div>
            {!cf.available && cf.calculated_budget_krw !== null && (
              <div><dt>실질 월 예산</dt><dd className="mono big">{formatKrw(cf.calculated_budget_krw)}</dd></div>
            )}
            <div><dt>근거</dt><dd className="mono">UNSAT core {z.unsat_core.length} · 검색 {new Set(r.execution_logs.autorag_steps.map((s) => s.round)).size} round</dd></div>
          </dl>
          {!cf.available && <p className="prose mute">{cf.explanation}</p>}
        </section>
        <section>
          <h3 className="sub">반사실 대안</h3>
          {cf.available ? (
            <>
              <dl className="kv">
                <div><dt>변경</dt><dd className="mono">{cf.suggested_change}</dd></div>
                {repair && <div><dt>Z3</dt><dd className={`mono tone-${repair.status}`}>{repair.status}</dd></div>}
                {cf.calculated_budget_krw !== null && <div><dt>실질 월 예산</dt><dd className="mono big tone-alt">{formatKrw(cf.calculated_budget_krw)}</dd></div>}
              </dl>
              <p className="prose">{cf.explanation}</p>
              <p className="caption">대안은 현재 판정을 바꾸지 않습니다.</p>
              {annualQuery && (
                <button className="btn-pri rerun" onClick={() => onRerun(annualQuery)}>요청을 ‘월간’ → ‘연간’으로 수정해 재실행</button>
              )}
            </>
          ) : (
            <p className="mute">필요한 대안이 없습니다.</p>
          )}
        </section>
      </div>

      <div className="cols">
        <section>
          <h3 className="sub">일반 Qwen <span className="mono mute">plain_llm_rag</span></h3>
          {b ? (
            <>
              <p className="c-verdict">{b.verdict_label}</p>
              <blockquote className="prose quote">{b.answer}</blockquote>
              {b.hallucination_note ? (
                <div className="halluc"><strong>오류 탐지</strong><p className="prose">{b.hallucination_note}</p></div>
              ) : (
                <p className="mute">오류 없음</p>
              )}
              <p className="mono mute">{b.used_model} · {b.latency_ms.toLocaleString()} ms</p>
            </>
          ) : (
            <p className="mute">일반 LLM 비교 미포함</p>
          )}
        </section>
        <section>
          <h3 className="sub">VeriRAG <span className="mono mute">AutoRAG + Z3</span></h3>
          <p className={`c-verdict tone-${r.verdict}`}>{r.verdict_label}</p>
          <p className="prose">{r.summary}</p>
        </section>
      </div>
    </>
  )
}

export function Code({ text, terminal, tall }: { text: string; terminal?: boolean; tall?: boolean }) {
  const [copied, setCopied] = useState(false)
  const copy = () => navigator.clipboard.writeText(text).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1200) })
  return (
    <div className={`code ${terminal ? 'term' : ''} ${tall ? 'tall' : ''}`}>
      <button className="copy" onClick={copy}>{copied ? '복사됨' : '복사'}</button>
      <pre>{terminal ? `$ ${text}` : text}</pre>
    </div>
  )
}
