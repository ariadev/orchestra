import { useSyncExternalStore } from 'react'
import type { ModelId } from '../types'

const API_BASE = (import.meta.env.VITE_API_URL as string | undefined) ?? ''

export interface SuggestedAgent {
  name: string
  role: string
  persona: string
  model: ModelId
}

export async function suggestAgents(
  topic: string,
  signal?: AbortSignal,
): Promise<SuggestedAgent[]> {
  const res = await fetch(`${API_BASE}/ai/suggest-agents`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ topic, provider: getProvider() }),
    signal,
  })
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new Error((body as { detail?: string }).detail ?? 'Failed to suggest agents')
  }
  const data = await res.json() as { agents: Array<{ name: string; role: string; persona: string }> }
  return data.agents.map(a => ({ ...a, model: 'gpt-5.4-mini' as ModelId }))
}

export async function generatePersona(
  topic: string,
  role: string,
  signal?: AbortSignal,
): Promise<string> {
  const res = await fetch(`${API_BASE}/ai/generate-persona`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ topic, role, provider: getProvider() }),
    signal,
  })
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new Error((body as { detail?: string }).detail ?? 'Failed to generate persona')
  }
  const data = await res.json() as { persona: string }
  return data.persona
}

export type Provider = 'openai' | 'codex'

export function getProvider(): Provider {
  return localStorage.getItem('ai-provider') === 'codex' ? 'codex' : 'openai'
}

export function saveProvider(provider: Provider) {
  localStorage.setItem('ai-provider', provider)
  window.dispatchEvent(new Event('providerchange'))
}

function subscribeProvider(update: () => void) {
  window.addEventListener('storage', update)
  window.addEventListener('providerchange', update)
  return () => {
    window.removeEventListener('storage', update)
    window.removeEventListener('providerchange', update)
  }
}

export function useProvider() {
  return useSyncExternalStore(subscribeProvider, getProvider)
}

export interface CodexStatus {
  available: boolean
  detail: string
}

export async function getCodexStatus(signal: AbortSignal): Promise<CodexStatus> {
  const res = await fetch(`${API_BASE}/ai/codex-status`, { signal, cache: 'no-store' })
  const data = await res.json().catch(() => null)
  if (!res.ok || typeof data?.available !== 'boolean' || typeof data.detail !== 'string') {
    throw new Error(typeof data?.detail === 'string' ? data.detail : `Unexpected response (${res.status})`)
  }
  return data
}
