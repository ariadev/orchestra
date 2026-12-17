import './Workspace.css'
import { Branch } from './Branch'
import { Director } from './Director'
import { Meeting } from './Meeting'
import { LivingDocument } from './LivingDocument'
import { FileText, MessageSquare, PanelsTopLeft, SlidersHorizontal, Users } from 'lucide-react'
import type { ReactNode } from 'react'
import { Chart, ToolActivity } from './Tools'
import { DecisionBoard, Intervention, VoteResult } from './DecisionBoard'
import { nextPreview, type Preview } from '../lib/preview'
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { SessionDivider } from './SessionDivider'
import { ReplyDialog, type ReplyTarget } from './ReplyDialog'
import { decisionState } from '../lib/decisionState'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { retrySynthesis, streamSession, submitClarification } from '../lib/api'
import { SettingsMenu } from '../lib/settings'
import { ArrowLeft, Check, Copy, Download, Eye, EyeOff, Send, X } from 'lucide-react'
import html2pdf from 'html2pdf.js'
import type {
  AgentResponseEvent,
  AgentThinkingEvent,
  ClarificationAnswerEvent,
  ClarificationRequestEvent,
  DirectorEvent,
  FacilitatorFramingEvent,
  ReviewEvent,
  RoundExtractionEvent,
  RoundStartEvent,
  SavedSession,
  SessionConfig,
  SessionEndEvent,
  SessionEvent,
  SessionStartEvent,
  SessionStatus,
  SynthesisEvent,
} from '../types'

const STATUS_TEXT: Record<SessionStatus, string> = {
  connecting: 'connecting',
  framing: 'framing',
  running: 'running',
  awaiting_clarification: 'awaiting clarification',
  synthesizing: 'synthesizing',
  done: 'done',
  error: 'error',
}

const STATUS_COLORS: Record<SessionStatus, string> = {
  connecting: 'text-[var(--c-muted-2)]',
  framing: 'text-[var(--c-muted)]',
  running: 'text-[var(--c-fg)]',
  awaiting_clarification: 'text-[var(--c-warn)]',
  synthesizing: 'text-[var(--c-fg)]',
  done: 'text-[var(--c-secondary)]',
  error: 'text-[var(--c-error)]',
}

export type SessionSource =
  | { mode: 'live'; sessionId: string; config: SessionConfig }
  | { mode: 'replay'; session: SavedSession }

type Props = SessionSource & {
  onBack: () => void
  onBranch: (id: string, config: SessionConfig) => void
  switcher: ReactNode
  visible: boolean
}

const directorLabels: Record<DirectorEvent['action'], string> = {
  pause_requested: 'Pause requested', paused: 'Paused before turn', resumed: 'Resumed',
  skip_requested: 'Skip requested', skipped: 'Turn skipped', invite_requested: 'Invitation requested',
  invited: 'Expert joined', expired: 'No further turns for pending controls',
}

