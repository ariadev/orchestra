import { useSyncExternalStore } from 'react'
import type { CodexChoice, ModelId } from '../types'

const API_BASE = (import.meta.env.VITE_API_URL as string | undefined) ?? ''

export interface SuggestedAgent extends CodexChoice {
  name: string
  role: string
  persona: string
  model: ModelId
}

export async function suggestAgents(
  topic: string,
  signal?: AbortSignal,
  choice?: CodexChoice,
): Promise<SuggestedAgent[]> {
  const res = await fetch(`${API_BASE}/ai/suggest-agents`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ topic, provider: getProvider(), ...choice }),
    signal,
  })
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new Error((body as { detail?: string }).detail ?? 'Failed to suggest agents')
  }
  const data = await res.json() as { agents: Array<Omit<SuggestedAgent, 'model'>> }
  return data.agents.map(a => ({ ...a, model: 'gpt-5.4-mini' as ModelId }))
}

export async function generatePersona(
  topic: string,
  role: string,
  signal?: AbortSignal,
  choice?: CodexChoice,
): Promise<string> {
  const res = await fetch(`${API_BASE}/ai/generate-persona`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ topic, role, provider: getProvider(), ...choice }),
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

export interface CodexModel {
  id: string
  name: string
  description: string
  efforts: string[]
  default_effort: string | null
  is_default: boolean
}

export interface CodexStatus {
  available: boolean
  profile?: { email: string | null; plan: string | null }
  models?: CodexModel[]
  detail: string
}

export async function getCodexStatus(signal: AbortSignal): Promise<CodexStatus> {
  const res = await fetch(`${API_BASE}/ai/codex-status`, { signal, cache: 'no-store' })
  const data = await res.json().catch(() => null)
  if (!res.ok || typeof data?.available !== 'boolean' || typeof data.detail !== 'string') {
    throw new Error(typeof data?.detail === 'string' ? data.detail : `Unexpected response (${res.status})`)
  }
  if (data.available && !data.models?.length) {
    throw new Error('The API returned no models. Restart the Orchestra server, then retry.')
  }
  if (data.models != null && (!Array.isArray(data.models) || data.models.some((m: CodexModel) =>
    !m || typeof m.id !== 'string' || !m.id || typeof m.name !== 'string' ||
    typeof m.description !== 'string' || typeof m.is_default !== 'boolean' ||
    !Array.isArray(m.efforts) || m.efforts.some(e => typeof e !== 'string') ||
    (m.default_effort != null && typeof m.default_effort !== 'string')
  ))) throw new Error('Invalid Codex model catalog')
  return data
}
