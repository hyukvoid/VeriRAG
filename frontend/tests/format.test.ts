// Self-check: `node --experimental-strip-types tests/format.test.ts`
import assert from 'node:assert/strict'
import { formatKrw, formatRange } from '../src/format.ts'

assert.equal(formatKrw(8640000), '864만 원')
assert.equal(formatKrw(15600000), '1,560만 원')
assert.equal(formatKrw(8642500), '8,642,500원')
assert.equal(formatRange(null), 'NONE — 전역 UNSAT')
assert.equal(formatRange({ min: 60, max: 90 }), '60 – 90일')
console.log('format ok')
