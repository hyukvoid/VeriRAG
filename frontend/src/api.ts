import type { Health, PolicyMeta, StructuredError, VerifyResponse } from './types'

export interface LLMSettings {
  baseUrl: string
  apiKey: string
  model: string
}

const BYOK_STORAGE_KEY = 'verirag_byok_llm_v1'

export function loadLLMSettings(): LLMSettings {
  try {
    const raw = localStorage.getItem(BYOK_STORAGE_KEY)
    if (!raw) return { baseUrl: '', apiKey: '', model: '' }
    const parsed = JSON.parse(raw) as Partial<LLMSettings>
    return {
      baseUrl: parsed.baseUrl ?? '',
      apiKey: parsed.apiKey ?? '',
      model: parsed.model ?? '',
    }
  } catch {
    return { baseUrl: '', apiKey: '', model: '' }
  }
}

export function saveLLMSettings(s: LLMSettings): void {
  const clean = {
    baseUrl: s.baseUrl.trim(),
    apiKey: s.apiKey.trim(),
    model: s.model.trim(),
  }
  if (!clean.baseUrl && !clean.apiKey && !clean.model) {
    localStorage.removeItem(BYOK_STORAGE_KEY)
  } else {
    localStorage.setItem(BYOK_STORAGE_KEY, JSON.stringify(clean))
  }
}

function byokHeaders(): Record<string, string> {
  const s = loadLLMSettings()
  const h: Record<string, string> = {}
  if (s.baseUrl) h['X-LLM-Base-URL'] = s.baseUrl
  if (s.apiKey) h['X-LLM-API-Key'] = s.apiKey
  if (s.model) h['X-LLM-Model'] = s.model
  return h
}

// Live: relative /api → Vite dev proxy → http://127.0.0.1:8000 (local loopback only).
async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const unreachable: StructuredError = { code: 'NETWORK_ERROR', message: 'Cannot reach local backend (127.0.0.1:8000). Check that `verirag web` is running.', retriable: true }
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
    throw (body?.error as StructuredError) ?? { code: `HTTP_${res.status}`, message: `Server returned HTTP ${res.status}.`, retriable: res.status >= 500 }
  }
  return body as T
}

export const getHealth = () => call<Health>('/api/health', { headers: byokHeaders() })
// Re-index local BM25 store.
export const indexCorpus = () =>
  call<{ ok: boolean; command?: string; elapsed_ms?: number }>('/api/index', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ full: false }),
  })

export const uploadPolicy = (file: File) => {
  const form = new FormData()
  form.append('file', file)
  return call<unknown>('/api/policies/upload', { method: 'POST', body: form })
}

const RAW = import.meta.glob('../../data/policies/*.md', { query: '?raw', import: 'default' }) as Record<string, () => Promise<string>>
export function loadPolicyText(filename: string, docId?: string): Promise<string> | null {
  const key = Object.keys(RAW).find((k) => k.endsWith(`/${filename}`))
  if (key) return RAW[key]()
  if (docId) {
    return call<{ content: string }>(`/api/policies/${encodeURIComponent(docId)}/content`).then((r) => r.content)
  }
  return null
}

export const deletePolicy = (docId: string) =>
  call<{ doc_id: string; deleted: boolean; indexed_count: number; index_ok: boolean }>(`/api/policies/${encodeURIComponent(docId)}`, { method: 'DELETE' })

export const getPolicies = () => call<{ policies: PolicyMeta[] }>('/api/policies').then((b) => b.policies)
export const verify = (query: string, include_baseline: boolean) =>
  call<VerifyResponse>('/api/verify', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...byokHeaders() },
    body: JSON.stringify({ query, include_baseline }),
  })
