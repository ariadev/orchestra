import type { SessionEvent } from '../types'

export const draftKey = (sessionId: string) => `orchestra:draft:v1:${sessionId}`

export interface Copy { title: string; body: string }
interface Version extends Copy { round: number }
export interface Review {
  current?: Copy
  editing?: Copy
  locked?: boolean
  reviewed?: number
  verdict?: 'Accepted' | 'Rejected'
}
export type Reviews = Record<string, Review>

export interface Section {
  id: string
  versions: Version[]
  current: Copy
  proposed?: Version
  review: Review
}

// Model drafts are immutable event history. Only the user's choices are stored locally.
export function collectDraft(events: SessionEvent[], reviews: Reviews) {
  const history = new Map<string, Version[]>()
  let final = ''
  for (const event of events) {
    if (event.type === 'synthesis') final = event.deliverable.trim()
    if (event.type !== 'round_extraction' || !Array.isArray(event.draft_sections)) continue
    for (const row of event.draft_sections) {
      if (!row || typeof row.id !== 'string' || !/^[a-z0-9][a-z0-9_-]{0,63}$/.test(row.id)
        || typeof row.title !== 'string' || !row.title.trim() || typeof row.body !== 'string' || !row.body.trim()) continue
      const versions = history.get(row.id) ?? []
      const last = versions[versions.length - 1]
      if (last && (last.round >= event.round || (last.title === row.title && last.body === row.body))) continue
      versions.push({ round: event.round, title: row.title, body: row.body })
      history.set(row.id, versions)
    }
  }
  // Older sessions have only a synthesis. Never merge by guessing heading matches.
  if (!history.size && final) history.set('$final', [{ round: 0, title: '', body: final }])
  const sections: Section[] = []
  for (const [id, versions] of history) {
    const review = Object.prototype.hasOwnProperty.call(reviews, id) ? reviews[id] : {}
    const current = review.current ?? versions[0]
    const latest = versions[versions.length - 1]
    const changed = latest.title !== current.title || latest.body !== current.body
    const proposed = changed && latest.round > (review.reviewed ?? versions[0].round) ? latest : undefined
    sections.push({ id, versions, current, proposed, review })
  }
  return { sections, final: history.has('$final') ? '' : final }
}

export function reviewRevision(section: Section, accept: boolean): Review {
  const { review, proposed } = section
  if (review.locked || review.editing || !proposed) return review
  return {
    ...review, current: accept ? proposed : section.current, reviewed: proposed.round,
    verdict: accept ? 'Accepted' : 'Rejected',
  }
}

export function draftMarkdown(title: string, sections: Section[]) {
  return [title && `# ${title}`, ...sections.map(({ current }) =>
    current.title ? `## ${current.title}\n\n${current.body}` : current.body,
  )].filter(Boolean).join('\n\n') + '\n'
}

export function readReviews(raw: string | null): Reviews {
  if (!raw) return {}
  const data = JSON.parse(raw)
  const valid = (value?: Copy) => value === undefined || (value && typeof value.title === 'string' && typeof value.body === 'string')
  if (!data || typeof data !== 'object' || Array.isArray(data)
    || !Object.values<Review>(data).every(r => r && typeof r === 'object' && valid(r.current) && valid(r.editing)
      && (r.verdict === undefined || r.verdict === 'Accepted' || r.verdict === 'Rejected')
      && (r.reviewed === undefined || Number.isInteger(r.reviewed)))) throw new Error('Invalid draft')
  return data
}
