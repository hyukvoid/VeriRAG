import { useState } from 'react'
import type { VerifyResponse } from './types'
import { formatKrw, formatRange } from './format'

export function saveReport(r: VerifyResponse, query: string) {
  const z = r.z3_analysis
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
    baseline_llm: r.baseline_llm,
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

// Top-of-result comparison: plain LLM (Qwen alone) vs VeriRAG. Always visible on every step,
// with explicit states so the baseline never silently disappears.
export function Summary({ result: r, loading, elapsed, baselineRequested, query, onEdit, onSave }: {
  result: VerifyResponse | null
  loading: boolean
  elapsed: string
  baselineRequested: boolean
  query: string
  onEdit: () => void
  onSave: () => void
}) {
  const [open, setOpen] = useState(false)
  const b = r?.baseline_llm ?? null
  const failed = b?.verdict_label === '호출 실패' // backend fallback when the baseline call raises
  const z = r?.z3_analysis
  const cf = z?.counterfactual

  return (
    <section className="summary" aria-label="판정 요약">
      <div className="sum-q">
        <p title={query}>{query}</p>
        <button className="btn-ghost" onClick={onEdit} disabled={loading}>질의 수정</button>
      </div>

      <div className="sum-grid">
        <div className="sum-col">
          <p className="sum-who">일반 LLM <span className="mute">Qwen 단독 · Z3 없음</span></p>
          {loading ? (
            <p className="sum-wait mono">응답 대기 · {elapsed}s</p>
          ) : !baselineRequested ? (
            <p className="sum-note">비교가 꺼져 있습니다. 입력창의 ‘일반 LLM 답변과 비교’를 켜고 다시 실행하세요.</p>
          ) : !b ? (
            <p className="sum-note bad">응답에 일반 LLM 결과(baseline_llm)가 없습니다. 다시 실행해 주세요.</p>
          ) : failed ? (
            <>
              <p className="sum-verdict bad">일반 LLM 호출 실패</p>
              <p className="sum-note">{b.answer}</p>
            </>
          ) : (
            <>
              <p className="sum-verdict">{b.verdict_label}</p>
              {b.hallucination_note
                ? <p className="sum-flag bad">오류 탐지 — {b.hallucination_note}</p>
                : <p className="sum-flag ok">VeriRAG 검증과 모순 없음</p>}
              <p className="mono mute sum-meta">{b.used_model} · {b.latency_ms.toLocaleString()} ms</p>
            </>
          )}
        </div>

        <div className="sum-col">
          <p className="sum-who">VeriRAG <span className="mute">AutoRAG + Qwen + Z3</span></p>
          {loading || !r || !z || !cf ? (
            <p className="sum-wait mono">응답 대기 · {elapsed}s</p>
          ) : (
            <>
              <p className={`sum-verdict tone-${r.verdict}`}>
                {r.ssot_verdict === 'INDETERMINATE' && '판단 보류 · '}{r.verdict_label}
              </p>
              <dl className="sum-facts">
                <div><dt>Z3</dt><dd className={`mono tone-${z.status}`}>{z.status}</dd></div>
                <div><dt>허용 구간</dt><dd className="mono">{formatRange(z.feasible_retention_range)}</dd></div>
                {cf.calculated_budget_krw !== null && (
                  <div><dt>{cf.available ? '대안 월 예산' : '실질 월 예산'}</dt><dd className="mono">{formatKrw(cf.calculated_budget_krw)}</dd></div>
                )}
                <div><dt>충돌 조항</dt><dd className="mono">{z.unsat_core.length}</dd></div>
              </dl>
            </>
          )}
        </div>
      </div>

      {r && (
        <div className="sum-actions">
          {b && !failed && (
            <button className="link-btn" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
              {open ? '일반 LLM 원문 접기' : '일반 LLM 원문 보기'}
            </button>
          )}
          <button className="link-btn" onClick={onSave}>감사 리포트 저장 (.json)</button>
        </div>
      )}
      {open && b && <blockquote className="sum-answer">{b.answer}</blockquote>}
    </section>
  )
}
