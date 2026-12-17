import type { AgentResponseEvent, InterventionEvent, ReviewEvent, SessionEvent, VoteResultEvent } from '../types'

// Replay the same ordered log for both live and saved sessions.
export function decisionState(events: SessionEvent[]) {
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
  let review: ReviewEvent | undefined
  for (const event of events) {
    switch (event.type) {
      case 'session_start':
        event.agents.forEach(({ name }) => member(name))
        break
      case 'round_start':
        agents.forEach(agent => { agent.activity = 'Waiting for turn' })
        round = event.round
        break
      case 'facilitator_framing':
        questions = event.questions
        break
      case 'round_extraction':
        event.decisions_added.forEach(item => settled.add(item))
        questions = event.open_items
        break
      case 'synthesis':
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
        if (event.kind === 'constraint') settled.clear()
        if (event.kind === 'vote') pending = true
        break
      case 'vote_result':
        votes.push(event)
        pending = false
        break
    }
  }
  return { round, review, settled: [...settled], questions, agents: [...agents.values()], interventions, votes, pending }
}

export function tally({ ballots }: VoteResultEvent) {
  const counts = new Map<string | null, number>()
  for (const { choice } of ballots) counts.set(choice, (counts.get(choice) ?? 0) + 1)
  return [...counts].sort((a, b) => b[1] - a[1])
}
