import assert from 'node:assert/strict'
import test from 'node:test'
import { collectDraft, draftMarkdown, readReviews, reviewRevision } from '../src/lib/livingDocument.ts'

const round = (round, body) => ({ type: 'round_extraction', round, draft_sections: [{ id: 'venue', title: 'Venue', body }] })
const first = round(1, 'Book Oak.')
const second = round(2, 'Book Elm.')
const final = { type: 'synthesis', deliverable: 'Book Cedar.' }
const section = (events, review = {}) => collectDraft(events, { venue: review }).sections[0]

test('review changes the export explicitly and replay never duplicates a revision', () => {
  const events = [first, second, first, second]
  const draft = section(events)
  assert.equal(draft.versions.length, 2)
  assert.equal(draft.proposed.body, 'Book Elm.')
  for (const accept of [true, false]) {
    const stored = JSON.stringify({ venue: reviewRevision(draft, accept) })
    const replay = collectDraft([...events, final], readReviews(stored))
    assert.equal(replay.final, 'Book Cedar.')
    assert.equal(replay.sections[0].proposed, undefined)
    assert.equal(draftMarkdown('Plan', replay.sections), `# Plan\n\n## Venue\n\nBook ${accept ? 'Elm' : 'Oak'}.\n`)
  }
})

test('only newer rounds can reopen a rejected suggestion', () => {
  const review = reviewRevision(section([first, second]), false)
  assert.equal(section([first, second, round(3, 'Book Elm.')], review).proposed, undefined)
  assert.equal(section([first, second, round(3, 'Book Ash.')], review).proposed.round, 3)
})

test('local edits, locks and unfinished changes survive synthesis and replay', () => {
  const current = { title: 'My heading', body: 'Keep my choice.' }
  for (const review of [{ current, locked: true }, { current, editing: { ...current, body: 'Work in progress' } }]) {
    const { sections } = collectDraft([first, second, final], readReviews(JSON.stringify({ venue: review })))
    assert.deepEqual(sections[0].review, review)
    assert.deepEqual(reviewRevision(sections[0], true), review)
    assert.equal(draftMarkdown('Plan', sections), '# Plan\n\n## My heading\n\nKeep my choice.\n')
  }
})

test('legacy sessions, malformed drafts and invalid storage', () => {
  const old = [{ type: 'round_extraction' }, { ...first, draft_sections: [null, {}, { ...first.draft_sections[0], body: 9 }] }]
  assert.equal(collectDraft(old, {}).sections.length, 0)
  assert.equal(section([...old, final]).current.body, 'Book Cedar.')
  assert.throws(() => readReviews('{"venue":{"current":{}}}'))
})
