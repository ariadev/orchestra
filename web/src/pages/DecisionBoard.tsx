import './DecisionBoard.css'
import { Evidence } from './Tools'
import { useRef, useState } from 'react'
import { CheckCircle2, ChevronRight, CircleHelp, PanelsTopLeft, Vote } from 'lucide-react'
import type { InterventionEvent, SessionEvent, SessionStatus, VoteResultEvent } from '../types'
import { decisionState, tally } from '../lib/decisionState'
import { intervene } from '../lib/api'
import { Comparison, Consensus, Timeline } from './DecisionViews'

const card = 'mb-3 rounded-lg border border-[var(--c-border)] text-xs leading-relaxed text-[var(--c-body)] [overflow-wrap:anywhere]'
const paddedCard = `${card} p-3`
const label = 'flex items-center gap-2 text-xs font-semibold text-[var(--c-fg)]'
const note = 'text-[11px] leading-relaxed text-[var(--c-secondary)]'

export function Intervention({ event }: { event: InterventionEvent }) {
  return (
    <div className={`${paddedCard} bg-[var(--c-surface)]`}>
      <div className={label}>You · {event.kind === 'vote' ? 'Vote requested' : event.kind}</div>
      {event.text && <p dir="auto" className="mt-1 whitespace-pre-wrap">{event.text}</p>}
    </div>
  )
}

export function VoteResult({ event }: { event: VoteResultEvent }) {
  return (
    <div className={paddedCard}>
      <h3 className={label}><Vote size={15} /> Vote results · Round {event.round}</h3>
      {tally(event).map(([choice, count]) => (
        <div key={JSON.stringify(choice)} className="my-2">
          <div className="flex justify-between gap-2"><bdi>{choice ?? 'Abstain'}</bdi><strong>{count}</strong></div>
          <div className="mt-1 rounded-full bg-[var(--c-border)]">
            <div className="h-1 rounded-full bg-[var(--c-secondary)]" style={{ width: `${100 * count / event.ballots.length}%` }} />
          </div>
        </div>
      ))}
      <details className={note}>
        <summary className="cursor-pointer">Ballots & reasons ({event.ballots.length})</summary>
        {event.ballots.map(({ agent, choice, reason }, i) => (
          <div key={i} className="mt-2">
            <strong>{agent} → {choice ?? 'Abstain'}</strong>
            <p dir="auto">{reason}</p>
          </div>
        ))}
      </details>
    </div>
  )
}

function useIntervention(sessionId: string | undefined, pending: boolean, results: number) {
  const editor = useRef<HTMLTextAreaElement>(null)
  const [kind, setKind] = useState<'challenge' | 'constraint'>('challenge')
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  // Bridge the gap between HTTP acceptance and the corresponding stream event.
  const [requestedAt, setRequestedAt] = useState<number>()
  const waiting = pending || requestedAt === results

  async function send(action: InterventionEvent['kind']) {
    if (!sessionId || sending || (action === 'vote' ? waiting : !text.trim())) return
    setSending(true)
    setError('')
    try {
      await intervene(sessionId, action, action === 'vote' ? '' : text.trim())
      if (action === 'vote') setRequestedAt(results)
      else setText('')
    } catch (err) {
      setError(err instanceof Error && err.message || 'Could not send. Please try again.')
      editor.current?.scrollIntoView({ block: 'center' })
    } finally {
      setSending(false)
    }
  }

  function draft(prompt: string) {
    if (text.trim()) setError('Send or clear your existing draft first.')
    else {
      setError('')
      setKind('challenge')
      setText(prompt.length > 1400 ? prompt.slice(0, 1399) + '…' : prompt)
    }
    editor.current?.focus()
    editor.current?.scrollIntoView({ block: 'center' })
  }

  return { kind, setKind, text, setText: (value: string) => { setText(value); setError('') }, sending, error, waiting, send, draft, editor }
}

function Composer({ controls }: { controls: ReturnType<typeof useIntervention> }) {
  const { kind, setKind, text, setText, sending, error, waiting, send, editor } = controls
  return (
    <fieldset disabled={sending} className={`${paddedCard} bg-[var(--c-surface)] min-w-0`}>
      <div className="flex gap-1 mb-2">
        {(['challenge', 'constraint'] as const).map(option => (
          <button key={option} aria-pressed={kind === option} onClick={() => setKind(option)}
            className="capitalize rounded px-3 py-1.5 text-[var(--c-secondary)] aria-pressed:bg-[var(--c-bg)] aria-pressed:text-[var(--c-fg)]">
            {option}
          </button>
        ))}
      </div>
      <textarea ref={editor} dir="auto" aria-label={kind} maxLength={1500} rows={3} value={text} onChange={e => setText(e.target.value)}
        placeholder={kind === 'challenge' ? 'Which assumption should the team revisit?' : 'What must the solution respect?'}
        className="block w-full resize-y rounded border border-[var(--c-border)] bg-[var(--c-bg)] p-2 focus:border-[var(--c-secondary)]" />
      <div className="flex flex-wrap items-center gap-2 my-2">
        <button disabled={waiting} onClick={() => send('vote')} className="flex items-center gap-1 py-2 disabled:opacity-60">
          <Vote size={14} /> {waiting ? 'Vote pending' : 'Call a vote'}
        </button>
        <span className={`${note} ml-auto`}>{text.length}/1500</span>
        <button disabled={!text.trim()} onClick={() => send(kind)} className="bg-[var(--c-inv-bg)] text-[var(--c-inv-fg)] rounded px-3 py-1.5 disabled:opacity-40">Send</button>
      </div>
      <p className={note}>Votes run at round end. Input before final review informs synthesis, even in the last round.</p>
      {error && <p role="alert" className="text-[var(--c-error)] mt-2">{error}</p>}
    </fieldset>
  )
}

