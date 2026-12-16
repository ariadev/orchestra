import { CodexProvider } from './lib/codex'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App'
import { initTheme } from './lib/theme'

initTheme()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <CodexProvider><App /></CodexProvider>
  </StrictMode>,
)
