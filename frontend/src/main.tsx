import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import { getMenu, requestMenuEarly } from './api/restaurant'
import { monitorConnection } from './connectivity'
import { Root } from './Root'
import './i18n'
import { getRoute, tableFromRoute } from './routing'
import './styles.css'
import './theme.css'
import './workspace.css'
import { initializeTheme } from './theme'

initializeTheme()

// A guest who scanned a table code needs the menu first (SCRUM-54).
if (tableFromRoute(getRoute()) !== null) requestMenuEarly()
// Uses the same public API origin as ordering; no new health endpoint is needed.
const stopMonitoring = monitorConnection(() => getMenu())
if (import.meta.hot) import.meta.hot.dispose(stopMonitoring)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Root />
  </StrictMode>,
)
