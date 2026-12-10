import type { Range, VerifyResponse } from './types'
import { formatKrw } from './format'

type IrVar = { kind?: string; name?: string; symbol?: string; value?: unknown; role?: string }

// Reads only server values (no client-side recomputation). IR variables carry a generic `role`.
function irVars(r: VerifyResponse): IrVar[] {
  return r.execution_logs.llm_calls.flatMap((c) => c.extracted_ir as IrVar[])
}
function numFromIr(r: VerifyResponse, role: string): { name: string; value: number } | null {
  const v = irVars(r).find((x) => x.kind === 'variable' && x.role === role && typeof x.value === 'number')
  return v ? { name: v.name ?? role, value: v.value as number } : null
}
// suggested_change is server text limited to mutable variables (API_CONTRACT §4.3), e.g. "retention_days = 90 유지".
function numFromChange(change: string | null, name: string): number | null {
  const m = change?.match(new RegExp(`${name}\\s*(?:=|→)\\s*(\\d+)`))
  return m ? Number(m[1]) : null
}

function niceMax(v: number) {
  const p = 10 ** Math.floor(Math.log10(v))
  return [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].map((m) => m * p).find((x) => x >= v) ?? v
}

interface Marker { value: number; label: string; kind: 'current' | 'alt' }
interface Band { range: Range; label: string; kind: 'allowed' | 'branch' }

function Gauge({ title, unit, fmt, bands, markers, emptyNote }: {
  title: string
  unit: string
  fmt: (n: number) => string
  bands: Band[]
  markers: Marker[]
  emptyNote?: string
}) {
  const values = [...bands.flatMap((b) => [b.range.min, b.range.max]), ...markers.map((m) => m.value)]
  const hi = niceMax(Math.max(...values) * 1.15 || 1)
  const pct = (n: number) => `${Math.min(100, Math.max(0, (n / hi) * 100))}%`
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => t * hi)
  return (
    <div className="gauge">
      <div className="gauge-head">
        <h4>{title}</h4>
        <span className="mono mute">{unit}</span>
        <ul className="gauge-legend">
        {bands.map((b, i) => <li key={i}><i className={`g-key g-${b.kind}`} />{b.label} <span className="mono">{fmt(b.range.min)}{b.range.max !== b.range.min && ` – ${fmt(b.range.max)}`}</span></li>)}
        {markers.map((m, i) => <li key={`m${i}`}><i className={`g-key g-${m.kind}`} />{m.label} <span className="mono">{fmt(m.value)}</span></li>)}
        </ul>
      </div>
      <div className="gauge-track" role="img" aria-label={`${title}: ${[...bands.map((b) => `${b.label} ${fmt(b.range.min)}–${fmt(b.range.max)}`), ...markers.map((m) => `${m.label} ${fmt(m.value)}`)].join(', ')}`}>
        {bands.map((b, i) => (
          <span key={i} className={`g-band g-${b.kind}`} style={{ left: pct(b.range.min), width: `max(3px, calc(${pct(b.range.max)} - ${pct(b.range.min)}))` }} />
        ))}
        {markers.map((m, i) => (
          <span key={i} className={`g-marker g-${m.kind}`} style={{ left: pct(m.value) }}>
            <span className="mono g-mlabel">{m.label} {fmt(m.value)}</span>
          </span>
        ))}
        {emptyNote && <span className="g-empty">{emptyNote}</span>}
      </div>
      <div className="gauge-axis mono">{ticks.map((t, i) => <span key={i} style={{ left: pct(t) }}>{fmt(Math.round(t))}</span>)}</div>
    </div>
  )
}

// Technical assumption names stay in the tooltip; the label says what it means.
const assumptionText = (_a: Record<string, boolean>) => '확인 필요한 조건 충족 시'

export function ConstraintBar({ result: r }: { result: VerifyResponse }) {
  const z = r.z3_analysis
  const cf = z.counterfactual
  const limit = numFromIr(r, 'primary_limit')
  const limitName = limit?.name ?? 'retention_days'
  const altDays = cf.available ? numFromChange(cf.suggested_change, limitName) : null

  const dayBands: Band[] = []
  if (z.feasible_retention_range) dayBands.push({ range: z.feasible_retention_range, label: '허용 구간', kind: 'allowed' })
  for (const b of z.branches) if (b.status === 'SAT' && b.feasible_retention_range) dayBands.push({ range: b.feasible_retention_range, label: `조건부 (${assumptionText(b.assumption)})`, kind: 'branch' })
  const dayMarkers: Marker[] = []
  if (limit) dayMarkers.push({ value: limit.value, label: '현재 요청', kind: 'current' })
  if (altDays !== null && altDays !== limit?.value) dayMarkers.push({ value: altDays, label: '수정안', kind: 'alt' })

  const costNow = numFromIr(r, 'primary_cost')?.value ?? (!cf.available ? cf.calculated_budget_krw : null)
  const costMarkers: Marker[] = []
  if (costNow !== null) costMarkers.push({ value: costNow, label: '현재 요청', kind: 'current' })
  if (cf.available && cf.calculated_budget_krw !== null) costMarkers.push({ value: cf.calculated_budget_krw, label: '수정안', kind: 'alt' })
  const costBands: Band[] = z.branches
    .filter((b) => b.status === 'SAT' && b.budget_krw !== null)
    .map((b) => ({ range: { min: b.budget_krw!, max: b.budget_krw! }, label: `조건부 (${assumptionText(b.assumption)})`, kind: 'branch' }))

  const showDays = dayBands.length + dayMarkers.length > 0
  const showCost = costMarkers.length + costBands.length > 0
  if (!showDays && !showCost) return null

  return (
    <section className={`gauges ${z.status === 'UNSAT' ? 'is-unsat' : 'is-sat'}`} aria-label="수치 경계와 대안">
      {showDays && (
        <Gauge
          title="보관 기간"
          unit="일"
          fmt={(n) => `${n}일`}
          bands={dayBands}
          markers={dayMarkers}
          emptyNote={!z.feasible_retention_range ? '현재 조건으로는 허용 가능한 기간 없음' : undefined}
        />
      )}
      {showCost && <Gauge title="실질 월 예산" unit="KRW" fmt={formatKrw} bands={costBands} markers={costMarkers} />}
    </section>
  )
}