export default function SessionPage(props: Props) {
  const [preview, setPreview] = useState<Preview | null>(null)
  const [events, setEvents] = useState<SessionEvent[]>([])
  const [status, setStatus] = useState<SessionStatus>(
    props.mode === 'replay' ? props.session.status : 'connecting',
  )
  const [retryError, setRetryError] = useState('')
  const beforeError = events[events.length - 2]
  const last = events[events.length - 1]
  const canRetry = status === 'error' && last?.type === 'error' && /codex/i.test(last.message) && (
    (beforeError?.type === 'review' && beforeError.decision === 'synthesize') ||
    (beforeError?.type === 'round_extraction' && beforeError.round ===
      (props.mode === 'live' ? props.config : props.session.config).discussion_rounds))

  async function retry() {
    setRetryError('')
    setStatus('synthesizing')
    try {
      const completion = await retrySynthesis(props.mode === 'live' ? props.sessionId : props.session.id)
      setEvents(prev => [...prev.slice(0, -1), ...completion])
      setStatus('done')
    } catch (err) {
      setRetryError(err instanceof Error ? err.message : 'Retry failed.')
      setStatus('error')
    }
  }

  const [agentsCollapsed, setAgentsCollapsed] = useState(false)
  const [topicDialogOpen, setTopicDialogOpen] = useState(false)
  const [showBoard, setShowBoard] = useState(false)
  const [meeting, setMeeting] = useState(false)
  const [documentOpen, setDocumentOpen] = useState(false)
  const [directing, setDirecting] = useState(false)
  const [paused, setPaused] = useState(false)
  const [reply, setReply] = useState<ReplyTarget>()
  const [replySent, setReplySent] = useState(false)
  useEffect(() => {
    if (!replySent) return
    const timer = window.setTimeout(() => setReplySent(false), 3500)
    return () => clearTimeout(timer)
  }, [replySent])
  const feedRef = useRef<HTMLDivElement>(null)
  const atBottomRef = useRef(true)
  // Replay mode: load events immediately
  useEffect(() => {
    if (props.mode === 'replay') {
      setEvents(props.session.events)
    }
  }, [props.mode]) // eslint-disable-line react-hooks/exhaustive-deps

  // Live mode: connect SSE stream
  useEffect(() => {
    if (props.mode !== 'live') return
    let draft: Preview | null = null
    let frame: number | undefined
    function flush() {
      if (frame !== undefined) cancelAnimationFrame(frame)
      frame = undefined
      setPreview(draft)
    }
    const stop = streamSession(
      props.sessionId,
      (event) => {
        draft = nextPreview(draft, event)
        if (event.type === 'answer_delta') {
          // Coalesce bursts without adding tokens to transcript history.
          frame ??= requestAnimationFrame(flush)
          return
        }
        flush()
        setEvents(prev => [...prev, event])
        if (event.type === 'session_start') {
          setStatus('framing')
        } else if (event.type === 'facilitator_framing') {
          // status stays 'framing' until round_start; skeleton disappears when this event arrives
        } else if (event.type === 'round_start') {
          setStatus('running')
        } else if (event.type === 'director') {
          if (event.action === 'paused') {
            setPaused(true)
            setDirecting(true)
          } else if (event.action === 'resumed') setPaused(false)
        } else if (event.type === 'clarification_request') {
          setMeeting(false)
          setDocumentOpen(false)
          setShowBoard(false)
          atBottomRef.current = true
          setStatus('awaiting_clarification')
        } else if (event.type === 'clarification_answer') {
          setStatus('running')
        } else if (event.type === 'review' && event.decision === 'synthesize') {
          setStatus('synthesizing')
        } else if (event.type === 'session_end') {
          setStatus('done')
        } else if (event.type === 'error') {
          setStatus('error')
        }
      },
      () => {
        draft = null
        flush()
        setStatus('error')
      },
    )
    return () => {
      stop()
      if (frame !== undefined) cancelAnimationFrame(frame)
    }
  }, [props.mode]) // eslint-disable-line react-hooks/exhaustive-deps

  // Auto-scroll when new events arrive
  const followTranscript = useCallback(() => {
    if (atBottomRef.current && feedRef.current) {
      feedRef.current.scrollTop = feedRef.current.scrollHeight
    }
  }, [])
  useEffect(followTranscript, [events, showBoard, preview, agentsCollapsed, followTranscript, props.visible, meeting, documentOpen])

  function handleScroll() {
    const el = feedRef.current
    if (!el) return
    atBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 100
  }

  // Hide agent_thinking once the corresponding response or clarification_request has arrived
  const visibleEvents = useMemo(() => {
    return events.filter((event, index) => {
      if (event.type === 'tool_activity' && event.status === 'started') {
        return !events.some(e => e.type === 'tool_activity' && e.id === event.id && e.status !== 'started')
      }
      if (event.type !== 'agent_thinking') return true
      const agentName = (event as AgentThinkingEvent).agent
      const later = events.slice(index + 1)
      const responseArrived = later.some(
        e => e.type === 'agent_response' && (e as AgentResponseEvent).agent === agentName,
      )
      const clarificationArrived = later.some(
        e => e.type === 'clarification_request' && (e as ClarificationRequestEvent).agent === agentName,
      )
      return !responseArrived && !clarificationArrived
    })
  }, [events])

  const usage = events[events.length - 1]?.usage
  const legacyTokens = usage ? 0 : events.reduce((sum, e) => sum + ('tokens' in e ? e.tokens || 0 : 0), 0)
  const sessionId = props.mode === 'live' ? props.sessionId : undefined
  const active = !!sessionId && ['framing', 'running', 'awaiting_clarification'].includes(status)
  const workspaceId = props.mode === 'live' ? props.sessionId : props.session.id
  const topic = props.mode === 'replay' ? props.session.topic : props.config.topic
  const framing = events.find((e): e is FacilitatorFramingEvent => e.type === 'facilitator_framing')
  const name = props.mode === 'replay' ? props.session.name : framing?.title
  const title = name || topic
  const subtitle = name && name !== topic ? topic : undefined
  const language = props.mode === 'live' ? props.config.language : (props.session.config.language ?? 'english')
  const dir = language === 'persian' ? 'rtl' : 'ltr'

  return (
    <div className="h-dvh flex flex-col bg-[var(--c-bg)] overflow-hidden relative">
      {/* ── Header ─────────────────────────────────────────── */}
      <header className="border-b border-[var(--c-border)] h-12 px-3 sm:px-5 flex items-center gap-2 sm:gap-4 shrink-0">
        <button
          onClick={props.onBack}
          className="text-[var(--c-muted-2)] flex items-center gap-1.5 shrink-0 hover:text-[var(--c-secondary)] transition-colors"
        >
          <ArrowLeft size={14} />
          <span className="text-[12px]">Back</span>
        </button>
        <div className="w-px h-4 bg-[var(--c-border)] shrink-0" />
        <div className="flex-1 min-w-0">
          <span className="text-[13px] font-medium text-[var(--c-fg)] truncate block leading-none">
            {title}
          </span>
          {subtitle && (
            <button
              title="Click to see full topic"
              onClick={() => setTopicDialogOpen(true)}
              className="text-[11px] text-[var(--c-muted-2)] truncate w-full max-w-[360px] block mt-0.5 leading-none text-left hover:text-[var(--c-secondary)] cursor-pointer transition-colors"
            >
              {subtitle}
            </button>
          )}
        </div>
        <div className="flex items-center gap-3 shrink-0">
          <span className={`text-[11px] font-mono ${STATUS_COLORS[status]}`}>
            {paused && active ? 'paused' : STATUS_TEXT[status]}
          </span>
          <SettingsMenu />
        </div>
      </header>
      {(usage || legacyTokens > 0 || props.switcher || events.some(e => e.type === 'round_extraction')) && (
        <div className="session-usage flex items-center gap-2 px-3 sm:px-5 py-1 min-h-9 shrink-0 border-b border-[var(--c-border)] text-[11px] text-[var(--c-secondary)]">
          <div className="flex-1 min-w-0 flex gap-4 overflow-x-auto whitespace-nowrap tabular-nums py-1">
            {usage ? <>
              <strong>{usage.total_tokens.toLocaleString()} tokens{usage.missing_calls > 0 && ' (partial)'}</strong>
              <span>{usage.input_tokens.toLocaleString()} input</span>
              <span>{usage.output_tokens.toLocaleString()} output</span>
              <span>{usage.missing_cache_calls === usage.calls ? 'Cache usage unavailable' : (
                <>{usage.cached_input_tokens.toLocaleString()} cached input
                  {usage.missing_cache_calls > 0 ? ' (partial)' : usage.input_tokens > 0 &&
                    ` (${(100 * usage.cached_input_tokens / usage.input_tokens).toFixed(1)}%)`}</>
              )}</span>
              <span>{usage.calls} model {usage.calls === 1 ? 'call' : 'calls'}</span>
            </> : legacyTokens > 0 ? `${legacyTokens.toLocaleString()} recorded tokens (partial) · Cache usage unavailable` : 'Usage unavailable'}
          </div>
          {props.switcher}
          <Branch sessionId={workspaceId} events={events} onStart={props.onBranch} />
        </div>
      )}
      <div className="flex flex-1 min-h-0">
        <nav aria-label="Workspace" className="workspace-rail">
          <button aria-label="Transcript" aria-pressed={!showBoard && !meeting && !documentOpen}
            data-label={status === 'awaiting_clarification' ? 'Transcript · Reply needed' : 'Transcript'}
            onClick={() => { setShowBoard(false); setMeeting(false); setDocumentOpen(false) }}>
            <MessageSquare />{status === 'awaiting_clarification' && <span className="rail-alert" />}
          </button>
          <button aria-label="Meeting" data-label="Meeting" aria-pressed={!showBoard && meeting && !documentOpen}
            onClick={() => { setShowBoard(false); setMeeting(true); setDocumentOpen(false) }}>
            <Users />
          </button>
          <button aria-label="Document" data-label="Document" aria-pressed={!showBoard && documentOpen}
            onClick={() => { setShowBoard(false); setDocumentOpen(showBoard || !documentOpen) }}>
            <FileText />
          </button>
          <button className="lg:hidden" aria-label="Decision board" data-label="Decision board"
            aria-pressed={showBoard} onClick={() => setShowBoard(true)}><PanelsTopLeft /></button>
          {active && <button aria-label="Director" data-label={paused ? 'Director · Paused' : 'Director'}
            aria-expanded={directing} onClick={() => setDirecting(!directing)}>
            <SlidersHorizontal />{paused && <span className="rail-alert" />}
          </button>}
        </nav>
        <div className="flex flex-col min-w-0 flex-1">
          {active && sessionId && <div hidden={!directing} className="shrink-0 max-h-[42dvh] overflow-y-auto border-b border-[var(--c-border)] px-4 py-2">
            <Director sessionId={sessionId} events={events} />
          </div>}
          <div className="flex flex-1 min-h-0">
            <main id={`session-transcript-${workspaceId}`} className={`session-workspace min-w-0 flex-1 lg:block ${showBoard ? 'hidden' : ''}`}>
              <div className={`workspace-panes ${documentOpen ? 'with-document' : ''}`}>
                {meeting && <div className="workspace-conversation overflow-y-auto">
                  <Meeting events={events} status={status} preview={preview}
                    onReply={active ? response => setReply({ response }) : undefined} />
                </div>}
                <div className="workspace-conversation relative" hidden={meeting}>
                  <div ref={feedRef} onScroll={handleScroll} className="h-full overflow-y-auto [overflow-wrap:anywhere]">
                    <div dir={dir} className="max-w-[680px] lg:max-w-none mx-auto px-5 py-5">
                      {status === 'connecting' && events.length === 0 && (
                        <p className="text-[12px] text-[var(--c-muted-2)] py-4">Connecting to session…</p>
                      )}

                      {visibleEvents.map((event, i) => event.type === 'agent_thinking' && (
                        status === 'error' || status === 'done' ||
                        (preview?.stage === 'agent' && preview.agent === event.agent)
                      ) ? null : (
                        <EventBlock
                          key={i}
                          event={event}
                          collapsed={agentsCollapsed}
                          onReply={active ? setReply : undefined}
                          sessionId={sessionId}
                          allEvents={events}
                          dir={dir}
                          title={title}
                        />
                      ))}

                      {preview && (
                        <div className="py-3 ps-3 border-s-2 border-[var(--c-border)] mb-2">
                          <span className="text-[13px] font-semibold">{preview.agent}</span>
                          <span className="mx-2 text-xs text-[var(--c-muted)]">
                            {preview.stage === 'agent' ? 'responding' : preview.stage}…
                          </span>
                          {!(agentsCollapsed && preview.stage === 'agent') && (
                            <div className="prose-session whitespace-pre-wrap mt-2">{preview.text}</div>
                          )}
                        </div>
                      )}

                      {!preview && status === 'framing' &&
                        props.mode === 'live' &&
                        !events.some(e => e.type === 'facilitator_framing') && (
                        <FramingSkeleton />
                      )}

                      {canRetry && (
                        <div className="text-xs my-4">
                          <button className="border border-[var(--c-border)] rounded px-3 py-2" onClick={retry}>
                            Retry synthesis only
                          </button>
                          <p className="mt-2">Uses one Codex call. Your completed rounds will not run again.</p>
                          {retryError && <p role="alert" className="text-[var(--c-error)]">{retryError}</p>}
                        </div>
                      )}
                      {!preview && status === 'synthesizing' &&
                        !events.some(e => e.type === 'synthesis') && (
                        <SynthesisSkeleton />
                      )}

                      <div className="h-16" />
                    </div>
                  </div>

                  {/* ── Floating collapse toggle ────────────────────────── */}
                  <div className="absolute bottom-5 left-0 right-0 flex justify-center pointer-events-none">
                    <button
                      onClick={() => setAgentsCollapsed(v => !v)}
                      className="pointer-events-auto flex items-center gap-1.5 text-[11px] text-[var(--c-muted-2)] border border-[var(--c-border)] bg-[var(--c-bg-alpha)] backdrop-blur-sm rounded-full px-4 py-1.5 hover:text-[var(--c-secondary)] hover:border-[var(--c-muted)] transition-colors"
                    >
                      {agentsCollapsed
                        ? <><Eye size={13} className="shrink-0" /><span>expand responses</span></>
                        : <><EyeOff size={13} className="shrink-0" /><span>collapse responses</span></>
                      }
                    </button>
                  </div>
                </div>
                <div className={`workspace-document flex-col ${documentOpen ? 'flex' : 'hidden'}`}>
                  <LivingDocument events={events} sessionId={workspaceId} title={title} active={active} />
                </div>
              </div>
            </main>
            <SessionDivider controls={`session-transcript-${workspaceId}`} onResize={followTranscript} />
            <aside aria-label="Decision board" className={`w-full overflow-y-auto lg:block lg:w-[calc(var(--board-width,36%)_-_0.375rem)] ${showBoard ? '' : 'hidden'}`}>
              <DecisionBoard responding={preview?.stage === 'agent' ? preview.agent : undefined}
                events={events} status={status} sessionId={sessionId}
                maxRounds={props.mode === 'live' ? props.config.discussion_rounds : props.session.config.discussion_rounds} />
            </aside>
          </div>
        </div>
      </div>
      {reply && sessionId && <ReplyDialog sessionId={sessionId} active={active} target={reply}
        names={decisionState(events).agents.map(a => a.name)} onClose={() => setReply(undefined)}
        onSent={() => { setReply(undefined); setReplySent(true) }} />}
      {replySent && <div role="status" className="absolute bottom-5 left-1/2 -translate-x-1/2 z-20 rounded-lg bg-[var(--c-inv-bg)] text-[var(--c-inv-fg)] px-4 py-2 text-xs">Reply sent to the discussion</div>}
      {/* ── Topic dialog ───────────────────────────────────── */}
      {subtitle && topicDialogOpen && (
        <TopicDialog topic={subtitle} dir={dir} onClose={() => setTopicDialogOpen(false)} />
      )}

    </div>
  )
}

