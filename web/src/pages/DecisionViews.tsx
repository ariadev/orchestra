import { GitFork } from 'lucide-react'
import { citedEvidence, stanceGroups, type BoardState } from '../lib/decisionState'
import type { AgentResponseEvent, SessionEvent } from '../types'
import { ToolActivity } from './Tools'

const panel = 'mb-3 rounded-lg border border-[var(--c-border)] p-3 text-xs leading-relaxed text-[var(--c-body)]'
const heading = 'font-semibold text-[var(--c-fg)]'
const muted = 'text-[11px] text-[var(--c-secondary)]'

export function Consensus({ board }: { board: BoardState }) {
  const { snapshot, finalized, questions, settled } = board
  const blocker = snapshot?.blocker
  if (!blocker) {
    if (!finalized && !snapshot) return null
    return <section className={panel}>
      <h3 className={heading}>{finalized ? 'Final review' : `Round ${snapshot?.round} review`} · {questions.length} open</h3>
      <p dir="auto" className="mt-1">{questions[0] ?? settled[0] ?? snapshot?.summary}</p>
    </section>
  }
  return (
    <section className={`${panel} bg-[var(--c-surface)]`}>
      <h3 className={`flex items-center gap-2 ${heading}`}>
        <GitFork size={15} className="text-[var(--c-warn)]" />What’s blocking consensus?
        <span className={`${muted} ml-auto`}>R{snapshot.round}</span>
      </h3>
      <p dir="auto" className="mt-2 text-sm font-medium">{blocker.question}</p>
      <p className="mt-2"><strong>Why it matters </strong><bdi>{blocker.impact}</bdi></p>
      <p className="mt-2"><strong>What would resolve it </strong><bdi>{blocker.resolution}</bdi></p>
      {!!blocker.positions.length && <div className="mt-3 border-t border-[var(--c-border)] pt-2">
        <h4 className={muted}>Consensus map · Analyst assessment, not a vote</h4>
        {stanceGroups(board).map(([stance, names]) => (
          <div key={JSON.stringify([stance, typeof stance])} className="mt-2 grid grid-cols-2 gap-2">
            <bdi className={heading}>{stance === undefined ? 'Not stated' : stance ?? 'Undecided'}</bdi>
            <div className="flex flex-wrap gap-1">{names.map(name => <bdi key={name}
              className="rounded bg-[var(--c-bg)] px-1.5">{name}</bdi>)}</div>
          </div>
        ))}
      </div>}
    </section>
  )
}

interface Actions {
  draft: (prompt: string) => void
  send: (action: 'vote') => void
  sending: boolean
  waiting: boolean
}

function ProposalActions({ response, actions }: { response: AgentResponseEvent; actions: Actions }) {
  const target = `${response.agent} (round ${response.round}): ${response.proposal || response.content}`
  return <fieldset disabled={actions.sending} className="mt-2 flex flex-wrap gap-1 text-[11px] [&>button]:rounded [&>button]:border [&>button]:border-[var(--c-border)] [&>button]:px-2 [&>button]:py-1">
    <button onClick={() => actions.draft(`Test the assumptions behind this proposal by ${target}`)}>Challenge proposal</button>
    <button onClick={() => actions.draft(`Provide evidence for this claim by ${response.agent} (round ${response.round}): ${response.argument || response.proposal || response.content}`)}>Request evidence</button>
    <button disabled={actions.waiting} onClick={() => actions.send('vote')}>
      {actions.waiting ? 'Vote pending' : 'Vote on all proposals'}
    </button>
  </fieldset>
}

const fields = [
  ['proposal', 'Proposal'], ['argument', 'Reason'], ['tradeoff', 'Trade-off'],
  ['challenge', 'Objection raised'], ['revision', 'Revision'],
] as const

export function Comparison({ board, events, actions }: { board: BoardState; events: SessionEvent[]; actions?: Actions }) {
  const responses = board.agents.flatMap(agent => agent.responses.slice(0, 1))
  if (!responses.length) return <p className={panel}>Proposals will appear as agents respond.</p>
  return <section className="text-xs leading-relaxed text-[var(--c-body)]">
    <h3 className={`${heading} mb-2`}>Latest proposals · {responses.length}</h3>
    {responses.length > 2 && <p className={`${muted} mb-2`}>Scroll sideways to compare all agents.</p>}
    <div tabIndex={0} role="region" aria-label="Proposal comparison" className="overflow-x-auto rounded-lg border border-[var(--c-border)]">
      <table className="w-full table-fixed text-left" style={{ minWidth: responses.length * 150 }}>
        <thead className="bg-[var(--c-surface)]"><tr>{responses.map(r => (
          <th key={r.agent} className="p-2"><bdi>{r.agent}</bdi> <span className={muted}>R{r.round}</span></th>
        ))}</tr></thead>
        <tbody className="[&_td]:align-top [&_td]:p-2 [&_td]:border [&_td]:border-[var(--c-border)]">
          {fields.map(([field, label]) => <tr key={field}>{responses.map(r => (
            <td key={r.agent}>
              <div className={muted}>{label}</div>
              <p dir="auto">{r[field] || (field === 'proposal' ? r.content : 'Not stated')}</p>
              {field === 'proposal' && actions && <ProposalActions response={r} actions={actions} />}
            </td>
          ))}</tr>)}
          <tr>{responses.map(r => {
            const sources = citedEvidence(r, events)
            return <td key={r.agent}>
              <div className={muted}>Cited evidence · {sources.length}</div>
              {sources.map(source => <details key={source.id}>
                <summary className="cursor-pointer">[{source.id}] <bdi>{source.query}</bdi></summary>
                <ToolActivity event={source} />
              </details>)}
            </td>
          })}</tr>
        </tbody>
      </table>
    </div>
  </section>
}

export function Timeline({ board }: { board: BoardState }) {
  const { history, agents, finalized, settled, questions } = board
  return <section>
    <h3 className={`mb-3 text-xs ${heading}`}>Decision timeline · Newest first</h3>
    {finalized && <article className={panel}>
      <h4 className={heading}>Final synthesis</h4>
      {settled.map(item => <p key={item} dir="auto" className="mt-1">{item}</p>)}
      <p className={muted}>{questions.length} open questions</p>
    </article>}
    {!history.length && !finalized && <p className={panel}>The first entry appears after round review.</p>}
    {history.map(entry => <article key={entry.round} className={panel}>
      <h4 className={heading}>Round {entry.round}</h4>
      <p dir="auto" className="mt-1">{entry.summary}</p>
      {entry.blocker && <details className="mt-2">
        <summary className="cursor-pointer">Round consensus map</summary>
        <Consensus board={{ ...board, snapshot: entry, finalized: false }} />
      </details>}
      {agents.map(({ name, responses }) => {
        const response = responses.find(r => r.round === entry.round)
        const change = response?.revision || response?.proposal
        return change && <p key={name} className="mt-2"><strong><bdi>{name}</bdi> · {response.revision ? 'Revision' : 'Proposal'} </strong><bdi>{change}</bdi></p>
      })}
      {([['Settled', entry.decisions_added], ['Resolved', entry.items_resolved], ['Opened', entry.items_added]] as const)
        .map(([label, items]) => items?.map(item => <p key={label + item} className="mt-2">
          <span className={muted}>{label} · </span><bdi>{item}</bdi>
        </p>))}
    </article>)}
  </section>
}
