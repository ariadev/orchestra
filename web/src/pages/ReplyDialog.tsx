import { useEffect, useRef, useState } from 'react'
import { Send, X } from 'lucide-react'
import { intervene } from '../lib/api'
import type { AgentResponseEvent } from '../types'

export interface ReplyTarget {
  response: AgentResponseEvent
  selection?: string
  challenge?: boolean
}

interface Props {
  sessionId: string
  target: ReplyTarget
  names: string[]
  active: boolean
  onClose: () => void
  onSent: () => void
}

export function ReplyDialog({ sessionId, target, names, active, onClose, onSent }: Props) {
  const { response, selection, challenge } = target
  const dialog = useRef<HTMLDialogElement>(null)
  const editor = useRef<HTMLTextAreaElement>(null)
  const [quote, setQuote] = useState(() => {
    const claim = selection || response.proposal || response.content
    return claim.length > 500 ? claim.slice(0, 499) + '…' : claim
  })
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const message = `@${response.agent} · Round ${response.round}${challenge ? ' · Challenge' : ''}\n` +
    (quote.trim() ? `> ${quote.trim().replace(/\n/g, '\n> ')}\n\n` : '') + text.trim()
  const valid = active && !sending && !!text.trim() && message.length <= 1500

  useEffect(() => {
    const el = dialog.current!
    el.showModal()
    editor.current?.focus()
    return () => el.close()
  }, [])

  function mention(name: string) {
    const el = editor.current!
    const before = text.slice(0, el.selectionStart).replace(/@$/, '')
    const prefix = `${before}${/\S$/.test(before) ? ' ' : ''}@${name} `
    setText(prefix + text.slice(el.selectionEnd))
    el.focus()
    requestAnimationFrame(() => el.setSelectionRange(prefix.length, prefix.length))
  }

  async function send() {
    if (!valid) return
    setSending(true)
    setError('')
    try {
      await intervene(sessionId, 'reply', message)
      onSent()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not send reply.')
      setSending(false)
    }
  }

  const field = 'w-full rounded-md border border-[var(--c-border)] bg-[var(--c-bg)] p-2 focus:border-[var(--c-secondary)]'
  return (
    <dialog ref={dialog} onCancel={e => { e.preventDefault(); if (!sending) onClose() }} aria-labelledby="reply-title"
      className="w-[min(94vw,32rem)] max-h-[90dvh] rounded-xl border border-[var(--c-border)] p-4 bg-[var(--c-surface)] text-[var(--c-body)] text-xs backdrop:bg-black/50 [overflow-wrap:anywhere]">
      <div className="flex items-center justify-between gap-2 mb-3">
        <h2 id="reply-title" className="font-semibold text-sm">{challenge ? 'Challenge' : 'Reply to'} <bdi>{response.agent}</bdi> · Round {response.round}</h2>
        <button onClick={onClose} disabled={sending} aria-label="Close reply"><X size={17} /></button>
      </div>
      <fieldset disabled={sending} className="min-w-0 space-y-3">
        <label className="block">Quoted claim (optional)
          <textarea dir="auto" rows={2} className={`${field} mt-1`} value={quote} onChange={e => setQuote(e.target.value)} />
        </label>
        <textarea ref={editor} dir="auto" rows={4} aria-label="Your reply" className={field} value={text}
          placeholder={challenge ? 'Which assumption should they defend or reconsider?' : 'Ask a follow-up or share feedback…'}
          onChange={e => setText(e.target.value)} />
        {names.length > 1 && <div className="flex flex-wrap gap-1 items-center">Mention
          {names.filter(name => name !== response.agent).map(name => <button key={name} onClick={() => mention(name)}
            className="px-2 py-1 rounded bg-[var(--c-bg)] hover:underline">@{name}</button>)}
        </div>}
        <p className="text-[var(--c-secondary)]">{active ? 'Visible to everyone. Mentioned agents can respond on their next turn. Synthesis receives late replies.' : 'Discussion closed. You can still copy your draft.'}</p>
        {error && <p role="alert" className="text-[var(--c-error)]">{error}</p>}
        <div className="flex justify-end gap-3 items-center">
          <span className={message.length > 1500 ? 'text-[var(--c-error)]' : ''}>{message.length}/1500</span>
          <button onClick={send} disabled={!valid} className="flex gap-2 items-center rounded-md bg-[var(--c-inv-bg)] text-[var(--c-inv-fg)] px-3 py-2 disabled:opacity-40">
            <Send size={14} />{sending ? 'Sending…' : 'Send reply'}
          </button>
        </div>
      </fieldset>
    </dialog>
  )
}