interface Props {
  events: SessionEvent[]
  sessionId?: string
  status: SessionStatus
  responding?: string
  maxRounds: number
}

export function DecisionBoard({ events, sessionId, status, maxRounds, responding }: Props) {
  const board = decisionState(events)
  const { round, review, settled, questions, agents, interventions, votes, pending } = board
  const [view, setView] = useState('Overview')
  const active = review?.decision !== 'synthesize' && !board.finalized &&
    (status === 'framing' || status === 'running' || status === 'awaiting_clarification')
  const controls = useIntervention(sessionId, pending, votes.length)
  const writable = sessionId && active
  return (
    <div className="decision-board [overflow-wrap:anywhere]">
      <header className="board-header">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className={label}><PanelsTopLeft size={16} />Decision board</h2>
          <span className={`${note} font-mono`}>{round ? `Round ${round} / ${maxRounds}` : `Max ${maxRounds} rounds`}</span>
        </div>
        <div role="group" aria-label="Decision views" className="flex gap-1 rounded-lg bg-[var(--c-surface)] p-1">
          {['Overview', 'Compare', 'Timeline'].map(name => (
            <button key={name} onClick={() => setView(name)} aria-pressed={view === name}
              className="flex-1 rounded py-2 text-xs text-[var(--c-secondary)] aria-pressed:bg-[var(--c-bg)] aria-pressed:text-[var(--c-fg)] aria-pressed:font-semibold">
              {name}
            </button>
          ))}
        </div>
      </header>
      {view === 'Compare' && <Comparison board={board} events={events} actions={writable ? controls : undefined} />}
      <div className="board-pair">
        {view === 'Overview' && <Consensus board={board} />}
        {writable && view !== 'Timeline' && <Composer controls={controls} />}
      </div>
      {view === 'Timeline' && <Timeline board={board} />}
      <div hidden={view !== 'Overview'}>
        <h3 className={`${label} mb-2`}>Agents · {agents.length}</h3>
        <div className="board-agents">
          {agents.map(({ name, activity, responses }) => (
            <details key={name} className={`${card} group`}>
              <summary className={`${label} cursor-pointer list-none p-3 [&::-webkit-details-marker]:hidden`}>
                <ChevronRight size={14} className="shrink-0 group-open:rotate-90" />
                <bdi>{name}</bdi>
                <span className={`${note} ml-auto text-right font-normal`}>
                  {status === 'error' ? 'Session stopped' : !active ? 'Finished'
                    : responding === name ? 'Responding' : activity}
                </span>
              </summary>
              {!responses.length && <p className={`${note} px-3 pb-3`}>No responses yet.</p>}
              <div role="region" aria-label={`${name} reasoning`} tabIndex={0}
                className="h-64 max-h-[50dvh] overflow-y-auto overscroll-contain empty:hidden">
                {responses.map(event => (
                  <article key={event.round} className="border-t border-[var(--c-border-subtle)] p-3">
                    <h4 className={label}>Round {event.round}</h4>
                    {event.proposal && <p dir="auto" className="mt-1">{event.proposal}</p>}
                    {![event.proposal, event.argument, event.challenge, event.revision].some(Boolean) && (
                      <p dir="auto" className="mt-1 whitespace-pre-wrap">{event.content}</p>
                    )}
                    {[['Reason', event.argument], ['Trade-off', event.tradeoff], ['Challenge', event.challenge], ['Revision', event.revision]].map(([title, value]) => value && (
                      <div className={`${note} mt-2`} key={title}><strong>{title}</strong><p dir="auto">{value}</p></div>
                    ))}
                  </article>
                ))}
              </div>
            </details>
          ))}
        </div>
        <Evidence events={events} />
        {review && <div className={`${note} mb-4`}>
          <strong>Round {review.round} review · {review.decision}</strong>
          <p dir="auto">{review.reason}</p>
        </div>}
        {votes.slice().reverse().map(event => <VoteResult key={event.ts} event={event} />)}
        {interventions.length > 0 && <details className="mb-3" open>
          <summary className="cursor-pointer text-xs font-semibold mb-2">Interventions · {interventions.length}</summary>
          {interventions.slice().reverse().map((event, i) => <Intervention key={i} event={event} />)}
        </details>}
        <div className="board-pair">
          {[
            { title: 'Settled choices', items: settled, Icon: CheckCircle2 },
            { title: 'Open questions', items: questions, Icon: CircleHelp },
          ].map(({ title, items, Icon }) => (
            <section className={paddedCard} key={title}>
              <h3 className={label}><Icon size={14} />{title}<span className={`${note} ml-auto`}>{items.length}</span></h3>
              {items.map((item, i) => <p key={i} dir="auto" className="mt-2 pt-2 border-t border-[var(--c-border-subtle)]">{item}</p>)}
              {!items.length && <p className={`${note} mt-1`}>None recorded</p>}
            </section>
          ))}
        </div>
      </div>
    </div>
  )
}
