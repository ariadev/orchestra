import { documentError, extensions } from '../lib/documents'
import type { SessionEvent, ToolActivityEvent, ToolOptions } from '../types'

export const defaultTools: ToolOptions = {
  enabled: false, web: false, analysis: false,
  max_per_turn: 5, max_per_session: 20, documents: [],
}

interface SetupProps {
  tools: ToolOptions
  onChange: (tools: ToolOptions) => void
  files: File[]
  onFiles: (files: File[]) => void
  disabled: boolean
}

export function ToolSetup({ tools, onChange, disabled, files, onFiles }: SetupProps) {
  const error = documentError(files)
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
          {tools.web && <p className="text-xs">Queries and URLs go to Tavily. Keep web access off for private material.</p>}
          {toggle('analysis', 'Allow data analysis, charts and sandboxed Python')}
          <p className="text-xs">Each request can add a model call, including cached results. Python requires Linux and libseccomp.</p>
          <label className="block">
            Reference documents · Up to 3 files, 1 MB each
            <input type="file" multiple accept={extensions.join(',')} className="block mt-2 w-full text-xs"
              onChange={e => {
                onFiles([...files, ...Array.from(e.target.files ?? [])])
                e.target.value = ''
              }} />
          </label>
          <p className="text-xs">TXT, MD, PDF, DOCX, CSV or XLSX. Up to 50,000 extracted characters each. Excerpts may be shared with the model and saved in session history.</p>
          {files.map((file, i) => (
            <div key={i} className="flex justify-between gap-2 [overflow-wrap:anywhere]">
              <span>{file.name}</span>
              <button type="button" aria-label={`Remove ${file.name}`} className="underline"
                onClick={() => onFiles(files.filter((_, j) => i !== j))}>Remove</button>
            </div>
          ))}
          {error && <p role="alert" className="text-[var(--c-error)]">{error}</p>}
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
      {event.source && <p className="mt-2">Source: {/^https?:\/\//i.test(event.source)
        ? <a href={event.source} className="underline" target="_blank" rel="noopener noreferrer">{event.source}</a>
        : event.source}</p>}
      {event.chart && <Chart chart={event.chart} />}
    </article>
  )
}

export function Chart({ chart }: { chart: NonNullable<ToolActivityEvent['chart']> }) {
  const min = Math.min(0, ...chart.values)
  const span = Math.max(0, ...chart.values) - min || 1
  return (
    <figure dir="ltr" className="mt-3 space-y-2">
      <figcaption className="font-semibold" dir="auto">{chart.title}</figcaption>
      {chart.values.map((value, i) => (
        <div key={i}>
          <div className="flex justify-between gap-2"><bdi>{chart.labels[i]}</bdi><strong>{value}</strong></div>
          <div className="relative h-2 bg-[var(--c-border)] rounded mt-1" aria-hidden="true">
            <div className="absolute h-full rounded bg-[var(--c-secondary)]" style={{
              left: `${100 * (Math.min(value, 0) - min) / span}%`, width: `${100 * Math.abs(value) / span}%`,
            }} />
          </div>
        </div>
      ))}
    </figure>
  )
}

export function Evidence({ events }: { events: SessionEvent[] }) {
  const evidence = events.filter((event): event is ToolActivityEvent =>
    event.type === 'tool_activity' && event.status === 'success')
  if (!evidence.length) return null
  return (
    <details className="mb-3 rounded-lg border border-[var(--c-border)] p-3 text-xs">
      <summary className="cursor-pointer font-semibold">Evidence & sources · {evidence.length}</summary>
      {evidence.reverse().map(event => <ToolActivity key={event.id} event={event} />)}
    </details>
  )
}
