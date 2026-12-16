import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { getCodexStatus, useProvider, type CodexModel, type CodexStatus } from './ai'
import type { CodexChoice } from '../types'

const KEY = 'codex-defaults'
const cleared = { codex_model: null, codex_effort: null }

function readDefaults(): CodexChoice {
  try { return JSON.parse(localStorage.getItem(KEY) || 'null') ?? cleared }
  catch { return cleared }
}

function modelFor(models: CodexModel[], choice: CodexChoice) {
  return models.find(m => m.id === choice.codex_model) ?? models.find(m => m.is_default) ?? models[0]
}

// Preserve null inheritance on the wire. A removed model invalidates its effort too.
export function compatible(models: CodexModel[], choice: CodexChoice, defaults: CodexChoice = {}) {
  const model = modelFor(models, choice.codex_model ? choice : defaults)
  if (choice.codex_model && model?.id !== choice.codex_model) return cleared
  const effort = choice.codex_effort
  return {
    codex_model: choice.codex_model || null,
    codex_effort: effort && model?.efforts.includes(effort) ? effort : null,
  }
}

function useCodexState() {
  const provider = useProvider()
  const [status, setStatus] = useState<CodexStatus>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [saved, setSaved] = useState(readDefaults)
  const refresh = useCallback(() => setAttempt(n => n + 1), [])
  const enabled = provider === 'codex' || attempt > 0

  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    setError('')
    setStatus(undefined)
    getCodexStatus(controller.signal).then(data => {
      if (!controller.signal.aborted) setStatus(data)
    }).catch(err => {
      if (!controller.signal.aborted) setError(`Could not check Codex: ${err.message}`)
    })
    return () => controller.abort()
  }, [enabled, attempt])

  useEffect(() => {
    function sync(e: StorageEvent) {
      if (!e.key || e.key === KEY) setSaved(readDefaults())
    }
    window.addEventListener('storage', sync)
    return () => window.removeEventListener('storage', sync)
  }, [])

  const models = status?.models ?? []
  const defaults = compatible(models, saved)
  function save(choice: CodexChoice) {
    localStorage.setItem(KEY, JSON.stringify(choice))
    setSaved(choice)
  }
  function override(agent: CodexChoice) {
    return compatible(models, agent, defaults)
  }
  function effective(agent: CodexChoice) {
    const local = override(agent)
    return {
      codex_model: local.codex_model ?? defaults.codex_model,
      codex_effort: local.codex_model ? local.codex_effort : local.codex_effort ?? defaults.codex_effort,
    }
  }
  return { status, error, refresh, models, defaults, saved, save, override, effective }
}

const Context = createContext<ReturnType<typeof useCodexState> | null>(null)
export function CodexProvider({ children }: { children: ReactNode }) {
  return <Context.Provider value={useCodexState()}>{children}</Context.Provider>
}
export function useCodex() {
  return useContext(Context)!
}

export function AgentChoice({ agent }: { agent: CodexChoice }) {
  const { models, effective, status, error } = useCodex()
  if (!status?.available) return <span>{error || status ? 'Codex unavailable' : 'Checking Codex…'}</span>
  const choice = effective(agent)
  const model = modelFor(models, choice)
  return <span>{model?.name || 'Codex default'} · {choice.codex_effort ?? model?.default_effort ?? 'default effort'}</span>
}

export function CodexControls({ agent, onChange }: { agent?: CodexChoice; onChange?: (choice: CodexChoice) => void }) {
  const { models, defaults, saved, save, override, effective, status } = useCodex()
  const value = agent ? override(agent) : defaults
  const raw = agent ?? saved
  const change = onChange ?? save
  const model = modelFor(models, agent ? effective(agent) : defaults)
  const inherited = agent && !value.codex_model
  const effort = (inherited && defaults.codex_effort) || model?.default_effort
  const stale = (raw.codex_model || null) !== value.codex_model || (raw.codex_effort || null) !== value.codex_effort
  const cls = 'mt-1 w-full bg-[var(--c-bg)] text-[var(--c-fg)] border border-[var(--c-border)] rounded-md px-2 py-2 text-xs disabled:opacity-60'
  if (!status?.available) return null
  return (
    <div className="space-y-2 text-[11px] text-[var(--c-secondary)]">
      <div className="flex justify-between items-center">
        <strong>{agent ? 'Codex overrides' : 'Codex defaults'}</strong>
        {(raw.codex_model || raw.codex_effort) && <button type="button" className="underline underline-offset-2" onClick={() => change(cleared)}>{agent ? 'Use global' : 'Reset'}</button>}
      </div>
      {stale && <p role="status">A previous choice is unavailable. Using the defaults shown below.</p>}
      {models.length ? <>
        <label className="block">Model
          <select className={cls} value={value.codex_model ?? ''} onChange={e => change({ codex_model: e.target.value || null, codex_effort: null })}>
            <option value="">{agent ? 'Global' : 'Server default'}{modelFor(models, agent ? defaults : {})?.name && ` · ${modelFor(models, agent ? defaults : {})?.name}`}</option>
            {models.map(m => <option key={m.id} value={m.id}>{m.name}</option>)}
          </select>
        </label>
        {model?.description && <p className="text-[var(--c-muted-2)] leading-relaxed">{model.description}</p>}
        <label className="block">Reasoning effort
          <select className={cls} disabled={!model?.efforts.length} value={value.codex_effort ?? ''} onChange={e => change({ ...value, codex_effort: e.target.value || null })}>
            <option value="">{inherited ? 'Global' : 'Model default'}{effort && ` · ${effort}`}</option>
            {model?.efforts.map(level => <option key={level} value={level}>{level}</option>)}
          </select>
        </label>
      </> : <p>No model catalog available. Using server defaults.</p>}
    </div>
  )
}