// ── Topic dialog ────────────────────────────────────────────────────────────

function TopicDialog({ topic, onClose, dir }: { topic: string; dir: string, onClose: () => void }) {
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center"
      dir={dir}
      onClick={onClose}
    >
      <div className="absolute inset-0 bg-black/50" />
      <div
        className="relative z-10 max-w-xl w-full mx-4 bg-[var(--c-surface)] border border-[var(--c-border)] rounded-lg px-5 py-4 shadow-xl"
        onClick={e => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-4 mb-3">
          <span className="text-[10px] uppercase tracking-widest text-[var(--c-muted)]">
            Discussion topic
          </span>
          <button
            onClick={onClose}
            className="text-[var(--c-muted)] hover:text-[var(--c-secondary)] transition-colors shrink-0 -mt-0.5"
          >
            <X size={14} />
          </button>
        </div>
        <p className="text-[13px] text-[var(--c-body)] leading-relaxed">{topic}</p>
      </div>
    </div>
  )
}

// ── Individual event renderers ──────────────────────────────────────────────

interface EventBlockProps {
  event: SessionEvent
  onReply?: (target: ReplyTarget) => void
  collapsed: boolean
  sessionId?: string
  allEvents: SessionEvent[]
  dir: string
  title: string
}

const EventBlock = memo(function EventBlock({ event, collapsed, sessionId, allEvents, dir, title, onReply }: EventBlockProps) {
  switch (event.type) {
    case 'director': return <div className="my-2 text-xs text-[var(--c-secondary)]">
      Director · {directorLabels[event.action]}{event.name && <> · <bdi>{event.name}</bdi></>}{event.role && <> · <bdi>{event.role}</bdi></>}
    </div>
    case 'tool_activity':         return <ToolActivity event={event} />
    case 'intervention':          return <Intervention event={event} />
    case 'vote_result':           return <VoteResult event={event} />
    case 'session_start':         return <SessionStartBlock event={event} />
    case 'facilitator_framing':   return <FramingBlock event={event} />
    case 'round_start':           return <RoundStartBlock event={event} />
    case 'agent_thinking':        return <ThinkingBlock event={event} />
    case 'agent_response':        return <AgentBlock event={event} collapsed={collapsed} onReply={onReply} />
    case 'round_end':             return null
    case 'round_extraction':      return <ExtractionBlock event={event} />
    case 'review':                return <ReviewBlock event={event} />
    case 'clarification_request': return (
      <ClarificationCard
        event={event}
        sessionId={sessionId}
        allEvents={allEvents}
      />
    )
    case 'clarification_answer':  return null  // shown as part of ClarificationCard history
    case 'synthesis':             return <SynthesisBlock allEvents={allEvents} event={event} dir={dir} title={title} />
    case 'session_end':           return <SessionEndBlock event={event} />
    case 'error':                 return <ErrorBlock message={event.message} />
    default:                      return null
  }
})

