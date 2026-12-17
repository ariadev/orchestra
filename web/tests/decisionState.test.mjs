import assert from 'node:assert/strict'
import test from 'node:test'
import { citedEvidence, decisionState, stanceGroups, tally } from '../src/lib/decisionState.ts'

test('director skips before round start and new seats are reflected in the board', () => {
  const board = decisionState([
    { type: 'session_start', agents: [{ name: 'A' }, { name: 'B' }] },
    { type: 'director', action: 'skipped', name: 'A', round: 1 },
    { type: 'round_start', round: 1 },
    { type: 'director', action: 'invited', name: 'C', round: 1 },
  ])
  assert.deepEqual(board.agents.map(a => [a.name, a.activity]), [
    ['A', 'Skipped'], ['B', 'Waiting for turn'], ['C', 'Joined'],
  ])
})

test('latest open questions replace resolved ones while decisions accumulate', () => {
  const events = [
    { type: 'facilitator_framing', questions: ['Scope?'] },
    { type: 'round_extraction', decisions_added: ['Pilot'], open_items: ['Budget?'] },
    { type: 'round_extraction', decisions_added: ['Pilot', 'Cap costs'], open_items: [] },
  ]
  assert.deepEqual(decisionState(events).questions, [])
  assert.deepEqual(decisionState(events).settled, ['Pilot', 'Cap costs'])
  events.push({ type: 'synthesis', key_decisions: ['Pilot'], open_questions: ['When?'] })
  assert.deepEqual(decisionState(events).questions, ['When?'])
})

test('intervening does not clear a pending vote, only a result does', () => {
  const events = [
    { type: 'intervention', kind: 'vote', text: '' },
    { type: 'intervention', kind: 'constraint', text: 'No new spending' },
  ]
  assert.equal(decisionState(events).pending, true)
  const result = { type: 'vote_result', ballots: [null, 'A', 'A'].map(choice => ({ choice })) }
  const board = decisionState([...events, result])
  assert.equal(board.pending, false)
  assert.deepEqual(board.interventions, events)
  assert.deepEqual(tally(board.votes[0]), [['A', 2], [null, 1]])
})

test('agent histories keep earlier rounds newest first and isolate legacy responses', () => {
  const first = { type: 'agent_response', agent: 'Alex', round: 1, proposal: 'Pilot', argument: 'Cheap' }
  const next = { ...first, round: 2, revision: 'Smaller pilot' }
  const old = { type: 'agent_response', agent: 'Jo', round: 1, content: 'Old' }
  const board = decisionState([first, old, next])
  assert.deepEqual(board.agents.map(a => a.responses), [[next, first], [old]])
})

test('activity follows each turn and resets without losing history', () => {
  const events = [
    { type: 'session_start', agents: [{ name: 'Jo' }, { name: 'Alex' }] },
    { type: 'round_start', round: 1 },
    { type: 'agent_thinking', agent: 'Alex' },
  ]
  const activity = () => decisionState(events).agents.map(a => a.activity)
  assert.deepEqual(activity(), ['Waiting for turn', 'Thinking'])
  events.push({ type: 'clarification_request', agent: 'Alex' })
  assert.equal(activity()[1], 'Awaiting clarification')
  events.push({ type: 'clarification_answer', agent: 'Alex' })
  assert.equal(activity()[1], 'Thinking')
  const tool = { type: 'tool_activity', agent_name: 'Alex', tool: 'web_search', status: 'started' }
  events.push(tool)
  assert.equal(activity()[1], 'Using web search')
  events.push({ ...tool, status: 'success' })
  assert.equal(activity()[1], 'Thinking')
  events.push({ type: 'agent_response', agent: 'Alex', round: 1, proposal: 'Pilot' })
  assert.equal(activity()[1], 'Responded')
  events.push({ type: 'round_start', round: 2 })
  assert.equal(activity()[1], 'Waiting for turn')
  assert.equal(decisionState(events).agents[1].responses.length, 1)
})

test('a constraint reopens old choices and synthesis replaces provisional wording', () => {
  const events = [
    { type: 'round_extraction', decisions_added: ['Pine'], open_items: [] },
    { type: 'intervention', kind: 'constraint', text: 'Must seat 27' },
  ]
  assert.deepEqual(decisionState(events).settled, [])
  events.push({ type: 'round_extraction', decisions_added: ['Oak'], open_items: [] })
  events.push({ type: 'synthesis', key_decisions: ['Book Oak'], open_questions: [] })
  assert.deepEqual(decisionState(events).settled, ['Book Oak'])
})

test('stance groups distinguish alignment, explicit indecision and missing information', () => {
  const agents = ['A', 'B', 'C', 'D'].map(name => ({ name }))
  const positions = [{ agent: 'A', stance: 'Pilot' }, { agent: 'B', stance: 'Pilot' }, { agent: 'C', stance: null }]
  const round = { type: 'round_extraction', round: 1, decisions_added: [], open_items: ['How?'], blocker: { positions } }
  const events = [{ type: 'session_start', agents }, round]
  assert.deepEqual(stanceGroups(decisionState(events)), [['Pilot', ['A', 'B']], [null, ['C']], [undefined, ['D']]])
  events.push({ type: 'intervention', kind: 'constraint', text: 'No pilots' })
  assert.equal(decisionState(events).snapshot, undefined)
  const next = { ...round, round: 2, blocker: undefined, open_items: [] }
  events.push(next, { type: 'synthesis', key_decisions: [], open_questions: [] })
  const board = decisionState(events)
  assert.equal(board.snapshot, undefined)
  assert.deepEqual(board.history, [next, round])
})

test('comparison only shows cited successful evidence available by the proposal round', () => {
  const source = { type: 'tool_activity', id: 'E1', status: 'success', round: 1 }
  const sources = [source, { ...source, id: 'E2', status: 'error' }, { ...source, id: 'E3', round: 3 }, { ...source, id: 'E4' }]
  assert.deepEqual(citedEvidence({ round: 2, tradeoff: 'Cost [E1]', content: '[E1] [E2] [E3]' }, sources), [source])
})
