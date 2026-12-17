import { useState } from 'react'
import { CornerUpRight, Pause, Play, SkipForward, UserPlus } from 'lucide-react'
import { intervene } from '../lib/api'
import type { SessionEvent } from '../types'

const base = (import.meta.env.VITE_API_URL as string | undefined) ?? ''
const button = 'inline-flex items-center gap-1 rounded-md border border-[var(--c-border)] px-2 py-1 hover:bg-[var(--c-surface)] disabled:opacity-50 aria-pressed:bg-[var(--c-surface)]'
const input = 'min-w-0 flex-1 rounded-md border border-[var(--c-border)] bg-transparent px-2 py-1'
type Action = 'pause' | 'resume' | 'skip' | 'invite' | 'redirect'

function directorState(events: SessionEvent[]) {
  let paused = ''
  let pausing = false
  let skipping = false
  let feedback = ''
  let closed = false
  for (const event of events) {
    if (event.type === 'session_end' || event.type === 'error' ||
        (event.type === 'review' && event.decision === 'synthesize')) closed = true
    if (event.type === 'intervention' && event.kind === 'challenge') feedback = 'Challenge sent to the panel.'
    if (event.type !== 'director') continue
    switch (event.action) {
      case 'pause_requested': pausing = true; feedback = ''; break
      case 'paused': pausing = false; paused = event.name || 'next speaker'; break
      case 'resumed': paused = ''; feedback = 'Discussion resumed.'; break
      case 'skip_requested': skipping = true; feedback = ''; break
      case 'skipped': skipping = false; feedback = `Skipped ${event.name} in round ${event.round}.`; break
      case 'invite_requested': feedback = `${event.name} will join at the next turn boundary.`; break
      case 'invited': feedback = `${event.name} joined as ${event.role}.`; break
      case 'expired': return { paused: '', pausing: false, skipping: false, closed: true, feedback: 'No turns left for queued actions.' }
    }
  }
  return { paused, pausing, skipping, feedback, closed }
}

export function Director({ sessionId, events }: { sessionId: string; events: SessionEvent[] }) {
  const [editor, setEditor] = useState<'invite' | 'redirect' | null>(null)
  const [name, setName] = useState('')
  const [role, setRole] = useState('')
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const { paused, pausing, skipping, feedback, closed } = directorState(events)

  async function send(action: Action) {
    if (busy || closed) return
    setBusy(true)
    setError('')
    try {
      if (action === 'redirect') {
        await intervene(sessionId, 'challenge', text.trim())
        setText('')
        setEditor(null)
      } else {
        const res = await fetch(`${base}/sessions/${sessionId}/director`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(action === 'invite' ? { action, name: name.trim(), role: role.trim() } : { action }),
        })
        if (!res.ok) {
          const detail = (await res.json()).detail
          throw new Error(typeof detail === 'string' ? detail : 'Check the expert name and role.')
        }
        if (action === 'invite') {
          setName('')
          setRole('')
          setEditor(null)
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Action failed. Try again.')
    } finally {
      setBusy(false)
    }
  }

  const status = [pausing && 'Pausing before the next turn', paused && `Paused before ${paused}`,
    skipping && 'Next turn will be skipped', feedback].filter(Boolean).join(' · ')
  return (
    <fieldset disabled={busy || closed} aria-label="Director controls" className="min-w-0 text-xs text-[var(--c-body)]">
      <div className="flex flex-wrap items-center gap-1.5">
        <button type="button" className={button} disabled={pausing} onClick={() => send(paused ? 'resume' : 'pause')}>
          {paused ? <Play size={13} /> : <Pause size={13} />}{paused ? 'Resume' : pausing ? 'Pausing…' : 'Pause'}
        </button>
        <button type="button" className={button} disabled={skipping} onClick={() => send('skip')}>
          <SkipForward size={13} />Skip next
        </button>
        {(['invite', 'redirect'] as const).map(mode => (
          <button type="button" key={mode} className={button} aria-pressed={editor === mode}
            onClick={() => { setError(''); setEditor(editor === mode ? null : mode) }}>
            {mode === 'invite' ? <><UserPlus size={13} />Invite expert</> : <><CornerUpRight size={13} />Redirect</>}
          </button>
        ))}
      </div>
      {editor && <form className="mt-2 flex flex-wrap gap-1.5" onSubmit={e => { e.preventDefault(); void send(editor) }}>
        {editor === 'invite' ? <>
          <input className={input} aria-label="Expert name" placeholder="Name" autoFocus maxLength={80} value={name} onChange={e => setName(e.target.value)} />
          <input className={input} aria-label="Expert role" placeholder="Role or expertise" maxLength={160} value={role} onChange={e => setRole(e.target.value)} />
        </> : <textarea className={input} aria-label="Challenge" autoFocus rows={2} placeholder="What should the panel reconsider?" maxLength={1500} value={text} onChange={e => setText(e.target.value)} />}
        <button className={button} disabled={editor === 'invite' ? !name.trim() || !role.trim() : !text.trim()}>
          {editor === 'invite' ? 'Invite' : 'Send challenge'}
        </button>
      </form>}
      {status && <p role="status" className="mt-1 break-words text-[var(--c-secondary)]">{status}</p>}
      {error && <p role="alert" className="mt-1 text-red-500">{error}</p>}
    </fieldset>
  )
}
