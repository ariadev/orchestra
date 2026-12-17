import { useState } from 'react'
import HomePage from './pages/HomePage'
import SetupPage from './pages/SetupPage'
import SessionPage, { type SessionSource } from './pages/SessionPage'
import type { SessionConfig } from './types'
import { ThemeProvider } from './lib/theme'

function AppInner() {
  const [setup, setSetup] = useState(false)
  const [sessions, setSessions] = useState<SessionSource[]>([])
  const [selected, setSelected] = useState(0)

  function start(sessionId: string, config: SessionConfig) {
    setSetup(false)
    setSelected(sessions.length)
    setSessions(prev => [...prev, { mode: 'live', sessionId, config }])
  }

  function home() {
    setSessions([])
    setSelected(0)
    setSetup(false)
  }

  if (setup) return <SetupPage onBack={home} onStart={start} />
  if (!sessions.length) return <HomePage onNew={() => setSetup(true)}
    onOpen={session => setSessions([{ mode: 'replay', session }])} />

  // Keep the original SSE subscription and unsaved editor state alive in the background.
  return sessions.map((source, i) => {
    const id = source.mode === 'live' ? source.sessionId : source.session.id
    return <div key={id} hidden={i !== selected}>
      <SessionPage {...source} onBack={home} onBranch={start} visible={i === selected}
        switcher={sessions.length > 1 && <select aria-label="Switch discussion" value={selected}
          className="max-w-full rounded border border-[var(--c-border)] bg-[var(--c-bg)] py-1.5 pl-2 pr-7 text-xs"
          onChange={event => setSelected(Number(event.target.value))}>
          {sessions.map((_, index) => <option key={index} value={index}>{index ? `Fork ${index}` : 'Original'}</option>)}
        </select>} />
    </div>
  })
}

export default function App() {
  return (
    <ThemeProvider>
      <AppInner />
    </ThemeProvider>
  )
}
