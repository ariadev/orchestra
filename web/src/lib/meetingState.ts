import type { AgentResponseEvent, SessionEvent, SessionStatus } from '../types'
import type { Preview } from './preview'

export interface Seat {
  name: string
  role: string
  model: string
  turns: number
  reaction: string
}

// A revision can also mean holding firm. Never infer a change of mind from it.
export function responseSignal(event: AgentResponseEvent) {
  if (event.challenge?.trim()) return 'Challenge'
  if (event.revision?.trim()) return 'Follow-up'
  if (event.proposal?.trim()) return 'Proposal'
  return 'Responded'
}

export function meetingState(events: SessionEvent[]) {
  const seats = new Map<string, Seat>()
  function seat(name: string, role = '', model = '') {
    const member = seats.get(name) ?? { name, role, model, turns: 0, reaction: '' }
    member.role ||= role
    member.model ||= model
    seats.set(name, member)
    return member
  }
  let round = 0
  let paused = false
  function beginRound(number: number) {
    if (round !== number) seats.forEach(member => { member.reaction = '' })
    round = number
  }
  let topic = ''
  let active = ''
  let activity = ''
  let headline = ''
  for (const event of events) {
    switch (event.type) {
      case 'session_start':
        topic = event.topic
        event.agents.forEach(a => seat(a.name, a.role, a.model))
        break
      case 'facilitator_framing':
        headline = event.title || event.definition
        break
      case 'round_start':
        beginRound(event.round)
        active = ''
        break
      case 'director':
        if (event.action === 'invited' && event.name) seat(event.name, event.role)
        if (event.action === 'paused') {
          paused = true
          active = ''
        }
        if (event.action === 'resumed') paused = false
        if (event.action === 'skipped' && event.name) {
          // The first skip can arrive before round_start at a turn boundary.
          if (event.round) beginRound(event.round)
          seat(event.name).reaction = 'Skipped'
        }
        break
      case 'agent_thinking':
      case 'clarification_answer':
        active = event.agent
        seat(active, 'role' in event ? event.role : '')
        activity = 'Thinking'
        break
      case 'tool_activity':
        active = event.agent_name
        seat(active)
        activity = event.status === 'started' ? `Using ${event.tool.replace(/_/g, ' ')}` : 'Thinking'
        break
      case 'agent_response': {
        active = ''
        beginRound(event.round)
        const member = seat(event.agent, event.role, event.model)
        member.turns++
        member.reaction = responseSignal(event)
        headline = event.proposal || event.content
        break
      }
      case 'vote_result':
        for (const ballot of event.ballots) {
          seat(ballot.agent).reaction = ballot.choice ? `Vote: ${ballot.choice}` : 'No choice'
        }
        break
      case 'round_extraction':
        headline = event.summary
        for (const position of event.blocker?.positions ?? []) {
          if (position.stance) seat(position.agent).reaction = `Position: ${position.stance}`
        }
        break
      case 'synthesis':
        headline = event.summary || event.deliverable
        active = ''
        break
      case 'round_end':
      case 'clarification_request':
      case 'error':
      case 'session_end':
        active = ''
        break
    }
  }
  return { seats: [...seats.values()], round, topic, paused, active, activity, headline }
}

const labels: Record<SessionStatus, string> = {
  connecting: 'Connecting', framing: 'Setting the agenda', running: 'In discussion',
  awaiting_clarification: 'Awaiting clarification', synthesizing: 'Preparing the final report',
  done: 'Meeting replay', error: 'Meeting interrupted',
}

export function meetingStage(room: ReturnType<typeof meetingState>, status: SessionStatus, preview: Preview | null) {
  if (room.paused && status === 'running') {
    return { draft: null, speaker: '', activity: '', caption: 'Meeting paused' }
  }
  const draft = status === 'done' || status === 'error' ? null : preview
  const speaker = draft?.stage === 'agent' ? draft.agent : status === 'running' ? room.active : ''
  const activity = draft ? 'Speaking' : room.activity
  const caption = draft ? `${draft.agent} · ${draft.stage === 'agent' ? activity : draft.stage}`
    : speaker ? `${speaker} · ${activity}` : labels[status]
  return { draft, speaker, activity, caption }
}
