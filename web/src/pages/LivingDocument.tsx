import { memo, useState } from 'react'
import { Check, Download, FilePenLine, Lock, MessageSquarePlus, Pencil, Unlock, X } from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { SessionEvent } from '../types'
import { intervene } from '../lib/api'
import { collectDraft, draftKey, draftMarkdown, readReviews, reviewRevision } from '../lib/livingDocument'
import type { Copy, Review, Reviews, Section } from '../lib/livingDocument'

interface Props { events: SessionEvent[]; sessionId: string; active: boolean; title: string }
const button = 'inline-flex items-center gap-1.5 rounded-md border border-[var(--c-border)] px-2.5 py-1.5 text-xs hover:text-[var(--c-fg)] hover:bg-[var(--c-surface)] disabled:opacity-50 disabled:cursor-not-allowed'
const primary = 'inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs bg-[var(--c-inv-bg)] text-[var(--c-inv-fg)] disabled:opacity-50'
const field = 'w-full rounded-md border border-[var(--c-border)] bg-[var(--c-bg)] p-2 text-sm text-[var(--c-fg)]'
const muted = 'text-xs text-[var(--c-secondary)]'

function Content({ copy }: { copy: Copy }) {
  return <div dir="auto">
    {copy.title && <h3 className="font-semibold mb-2 text-[var(--c-fg)]">{copy.title}</h3>}
    <div className="prose-session"><ReactMarkdown remarkPlugins={[remarkGfm]} disallowedElements={['img']}>{copy.body}</ReactMarkdown></div>
  </div>
}

function Direction({ sessionId, current }: { sessionId: string; current: Copy }) {
  const [open, setOpen] = useState(false)
  const [kind, setKind] = useState<'challenge' | 'constraint'>('challenge')
  const [request, setRequest] = useState('')
  const [share, setShare] = useState(false)
  const [message, setMessage] = useState('')
  const [sending, setSending] = useState(false)
  const prefix = `Regarding draft section “${current.title || 'Deliverable'}”:\n` +
    (share ? `Organizer's current copy:\n${current.body}\n\n` : '') + 'Request: '
  async function send() {
    setSending(true)
    try {
      await intervene(sessionId, kind, prefix + request.trim())
      setMessage('Sent to the team')
      setRequest('')
      setShare(false)
      setOpen(false)
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Could not send. Please retry.')
    } finally { setSending(false) }
  }
  return <>
    <button className={button} aria-expanded={open} disabled={sending} onClick={() => { setOpen(!open); setMessage('') }}>
      <MessageSquarePlus size={13} /> Request improvement
    </button>
    {open && <fieldset disabled={sending} className="w-full min-w-0 space-y-2">
      <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={share} onChange={e => setShare(e.target.checked)} />Include current section text</label>
      <textarea className={field} dir="auto" aria-label="Requested improvement" placeholder="What should the team change or preserve?" value={request}
        onChange={e => setRequest(e.target.value)} maxLength={1500} />
      <div className="flex gap-2 flex-wrap">
        {(['challenge', 'constraint'] as const).map(value => <button key={value} aria-pressed={kind === value}
          className={`${button} capitalize aria-pressed:bg-[var(--c-surface)]`} onClick={() => setKind(value)}>{value}</button>)}
        <button className={primary} disabled={!request.trim() || prefix.length + request.length > 1500} onClick={send}>Send to team</button>
      </div>
      <p className={muted}>{prefix.length + request.length}/1500 · {share ? 'Shares the section with the team.' : 'Sends the heading and request only.'} Constraints are binding for the discussion.</p>
      {prefix.length + request.length > 1500 && <p role="alert" className="text-xs text-[var(--c-error)]">Shorten your request or uncheck the section and paste only the relevant excerpt.</p>}
    </fieldset>}
    {message && <span role="status" className={muted}>{message}</span>}
  </>
}

