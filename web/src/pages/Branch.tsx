import { useState } from 'react'
import { GitBranch } from 'lucide-react'
import type { SessionConfig, SessionEvent } from '../types'

interface Props {
  sessionId: string
  events: SessionEvent[]
  onStart: (id: string, config: SessionConfig) => void
}

export function Branch({ sessionId, events, onStart }: Props) {
  const [round, setRound] = useState<number>()
  const [direction, setDirection] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const rounds = events.flatMap(e => e.type === 'round_extraction' ? [e.round] : [])
  if (!rounds.length) return null

  async function start() {
    setBusy(true)
    setError('')
    try {
      const base = import.meta.env.VITE_API_URL ?? ''
      const response = await fetch(`${base}/sessions/${sessionId}/branch`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ round, direction: direction.trim() }),
      })
      const data = await response.json()
      if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Could not fork discussion.')
      const config: SessionConfig = data.config
      onStart(data.session_id, {
        ...config, agents: config.agents.map((agent, i) => ({ ...agent, id: `${data.session_id}-${i}` })),
      })
      setRound(undefined)
      setDirection('')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not fork discussion.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="text-xs">
      <button type="button" aria-expanded={round !== undefined} disabled={busy}
        className="inline-flex items-center gap-1.5 rounded px-2 py-1.5 text-[var(--c-secondary)] hover:bg-[var(--c-surface)]"
        onClick={() => setRound(round === undefined ? rounds[rounds.length - 1] : undefined)}>
        <GitBranch size={14} /> Fork discussion
      </button>
      {round !== undefined && (
        <form className="mt-1 space-y-2 rounded-lg border border-[var(--c-border)] bg-[var(--c-surface)] p-3"
          onSubmit={e => { e.preventDefault(); void start() }}>
          <label className="flex items-center gap-2">Keep discussion through
            <select className="rounded bg-[var(--c-bg)] p-1.5" disabled={busy} value={round}
              onChange={e => setRound(Number(e.target.value))}>
              {rounds.map(n => <option key={n} value={n}>Round {n}</option>)}
            </select>
          </label>
          <textarea rows={2} maxLength={1500} aria-label="Alternate direction" disabled={busy}
            className="block w-full resize-y rounded border border-[var(--c-border)] bg-[var(--c-bg)] p-2"
            placeholder="Alternate direction (optional)" value={direction} onChange={e => setDirection(e.target.value)} />
          <p className="text-[var(--c-muted)]">A new session starts at round {round + 1}. Later turns and original uploads stay behind.</p>
          {error && <p role="alert" className="text-[var(--c-error)]">{error}</p>}
          <button type="submit" disabled={busy} className="rounded bg-[var(--c-inv-bg)] px-3 py-1.5 text-[var(--c-inv-fg)] disabled:opacity-40">
            {busy ? 'Starting…' : 'Start fork'}
          </button>
        </form>
      )}
    </div>
  )
}