function SessionStartBlock({ event }: { event: SessionStartEvent }) {
  return (
    <div className="py-3 border-b border-[var(--c-border-subtle)] mb-1">
      <div className="text-[11px] text-[var(--c-muted)] font-mono mb-1.5">◆ session init</div>
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-[12px] text-[var(--c-secondary)]">
        {event.branch && <strong>Forked after round {event.branch.round}</strong>}
        <span>{event.agents.length} member{event.agents.length !== 1 ? 's' : ''}</span>
        <Dot />
        <span>up to {event.discussion_rounds} round{event.discussion_rounds !== 1 ? 's' : ''}</span>
        <Dot />
        <span>{event.agents.map(a => a.name).join(', ')}</span>
      </div>
    </div>
  )
}

function FramingSkeleton() {
  return (
    <div className="py-4 border-b border-[var(--c-border-subtle)] mb-1 animate-pulse">
      <div className="text-[11px] text-[var(--c-muted)] font-mono mb-2.5">⬡ framing</div>
      <div className="space-y-2 mb-4">
        <div className="h-2.5 w-full rounded bg-[var(--c-border)]" />
        <div className="h-2.5 w-11/12 rounded bg-[var(--c-border)]" />
        <div className="h-2.5 w-4/5 rounded bg-[var(--c-border)]" />
      </div>
      <div className="text-[10px] uppercase tracking-widest text-[var(--c-muted-2)] mb-2">
        Key questions
      </div>
      <div className="space-y-2">
        <div className="h-2.5 w-3/4 rounded bg-[var(--c-border)]" />
        <div className="h-2.5 w-5/6 rounded bg-[var(--c-border)]" />
        <div className="h-2.5 w-2/3 rounded bg-[var(--c-border)]" />
      </div>
    </div>
  )
}

