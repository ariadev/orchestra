export type ModelId = 'gpt-5.4' | 'gpt-5.4-mini' | 'gpt-5.4-nano'

export type OutputType =
  | 'general'
  | 'content'
  | 'technical_report'
  | 'product_spec'
  | 'strategy'
  | 'decision_brief'

export type ResponseStyle = 'normal' | 'concise' | 'detailed'

export type Language = 'english' | 'persian'

export interface CodexChoice {
  codex_model?: string | null
  codex_effort?: string | null
}

export interface AgentConfig extends CodexChoice {
  id: string
  name: string
  role: string
  persona: string
  model: ModelId
}

export interface SessionConfig extends CodexChoice {
  topic: string
  agents: AgentConfig[]
  discussion_rounds: number
  output_type: OutputType
  response_style: ResponseStyle
  language: Language
}

// ── Events ───────────────────────────────────────────────────────────────────

export interface SessionStartEvent {
  type: 'session_start'
  branch?: { parent_session_id: string; round: number; direction: string }
  topic: string
  agents: Array<{ name: string; role: string; model: string }>
  discussion_rounds: number
  ts: string
}

export interface FacilitatorFramingEvent {
  type: 'facilitator_framing'
  title?: string
  definition: string
  questions: string[]
  output_type: string
  model: string
  tokens: number
  ts: string
}

export interface RoundStartEvent {
  type: 'round_start'
  round: number
  ts: string
}

export interface AgentThinkingEvent {
  type: 'agent_thinking'
  agent: string
  role: string
  ts: string
}

export interface AgentResponseEvent {
  type: 'agent_response'
  agent: string
  role: string
  content: string
  // These fields are absent from older replays.
  proposal?: string
  argument?: string
  tradeoff?: string
  challenge?: string
  revision?: string
  round: number
  model: string
  tokens: number
  ts: string
}

export interface DirectorEvent {
  type: 'director'
  action: 'pause_requested' | 'paused' | 'resumed' | 'skip_requested' | 'skipped' | 'invite_requested' | 'invited' | 'expired'
  name?: string
  role?: string
  round?: number
  ts: string
}

export interface InterventionEvent {
  type: 'intervention'
  kind: 'challenge' | 'constraint' | 'reply' | 'vote'
  text: string
  ts: string
}

export interface VoteResultEvent {
  type: 'vote_result'
  round: number
  ballots: Array<{ agent: string; choice: string | null; reason: string }>
  ts: string
}

export interface RoundEndEvent {
  type: 'round_end'
  round: number
  ts: string
}

export interface RoundExtractionEvent {
  type: 'round_extraction'
  draft_sections?: Array<{ id: string; title: string; body: string }>
  round: number
  summary: string
  decisions_added: string[]
  items_resolved: string[]
  items_added: string[]
  open_items: string[]
  blocker?: {
    question: string
    impact: string
    resolution: string
    positions: Array<{ agent: string; stance: string | null }>
  }
  ts: string
}

export interface ReviewEvent {
  type: 'review'
  decision: 'continue' | 'synthesize'
  reason: string
  round: number
  ts: string
}

export interface ClarificationRequestEvent {
  type: 'clarification_request'
  agent: string
  role: string
  question: string
  why_it_matters: string
  round: number
  ts: string
}

export interface ClarificationAnswerEvent {
  type: 'clarification_answer'
  agent: string
  question: string
  answer: string
  round: number
  ts: string
}

export interface SynthesisEvent {
  type: 'synthesis'
  output_type: string
  deliverable: string
  summary: string
  key_decisions: string[]
  open_questions: string[]
  model: string
  tokens: number
  ts: string
}

export interface SessionEndEvent {
  type: 'session_end'
  total_rounds: number
  ts: string
}

export interface ErrorEvent {
  type: 'error'
  message: string
  ts: string
}

export interface SessionUsage {
  calls: number
  missing_calls: number
  input_tokens: number
  output_tokens: number
  total_tokens: number
  cached_input_tokens: number
  missing_cache_calls: number
}

export type SessionEvent = { usage?: SessionUsage } & (
  | SessionStartEvent
  | FacilitatorFramingEvent
  | RoundStartEvent
  | AgentThinkingEvent
  | ToolActivityEvent
  | AgentResponseEvent
  | RoundEndEvent
  | RoundExtractionEvent
  | InterventionEvent
  | DirectorEvent
  | VoteResultEvent
  | ReviewEvent
  | ClarificationRequestEvent
  | ClarificationAnswerEvent
  | SynthesisEvent
  | SessionEndEvent
  | ErrorEvent
)

export type SessionStatus =
  | 'connecting'
  | 'framing'
  | 'running'
  | 'awaiting_clarification'
  | 'synthesizing'
  | 'done'
  | 'error'

// ── Saved sessions ────────────────────────────────────────────────────────────

export interface SavedSessionSummary {
  id: string
  fork_round?: number | null
  name: string
  topic: string
  status: 'done' | 'error'
  created_at: string
  agent_count: number
  discussion_rounds: number
  output_type: string
  language?: string
}

export interface SavedSession extends SavedSessionSummary {
  config: {
    agents: Array<{ name: string; role: string; persona: string; model: string }>
    output_type: string
    discussion_rounds: number
    response_style?: string
    language?: string
  }
  events: SessionEvent[]
}

export interface ToolOptions {
  enabled: boolean
  web: boolean
  analysis: boolean
  max_per_turn: number
  max_per_session: number
  documents: { name: string; data: string }[]
}

export interface ToolActivityEvent {
  type: 'tool_activity'
  id: string
  agent_name: string
  round: number
  tool: string
  query: string
  status: 'started' | 'success' | 'error'
  content?: string
  source?: string
  chart?: { labels: string[]; values: number[]; title: string }
  ts: string
}