function DraftSection({ section, change, sessionId }: { section: Section; change: (review: Review) => void; sessionId?: string }) {
  const { current, versions, proposed, review } = section
  const { editing, locked } = review
  const origin = versions[0].round
  return <article className="space-y-4 border-b border-[var(--c-border)] py-6">
    <div className={`${muted} flex items-center gap-2 flex-wrap`}>
      {origin ? `Started in round ${origin}` : 'From final synthesis'}
      {review.verdict && <span>· {review.verdict} round {review.reviewed}</span>}
      {review.current && !review.verdict && <span>· Edited</span>}
      {locked && <span className="inline-flex items-center gap-1"><Lock size={12} /> Locked</span>}
    </div>
    {editing ? <div className="space-y-2">
      <input aria-label="Section heading" dir="auto" placeholder="Heading" className={field} maxLength={160} value={editing.title}
        onChange={e => change({ ...review, editing: { ...editing, title: e.target.value } })} />
      <textarea aria-label="Section Markdown" dir="auto" rows={10} className={`${field} font-mono`} value={editing.body}
        onChange={e => change({ ...review, editing: { ...editing, body: e.target.value } })} />
      <div className="flex gap-2">
        <button className={primary} disabled={!editing.body.trim() || (!!origin && !editing.title.trim())}
          onClick={() => change({ ...review, current: editing, editing: undefined, verdict: undefined })}>Save changes</button>
        <button className={button} onClick={() => change({ ...review, editing: undefined })}>Cancel</button>
      </div>
    </div> : <>
      <Content copy={current} />
      <div className="flex items-center flex-wrap gap-2">
        {!locked && <button className={button} onClick={() => change({ ...review, editing: current })}><Pencil size={13} /> Edit</button>}
        <button className={button} onClick={() => change({ ...review, locked: !locked })}>
          {locked ? <><Unlock size={13} /> Unlock</> : <><Lock size={13} /> Lock</>}
        </button>
        {sessionId && !locked && <Direction sessionId={sessionId} current={current} />}
      </div>
    </>}
    {proposed && <div className="space-y-3 rounded-lg bg-[var(--c-surface)] p-4">
      <div className={muted}>Proposed revision · Round {proposed.round}</div>
      <Content copy={proposed} />
      {locked || editing ? <p className={muted}>{locked ? 'Unlock' : 'Finish editing'} to review this suggestion.</p> :
        <div className="flex gap-2">
          <button className={primary} onClick={() => change(reviewRevision(section, true))}><Check size={14} /> Accept</button>
          <button className={button} onClick={() => change(reviewRevision(section, false))}><X size={14} /> Reject</button>
        </div>}
    </div>}
    {(versions.length > 1 || review.current) && <details>
      <summary className={`${muted} cursor-pointer`}>Team draft history ({versions.length})</summary>
      {versions.map(v => <div key={v.round} className="mt-3 border-l-2 border-[var(--c-border)] pl-4">
        <p className={`${muted} mb-2`}>{v.round ? `Round ${v.round}` : 'Original synthesis'}</p><Content copy={v} />
      </div>)}
    </details>}
  </article>
}

function download(title: string, sections: Section[]) {
  const url = URL.createObjectURL(new Blob([draftMarkdown(title, sections)], { type: 'text/markdown;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `${title.replace(/[^\p{L}\p{N} -]/gu, '').trim().slice(0, 80) || 'Orchestra'}-draft.md`
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export const LivingDocument = memo(function LivingDocument(props: Props) {
  return <Workspace key={props.sessionId} {...props} />
})

function Workspace({ events, sessionId, active, title }: Props) {
  const key = draftKey(sessionId)
  const [state, setState] = useState<{ reviews: Reviews; failed: boolean }>(() => {
    try { return { reviews: readReviews(localStorage.getItem(key)), failed: false } }
    catch { return { reviews: {}, failed: true } }
  })
  function update(id: string, review: Review) {
    const reviews = { ...state.reviews, [id]: review }
    let failed = false
    try { localStorage.setItem(key, JSON.stringify(reviews)) } catch { failed = true }
    setState({ reviews, failed })
  }
  const { sections, final } = collectDraft(events, state.reviews)
  const editing = sections.some(s => s.review.editing)
  const pending = sections.filter(s => s.proposed).length
  return <div className="min-h-0 flex-1 overflow-y-auto text-[var(--c-body)] [overflow-wrap:anywhere]">
    <div className="mx-auto max-w-3xl px-5 pb-12">
      <header className="sticky top-0 z-10 py-4 bg-[var(--c-bg)] border-b border-[var(--c-border)] space-y-2">
        <div className="flex items-center gap-3 flex-wrap">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-[var(--c-fg)]"><FilePenLine size={16} /> Living document</h2>
          {!!pending && <span className={muted}>{pending} to review</span>}
          <button className={`${primary} ml-auto`} disabled={!sections.length || editing} onClick={() => download(title, sections)}>
            <Download size={14} /> Export Markdown
          </button>
        </div>
        {state.failed ? <p role="alert" className="text-xs text-[var(--c-warn)]">Local storage unavailable. Export before leaving.</p> :
          <p className={muted}>{editing ? 'Save or cancel edits to export.' : 'Edits stay in this browser. Only accepted revisions appear in exports.'}</p>}
      </header>
      {final && <details className="mt-4 rounded-lg border border-[var(--c-border)] p-3">
        <summary className="text-xs cursor-pointer">View final synthesis · Your draft is unchanged</summary>
        <div className="mt-4"><Content copy={{ title: '', body: final }} /></div>
      </details>}
      {sections.length ? <h1 className="text-xl font-semibold mt-6 text-[var(--c-fg)]" dir="auto">{title}</h1> :
        <p className={`${muted} py-12 text-center`}>{active ? 'Sections will appear as the team completes each round.' : 'No draft was produced for this session.'}</p>}
      {sections.map(section => <DraftSection key={section.id} section={section} change={review => update(section.id, review)}
        sessionId={active && !final && section.id !== '$final' ? sessionId : undefined} />)}
    </div>
  </div>
}
