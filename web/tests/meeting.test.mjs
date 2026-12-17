import assert from 'node:assert/strict'
import test from 'node:test'
import { meetingStage, meetingState } from '../src/lib/meetingState.ts'

const start = { type: 'session_start', topic: 'Pilot', agents: [{ name: 'Ada', role: 'Lead' }, { name: 'Ben' }] }
const turn = { type: 'agent_response', agent: 'Ada', content: 'I agree', round: 1 }
const draft = { stage: 'agent', agent: 'Ada', text: 'Some draft text' }

test('thinking, tools and live speech give way to a committed turn', () => {
  const events = [start, { type: 'agent_thinking', agent: 'Ada' }]
  assert.equal(meetingStage(meetingState(events), 'running', null).caption, 'Ada · Thinking')
  events.push({ type: 'tool_activity', status: 'started', agent_name: 'Ada', tool: 'web_search' })
  assert.equal(meetingState(events).activity, 'Using web search')
  assert.equal(meetingStage(meetingState(events), 'running', draft).caption, 'Ada · Speaking')
  const final = meetingState([...events, turn])
  assert.equal(final.active, '')
  assert.equal(final.seats[0].turns, 1)
  assert.equal(final.headline, turn.content)
})

test('legacy text never implies agreement, and reaction labels come from structured data', () => {
  const signals = events => meetingState([start, turn, ...events]).seats.map(s => s.reaction)
  assert.deepEqual(signals([]), ['Responded', ''])
  assert.deepEqual(signals([{ ...turn, challenge: 'Costs?' }]), ['Challenge', ''])
  assert.deepEqual(signals([{ ...turn, revision: 'I held firm' }]), ['Follow-up', ''])
  assert.deepEqual(signals([{ type: 'vote_result', ballots: [{ agent: 'Ben', choice: 'Pilot' }] }]), ['Responded', 'Vote: Pilot'])
  assert.deepEqual(signals([{ type: 'round_extraction', blocker: { positions: [{ agent: 'Ben', stance: null }] } }]), ['Responded', ''])
  assert.deepEqual(signals([{ type: 'round_start', round: 2 }]), ['', ''])
})

test('only confirmed invites add seats, and first-turn skips survive round start', () => {
  const invite = { type: 'director', name: 'Cy', role: 'Expert', action: 'invite_requested' }
  assert.equal(meetingState([start, invite]).seats.length, 2)
  const events = [start, turn, invite, { ...invite, action: 'invited' },
    { type: 'director', action: 'skipped', name: 'Ada', round: 2 }, { type: 'round_start', round: 2 },
    { ...turn, agent: 'Cy', model: 'test', round: 2 }]
  const { seats } = meetingState(events)
  assert.equal(seats.length, 3)
  assert.equal(seats[0].reaction, 'Skipped')
  assert.equal(seats[2].role, 'Expert')
  assert.equal(seats[2].model, 'test')
})

test('paused rooms, completed replays and errors never show stale speech', () => {
  const room = meetingState([start, { type: 'agent_thinking', agent: 'Ada' }])
  for (const status of ['done', 'error']) {
    const stage = meetingStage(room, status, draft)
    assert.equal(stage.draft, null)
    assert.equal(stage.speaker, '')
  }
  const paused = meetingState([start, { type: 'director', action: 'paused' }])
  assert.equal(meetingStage(paused, 'running', draft).caption, 'Meeting paused')
})
