import assert from 'node:assert/strict'
import test from 'node:test'
import { nextPreview } from '../src/lib/preview.ts'

const delta = (delta, stage = 'agent', agent = 'Ada') => ({ type: 'answer_delta', stage, agent, delta })

test('preview keeps whitespace across chunks and incidental activity', () => {
  const draft = [delta('hello'), { type: 'tool_activity' }, delta(' '), { type: 'intervention' },
    { type: 'director', action: 'pause_requested' }, delta('دنیا\n')]
    .reduce(nextPreview, null)
  assert.deepEqual(draft, { agent: 'Ada', stage: 'agent', text: 'hello دنیا\n' })
  assert.equal(nextPreview(draft, delta('new', 'agent', 'Ben')).text, 'new')
  assert.equal(nextPreview(draft, delta('summary', 'synthesis')).text, 'summary')
})

test('completed answers, clarifications and terminal events discard partial output', () => {
  for (const [stage, completed] of [['agent', 'agent_response'], ['framing', 'facilitator_framing'], ['synthesis', 'synthesis']]) {
    const draft = nextPreview(null, delta('partial', stage))
    for (const type of [completed, 'clarification_request', 'error', 'session_end', 'round_start']) {
      assert.equal(nextPreview(draft, { type }), null)
    }
  }
})
