import { lazy, Suspense, useSyncExternalStore } from 'react'
import { ConnectionStatus } from './components/ConnectionStatus'
import { GuestMenu } from './components/GuestMenu'
import { getRoute, subscribeRoute, tableFromRoute } from './routing'

// A guest who scans a table code gets the menu from the first download and never
// downloads the staff workspace, kitchen or ordering code (SCRUM-54 AC1: usable
// within three seconds on a typical mobile connection).
const App = lazy(() => import('./App'))

export function Root() {
  const route = useSyncExternalStore(subscribeRoute, getRoute)
  const table = tableFromRoute(route)
  return (
    <>
      <ConnectionStatus guest={table !== null} />
      {table !== null ? (
        // A different table in the link starts afresh: no dishes or unconfirmed
        // send carry over to it (SCRUM-55).
        <GuestMenu key={table} table={table} />
      ) : (
        <Suspense fallback={<p className="app-loading" role="status" />}>
          <App />
        </Suspense>
      )}
    </>
  )
}
