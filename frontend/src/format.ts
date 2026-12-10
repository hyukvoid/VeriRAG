// UI_SPEC §3: 8640000 → "864만 원", 15600000 → "1,560만 원", 8642500 → "8,642,500원".
export function formatKrw(krw: number): string {
  if (krw % 10000 === 0) return `${(krw / 10000).toLocaleString('ko-KR')}만 원`
  return `${krw.toLocaleString('ko-KR')}원`
}

export const formatRange = (r: { min: number; max: number } | null) => (r ? `${r.min} – ${r.max}일` : '허용 가능한 기간 없음')

export const sum = (xs: number[]) => xs.reduce((a, b) => a + b, 0)

// ---------- plain-language display (wording only; verdicts and numbers are never changed) ----------
export const solverText = (s: string) => (s === 'SAT' ? '적합' : s === 'UNSAT' ? '부적합' : '판단 불가')

const PLAIN: [RegExp, string][] = [
  [/전역\s*UNSAT\s*\(허용 해 없음\)/g, '규정 충돌 및 허용 조건 불충족'],
  [/전역\s*UNSAT/g, '모든 조건에서 규정 충돌'],
  [/UNSAT\s*core/gi, '충돌 조항'],
  [/Type A 오승인/g, '잘못된 승인'],
  [/Type B 불가능 대안/g, '실행 불가능한 대안 제시'],
  [/Z3 증명 결과/g, '규정 검증 결과'],
  [/SMT-LIB2?/g, '검증식'],
  [/\bUNSAT\b/g, '부적합'],
  [/\bSAT\b/g, '적합'],
  [/\bZ3\b/g, '규정 검증'],
  [/허용 해/g, '허용 조건'],
]
export const plain = (text: string | null | undefined) => PLAIN.reduce((t, [re, to]) => t.replace(re, to), text ?? '')
