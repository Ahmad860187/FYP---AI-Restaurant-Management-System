import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import { requestMenuEarly } from './api/restaurant'
import { Root } from './Root'
import './i18n'
import { getRoute, tableFromRoute } from './routing'
import './styles.css'

// A guest who scanned a table code needs the menu first (SCRUM-54).
if (tableFromRoute(getRoute()) !== null) requestMenuEarly()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Root />
  </StrictMode>,
)
