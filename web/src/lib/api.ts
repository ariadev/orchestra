import type { AnswerDelta } from './preview'
import { getProvider } from './ai'
import type { ToolOptions, CodexChoice, ModelId, OutputType, ResponseStyle, Language, SessionEvent, InterventionEvent } from '../types'

const API_BASE = (import.meta.env.VITE_API_URL as string | undefined) ?? ''

interface AgentPayload extends CodexChoice {
  name: string
  role: string
  persona: string
  model: ModelId
}

interface SessionPayload extends CodexChoice {
  tools?: ToolOptions
  topic: string
  agents: AgentPayload[]
  discussion_rounds: number
  output_type: OutputType
  response_style: ResponseStyle
  language: Language
}

export async function createSession(payload: SessionPayload): Promise<string> {
  const res = await fetch(`${API_BASE}/sessions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...payload, provider: getProvider() }),
  })

  if (!res.ok) {
    let message = res.statusText
    try {
      const body = await res.json()
      if (body.detail) {
        message = Array.isArray(body.detail)
          ? body.detail.map((d: { msg: string }) => d.msg).join(', ')
          : String(body.detail)
      }
    } catch {
      // ignore
    }
    throw new Error(message)
  }

  const data = await res.json()
  return data.session_id as string
}

export async function submitClarification(sessionId: string, answer: string): Promise<void> {
  return postInput(sessionId, 'clarify', { answer })
}

export function intervene(sessionId: string, kind: InterventionEvent['kind'], text: string) {
  return postInput(sessionId, 'intervene', { kind, text })
}

async function postInput(sessionId: string, action: 'clarify' | 'intervene', payload: object) {
  const res = await fetch(`${API_BASE}/sessions/${sessionId}/${action}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    let message = res.statusText
    try {
      const body = await res.json()
      if (body.detail) message = String(body.detail)
    } catch { /* ignore */ }
    throw new Error(message)
  }
}

export function streamSession(
  sessionId: string,
  onEvent: (event: SessionEvent | AnswerDelta) => void,
  onError: (err: Error) => void,
): () => void {
  const es = new EventSource(`${API_BASE}/sessions/${sessionId}/events`)

  es.onmessage = (e) => {
    try {
      const data = JSON.parse(e.data as string) as SessionEvent | AnswerDelta
      onEvent(data)
      if (data.type === 'session_end' || data.type === 'error') {
        es.close()
      }
    } catch {
      // ignore parse errors
    }
  }

  es.onerror = () => {
    onError(new Error('Stream connection lost'))
    es.close()
  }

  return () => es.close()
}

export async function retrySynthesis(sessionId: string): Promise<SessionEvent[]> {
  const res = await fetch(`${API_BASE}/sessions/${sessionId}/retry-synthesis`, { method: 'POST' })
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new Error(body.detail || 'Could not retry synthesis. The discussion is still saved.')
  }
  return res.json()
}
