import { memo, useMemo, useState } from 'react'
import { AudioLines, Reply, X } from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { meetingStage, meetingState, type Seat } from '../lib/meetingState'
import type { Preview } from '../lib/preview'
import type { AgentResponseEvent, SessionEvent, SessionStatus } from '../types'
import './Meeting.css'

type Props = {
  events: SessionEvent[]
  status: SessionStatus
  preview: Preview | null
  onReply?: (event: AgentResponseEvent) => void
}

function Avatar({ name }: { name: string }) {
  const parts = name.trim().split(/\s+/)
  const initials = [parts[0], ...(parts.length > 1 ? parts.slice(-1) : [])]
    .map(word => [...word][0]).join('').toUpperCase()
  const hue = [...name].reduce((n, c) => (n * 31 + c.charCodeAt(0)) % 360, 0)
  return <span aria-hidden className="meeting-avatar" style={{ backgroundColor: `hsl(${hue} 66% 81%)` }}>{initials}</span>
}

export function Meeting({ events, status, preview, onReply }: Props) {
  const room = useMemo(() => meetingState(events), [events])
  const [focus, setFocus] = useState<string>()
  const selected = room.seats.find(s => s.name === focus)
  const { draft, speaker, activity, caption } = meetingStage(room, status, preview)
  const split = Math.ceil(room.seats.length / 2)

  function row(seats: Seat[]) {
    if (!seats.length) return null
    return <div className="meeting-row">{seats.map(member => {
      const active = member.name === speaker
      const signal = active ? activity : member.reaction
      return <button key={member.name} type="button" className="meeting-seat" data-active={active}
        title={`${member.name} · ${member.role}${signal ? ` · ${signal}` : ''}`}
        aria-pressed={selected === member} onClick={() => setFocus(selected === member ? undefined : member.name)}>
        <Avatar name={member.name} />
        <strong>{member.name}</strong>
        <span>{member.role}</span>
        <span className="meeting-signal">{signal}</span>
      </button>
    })}</div>
  }

  return <section className="meeting" aria-label="Meeting">
    <header className="meeting-line">
      <strong>{room.round ? `Round ${room.round}` : 'Roundtable'} · {room.seats.length} participants</strong>
      <span>{selected ? 'Select again to clear' : 'Select a participant to inspect'}</span>
    </header>
    {row(room.seats.slice(0, split))}
    <div className="meeting-table">
      <strong role="status" className="meeting-caption">
        {draft && <AudioLines aria-hidden size={16} />}{caption}
      </strong>
      {draft ? <LiveText text={draft.text} /> : <p dir="auto">{room.headline || room.topic}</p>}
    </div>
    {row(room.seats.slice(split))}
    {selected && <div className="meeting-detail">
      <div className="meeting-line"><strong>{selected.name} · {selected.role}</strong>
        <button type="button" onClick={() => setFocus(undefined)}><X size={14} /> Show everyone</button>
      </div>
      <p>{selected.model && `${selected.model} · `}{selected.turns} {selected.turns === 1 ? 'turn' : 'turns'}</p>
      {selected.reaction && <p>{selected.reaction}</p>}
    </div>}
    <History events={events} name={selected?.name} onReply={status === 'running' ? onReply : undefined} />
  </section>
}

function LiveText({ text }: { text: string }) {
  const [expanded, setExpanded] = useState(false)
  return <div className="meeting-live">
    <div dir="auto">{!expanded && text.length > 280 ? `…${text.slice(-280)}` : text}<i aria-hidden /></div>
    {text.length > 280 && <button type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
      {expanded ? 'Follow latest' : 'Read from start'}
    </button>}
  </div>
}

// Keep Markdown rendering out of the token stream's update path.
const Notes = memo(function Notes({ text }: { text: string }) {
  return <div className="prose-session" dir="auto"><ReactMarkdown remarkPlugins={[remarkGfm]}>{text}</ReactMarkdown></div>
})

function History({ events, name, onReply }: Pick<Props, 'events' | 'onReply'> & { name?: string }) {
  const items = events.map((event, index) => {
    function entry(title: string, text: string, author?: string) {
      if (name && author !== name) return null
      return <article key={index}>
        <div className="meeting-line">
          {author && <Avatar name={author} />}
          <strong>{title}</strong>
          {'round' in event && event.round != null && <span>Round {event.round}</span>}
          {event.type === 'agent_response' && onReply && <button type="button" onClick={() => onReply(event)}>
            <Reply size={14} /> Reply
          </button>}
        </div>
        <Notes text={text} />
        {event.type === 'agent_response' && <>
          {event.challenge && <p dir="auto"><b>Challenge: </b>{event.challenge}</p>}
          {event.revision && <p dir="auto"><b>Follow-up: </b>{event.revision}</p>}
        </>}
      </article>
    }
    switch (event.type) {
      case 'agent_response': return entry(event.agent, event.content, event.agent)
      case 'facilitator_framing': return entry('Agenda', [event.definition, ...event.questions].join('\n\n'))
      case 'round_extraction': return entry('Round recap', event.summary)
      case 'director':
        if (!event.name) return null
        if (event.action === 'invited') return entry(`${event.name} joined`, event.role || '', event.name)
        if (event.action === 'skipped') return entry(`${event.name} · Turn skipped`, '', event.name)
        return null
      case 'intervention': return entry(`You · ${event.kind}`, event.text)
      case 'clarification_request': return entry(`${event.agent} asked`, event.question, event.agent)
      case 'clarification_answer': return entry(`Your answer to ${event.agent}`, event.answer, event.agent)
      case 'synthesis': return entry('Final report', event.deliverable || event.summary)
      case 'error': return entry('Meeting interrupted', event.message)
      case 'vote_result': {
        const votes = event.ballots.filter(b => !name || b.agent === name)
        return votes.length ? <article key={index}><strong>Vote · Round {event.round}</strong>
          {votes.map(b => <p key={b.agent}><b>{b.agent}: {b.choice || 'No choice'}</b> {b.reason}</p>)}
        </article> : null
      }
      default: return null
    }
  }).filter(Boolean).reverse()
  return <div className="meeting-history">
    <header className="meeting-line"><strong>{name ? `${name} · Contributions` : 'Meeting notes'}</strong><span>Newest first</span></header>
    {items.length ? items : <p>{name ? 'No contributions yet.' : 'Contributions will appear here.'}</p>}
  </div>
}
