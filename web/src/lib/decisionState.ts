import type { AgentResponseEvent, InterventionEvent, ReviewEvent, RoundExtractionEvent, SessionEvent, ToolActivityEvent, VoteResultEvent } from '../types'

// Replay the same ordered log for both live and saved sessions.
export function decisionState(events: SessionEvent[]) {
  const history: RoundExtractionEvent[] = []
  let snapshot: RoundExtractionEvent | undefined
  let finalized = false
  const settled = new Set<string>()
  let questions: string[] = []
  const agents = new Map<string, { name: string; activity: string; responses: AgentResponseEvent[] }>()
  function member(name: string) {
    if (!agents.has(name)) agents.set(name, { name, activity: 'Waiting', responses: [] })
    return agents.get(name)!
  }
  const interventions: InterventionEvent[] = []
  const votes: VoteResultEvent[] = []
  let pending = false
  let round = 0
  function beginRound(number: number) {
    if (number === round) return
    agents.forEach(agent => { agent.activity = 'Waiting for turn' })
    round = number
  }
  let review: ReviewEvent | undefined
  for (const event of events) {
    switch (event.type) {
      case 'session_start':
        event.agents.forEach(({ name }) => member(name))
        break
      case 'director':
        if (event.action === 'invited' && event.name) member(event.name).activity = 'Joined'
        if (event.action === 'skipped' && event.name) {
          if (event.round) beginRound(event.round)
          member(event.name).activity = 'Skipped'
        }
        break
      case 'round_start':
        beginRound(event.round)
        break
      case 'facilitator_framing':
        questions = event.questions
        break
      case 'round_extraction':
        history.unshift(event)
        snapshot = event
        event.decisions_added.forEach(item => settled.add(item))
        questions = event.open_items
        break
      case 'synthesis':
        finalized = true
        snapshot = undefined
        settled.clear()
        event.key_decisions.forEach(item => settled.add(item))
        questions = event.open_questions
        break
      case 'agent_thinking':
      case 'clarification_answer':
        member(event.agent).activity = 'Thinking'
        break
      case 'clarification_request':
        member(event.agent).activity = 'Awaiting clarification'
        break
      case 'tool_activity':
        member(event.agent_name).activity = event.status === 'started'
          ? `Using ${event.tool.replace(/_/g, ' ')}` : 'Thinking'
        break
      case 'agent_response': {
        const agent = member(event.agent)
        agent.activity = 'Responded'
        agent.responses.unshift(event)
        break
      }
      case 'round_end':
        agents.forEach(agent => { agent.activity = 'Round complete' })
        break
      case 'review':
        review = event
        break
      case 'intervention':
        interventions.push(event)
        if (event.kind === 'constraint') {
          settled.clear()
          snapshot = undefined
        }
        if (event.kind === 'vote') pending = true
        break
      case 'vote_result':
        votes.push(event)
        pending = false
        break
    }
  }
  return { history, snapshot, finalized, round, review, settled: [...settled], questions, agents: [...agents.values()], interventions, votes, pending }
}

export function tally({ ballots }: VoteResultEvent) {
  const counts = new Map<string | null, number>()
  for (const { choice } of ballots) counts.set(choice, (counts.get(choice) ?? 0) + 1)
  return [...counts].sort((a, b) => b[1] - a[1])
}

export type BoardState = ReturnType<typeof decisionState>

// A missing position means unknown, not an explicit decision to abstain.
export function stanceGroups({ snapshot, agents }: BoardState) {
  const positions = new Map(snapshot?.blocker?.positions.map(p => [p.agent, p.stance]))
  const groups = new Map<string | null | undefined, string[]>()
  for (const { name } of agents) {
    const stance = positions.get(name)
    const names = groups.get(stance) ?? []
    names.push(name)
    groups.set(stance, names)
  }
  return [...groups]
}

export function citedEvidence(response: AgentResponseEvent, events: SessionEvent[]) {
  const text = [response.content, response.proposal, response.argument, response.tradeoff, response.challenge, response.revision].join(' ')
  const ids = new Set([...text.matchAll(/\[(E\d+)\]/g)].map(match => match[1]))
  return events.filter((event): event is ToolActivityEvent => event.type === 'tool_activity'
    && event.status === 'success' && event.round <= response.round && ids.has(event.id))
}
