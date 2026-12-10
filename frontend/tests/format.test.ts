// Self-check: `node --experimental-strip-types tests/format.test.ts`
import assert from 'node:assert/strict'
import { formatKrw, formatRange } from '../src/format.ts'

assert.equal(formatKrw(8640000), '864만 원')
assert.equal(formatKrw(15600000), '1,560만 원')
assert.equal(formatKrw(8642500), '8,642,500원')
assert.equal(formatRange(null), '허용 가능한 기간 없음')
assert.equal(formatRange({ min: 60, max: 90 }), '60 – 90일')
console.log('format ok')
import { plain, solverText } from '../src/format.ts'
assert.equal(plain('반려 — 전역 UNSAT (허용 해 없음)'), '반려 — 규정 충돌 및 허용 조건 불충족')
assert.equal(plain('Z3: UNSAT · SAT 분기 · UNSAT core 5개'), '규정 검증: 부적합 · 적합 분기 · 충돌 조항 5개')
assert.equal(solverText('UNSAT'), '부적합')
console.log('plain ok')