function FramingBlock({ event }: { event: FacilitatorFramingEvent }) {
  return (
    <div className="py-4 border-b border-[var(--c-border-subtle)] mb-1">
      <div className="text-[11px] text-[var(--c-muted)] font-mono mb-2.5">⬡ framing</div>
      <p className="text-[13px] text-[var(--c-body)] leading-relaxed mb-3">{event.definition}</p>
      {event.questions.length > 0 && (
        <div>
          <div className="text-[10px] uppercase tracking-widest text-[var(--c-muted-2)] mb-1.5">
            Key questions
          </div>
          <ul className="space-y-1">
            {event.questions.map((q, i) => (
              <li key={i} className="flex gap-2 text-[12px] text-[var(--c-secondary)]">
                <span className="text-[var(--c-muted)] shrink-0 mt-px">·</span>
                <span>{q}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="mt-3 text-[10px] text-[var(--c-muted)] font-mono">
        {event.model} · {event.tokens}t
      </div>
    </div>
  )
}

function RoundStartBlock({ event }: { event: RoundStartEvent }) {
  return (
    <div className="flex items-center gap-3 py-4">
      <span className="text-[11px] text-[var(--c-muted)] font-mono whitespace-nowrap">
        ▶ round {event.round} · {event.round === 1 ? 'independent proposals' : 'debate'}
      </span>
      <div className="flex-1 border-t border-[var(--c-border-subtle)]" />
    </div>
  )
}

function ThinkingBlock({ event }: { event: AgentThinkingEvent }) {
  return (
    <div className="py-2 ps-3 border-s border-[var(--c-border)] mb-0.5">
      <span className="text-[12px] text-[var(--c-muted-2)]">{event.agent}</span>
      <span className="text-[12px] text-[var(--c-muted)] mx-1.5">—</span>
      <span className="text-[12px] text-[var(--c-muted)]">thinking</span>
      <span className="dot-blink text-[12px] text-[var(--c-muted)]">.</span>
      <span className="dot-blink text-[12px] text-[var(--c-muted)]">.</span>
      <span className="dot-blink text-[12px] text-[var(--c-muted)]">.</span>
    </div>
  )
}

function AgentBlock({ event, collapsed, onReply }: { event: AgentResponseEvent; collapsed: boolean; onReply?: EventBlockProps['onReply'] }) {
  const body = useRef<HTMLDivElement>(null)
  function respond(challenge: boolean) {
    const range = window.getSelection()
    const selection = range && body.current?.contains(range.anchorNode) && body.current.contains(range.focusNode)
      ? range.toString().trim() : undefined
    onReply?.({ response: event, selection, challenge })
  }
  return (
    <div className={`ps-3 border-s-2 border-[var(--c-border)] mb-2 ${collapsed ? 'py-2' : 'py-4'}`}>
      <div className={`flex items-baseline gap-2 ${collapsed ? '' : 'mb-2.5'}`}>
        <span className="text-[13px] font-semibold text-[var(--c-fg)]">{event.agent}</span>
        <span className="text-[12px] text-[var(--c-secondary)]">{event.role}</span>
        <span className="ml-auto text-[10px] text-[var(--c-muted)] font-mono">
          {event.model} · {event.tokens}t
        </span>
      </div>
      {!collapsed && (
        <div ref={body} className="prose-session">
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{event.content}</ReactMarkdown>
        </div>
      )}
      {onReply && <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-[var(--c-secondary)]" onMouseDown={e => e.preventDefault()}>
        <button className="py-1 hover:underline" onClick={() => respond(false)}>Reply</button>
        <button className="py-1 hover:underline" onClick={() => respond(true)}>Challenge claim</button>
        {!collapsed && <span className="text-[11px]">Select text to quote it</span>}
      </div>}
    </div>
  )
}

// ── Clarification card ──────────────────────────────────────────────────────

interface ClarificationCardProps {
  event: ClarificationRequestEvent
  sessionId?: string
  allEvents: SessionEvent[]
}

function ClarificationCard({ event, sessionId, allEvents }: ClarificationCardProps) {
  const [answer, setAnswer] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)

  // Determine if an answer has already been submitted (clarification_answer arrived)
  const answerEvent = allEvents.find(
    e =>
      e.type === 'clarification_answer' &&
      (e as ClarificationAnswerEvent).agent === event.agent &&
      (e as ClarificationAnswerEvent).round === event.round,
  ) as ClarificationAnswerEvent | undefined

  // Determine if the agent has already resumed and finalized (agent_response arrived after this)
  const requestIndex = allEvents.indexOf(event)
  const responseArrived = allEvents
    .slice(requestIndex + 1)
    .some(
      e =>
        e.type === 'agent_response' &&
        (e as AgentResponseEvent).agent === event.agent &&
        (e as AgentResponseEvent).round === event.round,
    )

  async function handleSubmit() {
    if (!sessionId || !answer.trim()) return
    setSubmitting(true)
    setSubmitError(null)
    try {
      await submitClarification(sessionId, answer.trim())
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : 'Failed to submit')
      setSubmitting(false)
    }
    // Keep submitting=true until agent_response arrives (the card will collapse)
  }

  // Once the response has arrived, render a collapsed history record
  if (responseArrived) {
    return (
      <div className="ps-3 border-s-2 border-[var(--c-border)] mb-2 py-2">
        <div className="flex items-baseline gap-2 mb-1">
          <span className="text-[12px] font-medium text-[var(--c-fg)]">{event.agent}</span>
          <span className="text-[10px] font-mono text-[var(--c-muted)]">? clarification</span>
        </div>
        <div className="text-[11px] text-[var(--c-muted-2)] mb-0.5">{event.question}</div>
        {answerEvent && (
          <div className="text-[11px] text-[var(--c-secondary)]">
            <span className="text-[var(--c-muted)] mr-1">↳</span>
            {answerEvent.answer}
          </div>
        )}
      </div>
    )
  }

  // Pending state: render the full interactive clarification card
  return (
    <div className="mb-3 border border-[var(--c-border)] rounded-lg bg-[var(--c-surface)] overflow-hidden">
      {/* Card header */}
      <div className="px-4 pt-3 pb-2 border-b border-[var(--c-border-subtle)]">
        <div className="flex items-center gap-2 mb-0.5">
          <span className="text-[12px] font-semibold text-[var(--c-fg)]">{event.agent}</span>
          <span className="text-[10px] text-[var(--c-muted)] font-mono">{event.role}</span>
          <span className="ml-auto text-[10px] font-mono text-[var(--c-muted)] border border-[var(--c-border)] rounded px-1.5 py-0.5">
            needs clarification
          </span>
        </div>
      </div>

      {/* Question + why */}
      <div className="px-4 py-3">
        <p className="text-[13px] text-[var(--c-body)] leading-relaxed mb-2">
          {event.question}
        </p>
        {event.why_it_matters && (
          <p className="text-[11px] text-[var(--c-muted-2)] leading-relaxed">
            <span className="text-[var(--c-muted)] mr-1">Why this matters:</span>
            {event.why_it_matters}
          </p>
        )}
      </div>

      {/* Answer input */}
      {sessionId && (
        <div className="px-4 pb-3">
          <textarea
            value={answer}
            onChange={e => setAnswer(e.target.value)}
            disabled={submitting || !!answerEvent}
            placeholder="Type your answer…"
            rows={3}
            className="w-full text-[12px] text-[var(--c-fg)] bg-[var(--c-bg)] border border-[var(--c-border)] rounded-md px-3 py-2 resize-none placeholder:text-[var(--c-muted)] focus:outline-none focus:border-[var(--c-muted)] transition-colors disabled:opacity-50"
            onKeyDown={e => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
                e.preventDefault()
                handleSubmit()
              }
            }}
          />
          {submitError && (
            <p className="text-[11px] text-[var(--c-secondary)] mt-1">{submitError}</p>
          )}
          <div className="flex items-center justify-between mt-2">
            <span className="text-[10px] text-[var(--c-muted)]">⌘↵ to submit</span>
            <button
              onClick={handleSubmit}
              disabled={submitting || !answer.trim() || !!answerEvent}
              className="flex items-center gap-1.5 text-[11px] px-3 py-1 rounded border border-[var(--c-border)] text-[var(--c-fg)] hover:border-[var(--c-muted)] hover:text-[var(--c-secondary)] disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              {submitting
                ? <><span className="dot-blink">.</span><span className="dot-blink">.</span><span className="dot-blink">.</span></>
                : <><Send size={11} /><span>Submit</span></>
              }
            </button>
          </div>
        </div>
      )}

      {/* Replay mode: show the recorded answer */}
      {!sessionId && answerEvent && (
        <div className="px-4 pb-3 border-t border-[var(--c-border-subtle)] pt-2">
          <div className="text-[10px] uppercase tracking-widest text-[var(--c-muted)] mb-1">Answer</div>
          <p className="text-[12px] text-[var(--c-secondary)]">{answerEvent.answer}</p>
        </div>
      )}
    </div>
  )
}

