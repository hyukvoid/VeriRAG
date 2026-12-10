import type { Health, PolicyMeta, StructuredError, VerifyResponse } from './types'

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
// Uploaded documents only (backend refuses base-corpus ids with 403); full AutoRAG re-index runs server-side.
export const deletePolicy = (docId: string) =>
  call<{ doc_id: string; deleted: boolean; indexed_count: number; index_ok: boolean }>(`/api/policies/${encodeURIComponent(docId)}`, { method: 'DELETE' })

export const getPolicies = () => call<{ policies: PolicyMeta[] }>('/api/policies').then((b) => b.policies)
export const verify = (query: string, include_baseline: boolean) =>
  call<VerifyResponse>('/api/verify', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, include_baseline }),
  })
