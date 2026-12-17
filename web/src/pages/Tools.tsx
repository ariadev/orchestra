import type { ToolActivityEvent, ToolOptions } from '../types'

export const defaultTools: ToolOptions = {
  enabled: false, web: false, analysis: false,
  max_per_turn: 5, max_per_session: 20, documents: [],
}

interface SetupProps {
  tools: ToolOptions
  onChange: (tools: ToolOptions) => void
  disabled: boolean
}

export function ToolSetup({ tools, onChange, disabled }: SetupProps) {
  const toggle = (key: 'enabled' | 'web' | 'analysis', label: string) => (
    <label className="flex items-center gap-2 cursor-pointer">
      <input type="checkbox" checked={tools[key]}
        onChange={e => onChange({ ...tools, [key]: e.target.checked })} />
      {label}
    </label>
  )
  const limit = (key: 'max_per_turn' | 'max_per_session', label: string, max: number) => (
    <label className="flex flex-col gap-2">
      {label}: {tools[key]}
      <input type="range" min={1} max={max} value={tools[key]}
        onChange={e => onChange({ ...tools, [key]: e.target.valueAsNumber })} />
    </label>
  )
  return (
    <fieldset disabled={disabled} className="mb-6 rounded-md border border-[var(--c-border)] p-4 text-[13px]">
      {toggle('enabled', 'Enable agent tools')}
      {tools.enabled && (
        <div className="mt-4 space-y-3 text-[var(--c-secondary)]">
          {toggle('web', 'Allow web access')}
          {toggle('analysis', 'Allow data analysis')}
          <div className="grid grid-cols-2 gap-4">
            {limit('max_per_turn', 'Calls per turn', 8)}
            {limit('max_per_session', 'Calls per session', 50)}
          </div>
        </div>
      )}
    </fieldset>
  )
}

export function ToolActivity({ event }: { event: ToolActivityEvent }) {
  return (
    <article dir="auto" className="my-3 border-l-2 border-[var(--c-border)] pl-3 text-xs text-[var(--c-secondary)] [overflow-wrap:anywhere]">
      <div className="flex flex-wrap gap-2">
        <strong>{event.agent_name}</strong> · Round {event.round} · {event.tool}
        <span className={event.status === 'error' ? 'text-red-500' : 'font-medium'}>{event.status}</span>
        <code>{event.id}</code>
      </div>
      <p dir="auto" className="mt-1">{event.query}</p>
      {event.content && <p dir="auto" className="mt-2 whitespace-pre-wrap">{event.content}</p>}
    </article>
  )
}