function ExtractionBlock({ event }: { event: RoundExtractionEvent }) {
  return (
    <div className="py-3 ms-3 mb-2">
      <div className="text-[10px] text-[var(--c-muted)] font-mono mb-1.5">
        ⊛ round {event.round} — extraction
      </div>
      <p className="text-[12px] text-[var(--c-muted-2)] leading-relaxed mb-2">{event.summary}</p>
      {event.decisions_added.length > 0 && (
        <div className="mb-2">
          <div className="text-[10px] uppercase tracking-widest text-[var(--c-muted)] mb-1">Decisions</div>
          {event.decisions_added.map((d, i) => (
            <div key={i} className="flex gap-2 text-[11px] text-[var(--c-muted-2)] mb-0.5">
              <span className="text-[var(--c-muted)] shrink-0">+</span>
              <span>{d}</span>
            </div>
          ))}
        </div>
      )}
      {event.open_items.length > 0 && (
        <div>
          <div className="text-[10px] uppercase tracking-widest text-[var(--c-muted)] mb-1">Open items</div>
          {event.open_items.map((item, i) => (
            <div key={i} className="flex gap-2 text-[11px] text-[var(--c-muted-2)] mb-0.5">
              <span className="text-[var(--c-muted)] shrink-0">?</span>
              <span>{item}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function ReviewBlock({ event }: { event: ReviewEvent }) {
  return (
    <div className="py-2 flex items-baseline gap-2 mb-1">
      <span className="text-[10px] font-mono text-[var(--c-muted)]">⊹ review</span>
      <span className="text-[var(--c-border)]">—</span>
      <span className="text-[11px] font-medium text-[var(--c-secondary)]">
        {event.decision}
      </span>
      <span className="text-[11px] text-[var(--c-muted)]">{event.reason}</span>
    </div>
  )
}

function SynthesisSkeleton() {
  return (
    <div className="pt-5 mt-2 border-t-2 border-[var(--c-border)]">
      <div className="flex items-center gap-2 mb-4">
        <span className="text-[11px] font-mono text-[var(--c-muted)]">◈ synthesis</span>
        <div className="h-2 w-16 rounded bg-[var(--c-border)] animate-pulse" />
      </div>
      <div className="border border-[var(--c-border)] rounded-lg px-5 py-4 mb-4 bg-[var(--c-surface-deep)] space-y-2.5 animate-pulse">
        <div className="h-4 w-1/2 rounded bg-[var(--c-border)]" />
        <div className="h-2.5 w-full rounded bg-[var(--c-border)]" />
        <div className="h-2.5 w-5/6 rounded bg-[var(--c-border)]" />
        <div className="h-2.5 w-full rounded bg-[var(--c-border)]" />
        <div className="h-2.5 w-4/5 rounded bg-[var(--c-border)]" />
        <div className="mt-3 h-3 w-2/5 rounded bg-[var(--c-border)]" />
        <div className="h-2.5 w-full rounded bg-[var(--c-border)]" />
        <div className="h-2.5 w-3/4 rounded bg-[var(--c-border)]" />
        <div className="h-2.5 w-full rounded bg-[var(--c-border)]" />
        <div className="h-2.5 w-5/6 rounded bg-[var(--c-border)]" />
      </div>
      <div className="space-y-1.5 animate-pulse">
        <div className="h-2.5 w-full rounded bg-[var(--c-border)]" />
        <div className="h-2.5 w-4/5 rounded bg-[var(--c-border)]" />
      </div>
    </div>
  )
}

function SynthesisBlock({ event, dir, title, allEvents }: { allEvents: SessionEvent[]; event: SynthesisEvent; dir: string; title: string }) {
  const [copied, setCopied] = useState(false)
  const deliverableRef = useRef<HTMLDivElement>(null)

  function handleCopy() {
    navigator.clipboard.writeText(event.deliverable).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    })
  }

  function handleDownloadPdf() {
    if (!deliverableRef.current) return
    const slug = title.trim().replace(/[^a-zA-Z0-9؀-ۿ\s-]/g, '').replace(/\s+/g, '-').slice(0, 80)
    const filename = `${slug || 'synthesis'}.pdf`
    const clone = deliverableRef.current.cloneNode(true) as HTMLElement
    clone.setAttribute('dir', dir)
    const pageBreakOptions = { pagebreak: { mode: ['avoid-all', 'css'] } }
    html2pdf()
      .set({
        margin: [12, 14, 12, 14],
        filename,
        html2canvas: { scale: 2, useCORS: true },
        jsPDF: { unit: 'mm', format: 'a4', orientation: 'portrait' },
        ...pageBreakOptions,
      })
      .from(clone)
      .save()
  }

  return (
    <div className="pt-5 mt-2 border-t-2 border-[var(--c-border)]">
      <div className="flex items-center gap-2 mb-4">
        <span className="text-[11px] font-mono text-[var(--c-secondary)]">◈ synthesis</span>
        <span className="text-[11px] text-[var(--c-muted)]">{event.output_type}</span>
        <div className="ml-auto flex items-center gap-1.5">
          <button
            onClick={handleCopy}
            title="Copy to clipboard"
            className="flex items-center gap-1 text-[11px] text-[var(--c-muted)] hover:text-[var(--c-secondary)] border border-[var(--c-border)] rounded px-2 py-0.5 transition-colors"
          >
            {copied ? <Check size={11} /> : <Copy size={11} />}
            <span>{copied ? 'Copied' : 'Copy'}</span>
          </button>
          <button
            onClick={handleDownloadPdf}
            title="Download as PDF"
            className="flex items-center gap-1 text-[11px] text-[var(--c-muted)] hover:text-[var(--c-secondary)] border border-[var(--c-border)] rounded px-2 py-0.5 transition-colors"
          >
            <Download size={11} />
            <span>PDF</span>
          </button>
        </div>
      </div>
      <div className="border border-[var(--c-border)] rounded-lg px-5 py-4 mb-4 bg-[var(--c-surface-deep)]">
        <div ref={deliverableRef} className="prose-session">
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{event.deliverable}</ReactMarkdown>
          {allEvents.map(e => e.type === 'tool_activity' && e.chart && event.deliverable.includes(`[${e.id}]`)
            ? <Chart key={e.id} chart={e.chart} /> : null)}
        </div>
      </div>
      {event.summary && (
        <p className="text-[12px] text-[var(--c-secondary)] leading-relaxed mb-3">{event.summary}</p>
      )}
      {event.key_decisions.length > 0 && (
        <div className="mb-3">
          <div className="text-[10px] uppercase tracking-widest text-[var(--c-muted)] mb-1.5">Key decisions</div>
          {event.key_decisions.map((d, i) => (
            <div key={i} className="flex gap-2 text-[12px] text-[var(--c-secondary)] mb-0.5">
              <span className="text-[var(--c-muted)] shrink-0">·</span>
              <span>{d}</span>
            </div>
          ))}
        </div>
      )}
      {event.open_questions.length > 0 && (
        <div className="mb-3">
          <div className="text-[10px] uppercase tracking-widest text-[var(--c-muted)] mb-1.5">Open questions</div>
          {event.open_questions.map((q, i) => (
            <div key={i} className="flex gap-2 text-[12px] text-[var(--c-muted-2)] mb-0.5">
              <span className="text-[var(--c-muted)] shrink-0">?</span>
              <span>{q}</span>
            </div>
          ))}
        </div>
      )}
      <div className="text-[10px] font-mono text-[var(--c-muted)] mt-2">
        {event.model} · {event.tokens}t
      </div>
    </div>
  )
}

function SessionEndBlock({ event }: { event: SessionEndEvent }) {
  return (
    <div className="py-3 mt-2 text-[11px] text-[var(--c-muted)] font-mono">
      ◆ done · {event.total_rounds} round{event.total_rounds !== 1 ? 's' : ''}
    </div>
  )
}

function ErrorBlock({ message }: { message: string }) {
  return (
    <div className="py-3 px-3 border border-[var(--c-border)] rounded-md bg-[var(--c-surface)] my-2">
      <div className="text-[11px] font-mono text-[var(--c-fg)] mb-1">✗ error</div>
      <div className="text-[12px] text-[var(--c-secondary)]">{message}</div>
    </div>
  )
}

function Dot() {
  return <span className="text-[var(--c-muted)]">·</span>
}
