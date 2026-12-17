import assert from 'node:assert/strict'
import test from 'node:test'
import { decisionState, tally } from '../src/lib/decisionState.ts'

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

test('structured responses retain earlier proposals, ignoring legacy text-only events', () => {
  const first = { type: 'agent_response', agent: 'Alex', proposal: 'Pilot', argument: 'Cheap' }
  const next = { ...first, revision: 'Smaller pilot' }
  const board = decisionState([{ type: 'agent_response', content: 'Old' }, first, next])
  assert.deepEqual(board.proposals, [first, next])
})
