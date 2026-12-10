// UI_SPEC §3: 8640000 → "864만 원", 15600000 → "1,560만 원", 8642500 → "8,642,500원".
export function formatKrw(krw: number): string {
  if (krw % 10000 === 0) return `${(krw / 10000).toLocaleString('ko-KR')}만 원`
  return `${krw.toLocaleString('ko-KR')}원`
}

export const formatRange = (r: { min: number; max: number } | null) => (r ? `${r.min} – ${r.max}일` : 'NONE — 전역 UNSAT')

export const sum = (xs: number[]) => xs.reduce((a, b) => a + b, 0)
