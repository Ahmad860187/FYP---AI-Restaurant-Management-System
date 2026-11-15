import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import App from './App'
import { ConnectionStatus } from './components/ConnectionStatus'
import { monitorConnection } from './connectivity'
import { getMenu } from './api/restaurant'
import './i18n'
import './styles.css'

// Uses the same public API origin as ordering; no new health endpoint is needed.
const stopMonitoring = monitorConnection(() => getMenu())
if (import.meta.hot) import.meta.hot.dispose(stopMonitoring)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ConnectionStatus />
    <App />
  </StrictMode>,
)
