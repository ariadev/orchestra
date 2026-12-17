import type { AgentResponseEvent, InterventionEvent, ReviewEvent, SessionEvent, VoteResultEvent } from '../types'

// Replay the same ordered log for both live and saved sessions.
export function decisionState(events: SessionEvent[]) {
  const settled = new Set<string>()
  let questions: string[] = []
  const proposals: AgentResponseEvent[] = []
  const interventions: InterventionEvent[] = []
  const votes: VoteResultEvent[] = []
  let pending = false
  let round = 0
  let review: ReviewEvent | undefined
  for (const event of events) {
    switch (event.type) {
      case 'round_start':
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
      case 'agent_response':
        if (event.proposal || event.argument || event.challenge || event.revision) proposals.push(event)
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
  return { round, review, settled: [...settled], questions, proposals, interventions, votes, pending }
}

export function tally({ ballots }: VoteResultEvent) {
  const counts = new Map<string | null, number>()
  for (const { choice } of ballots) counts.set(choice, (counts.get(choice) ?? 0) + 1)
  return [...counts].sort((a, b) => b[1] - a[1])
}
