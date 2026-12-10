import type { Health, PolicyMeta, StructuredError, VerifyResponse } from './types'
import monthly from './mocks/verify_monthly.json'
import annual from './mocks/verify_annual.json'
import scenario2 from './mocks/verify_scenario2_informal.json'
import policiesFixture from './mocks/policies.json'

// Live: relative /api → Vite dev proxy → http://127.0.0.1:8000 (API_CONTRACT §1).
async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const unreachable: StructuredError = { code: 'NETWORK_ERROR', message: '백엔드(localhost:8000)에 연결할 수 없습니다. 서버 기동 여부를 확인하세요.', retriable: true }
  let res: Response
  try {
    res = await fetch(path, init)
  } catch {
    throw unreachable
  }
  const body = await res.json().catch(() => null)
  if (!res.ok) {
    // Vite proxy answers 502/504 without a JSON body when FastAPI is down.
    if (!body && (res.status === 502 || res.status === 504)) throw unreachable
    throw (body?.error as StructuredError) ?? { code: `HTTP_${res.status}`, message: `서버가 ${res.status} 응답을 반환했습니다.`, retriable: res.status >= 500 }
  }
  return body as T
}

export const getHealth = () => call<Health>('/api/health')
// API_CONTRACT §6: re-index the approved synthetic corpus. Returns { ok, command, elapsed_ms, payload }.
export const indexCorpus = () =>
  call<{ ok: boolean; command?: string; elapsed_ms?: number }>('/api/index', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ full: false }),
  })

// Not in API_CONTRACT v1.1 yet: callers fall back to a local, unverified entry when this fails.
export const uploadPolicy = (file: File) => {
  const form = new FormData()
  form.append('file', file)
  return call<unknown>('/api/policies/upload', { method: 'POST', body: form })
}

// Original text of the trusted corpus, bundled at build time for the preview panel.
// shortcut: a build-time copy of data/policies; switch to a server endpoint if the corpus changes at runtime.
const RAW = import.meta.glob('../../data/policies/*.md', { query: '?raw', import: 'default' }) as Record<string, () => Promise<string>>
export function loadPolicyText(filename: string): Promise<string> | null {
  const key = Object.keys(RAW).find((k) => k.endsWith(`/${filename}`))
  return key ? RAW[key]() : null
}
export const getPolicies = () => call<{ policies: PolicyMeta[] }>('/api/policies').then((b) => b.policies)
export const verify = (query: string, include_baseline: boolean) =>
  call<VerifyResponse>('/api/verify', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, include_baseline }),
  })

// Mock (UI_SPEC §4.2): fixture chosen by first matching rule, returned immediately (no fake latency).
export const mockPolicies = policiesFixture.policies as PolicyMeta[]
export function mockVerify(query: string, include_baseline: boolean): VerifyResponse {
  const pick =
    query.includes('김태훈') || query.includes('전결 메일') || query.includes('EX-2025-04') ? scenario2
    : query.includes('연간') ? annual
    : query.includes('월간') ? monthly
    : null
  if (!pick) {
    throw {
      code: 'INVALID_INPUT',
      message: 'Mock 모드는 빠른 예시 두 가지(월간·연간 변형 포함)만 지원합니다. 직접 입력한 질의는 Live 모드에서 검증하세요.',
      retriable: false,
    } satisfies StructuredError
  }
  const r = structuredClone(pick) as VerifyResponse
  if (!include_baseline) r.baseline_llm = null
  return r
}
