import { useEffect, useRef, useState } from 'react'
import { ApiFailure } from '../api/restaurant'
import { restoreSession, staffRequest, tenantPath } from '../api/staff'
import type { StaffAccess } from '../api/staff'
import {
  advanceLine,
  getQueue,
  getStations,
  stationSocket,
} from '../api/kitchen'
import type { Station, StationQueue, TicketLine } from '../api/kitchen'
import './KitchenWorkspace.css'

const nextStatus = {
  queued: 'preparing',
  preparing: 'ready',
  ready: 'served',
} as const
const actionLabel = {
  queued: 'Start cooking',
  preparing: 'Mark ready',
  ready: 'Mark served',
}
const statusLabel = {
  queued: 'Queued',
  preparing: 'Cooking',
  ready: 'Ready',
  served: 'Served',
}

export function KitchenWorkspace() {
  const [stations, setStations] = useState<Station[]>([])
  const [station, setStation] = useState('')
  const [queue, setQueue] = useState<StationQueue | null>(null)
  const [access, setAccess] = useState<StaffAccess | null>(null)
  const [auth, setAuth] = useState(false)
  const [initializing, setInitializing] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [actionError, setActionError] = useState('')
  const [announcement, setAnnouncement] = useState('')
  const [fresh, setFresh] = useState(false)
  const [online, setOnline] = useState(navigator.onLine)
  const [live, setLive] = useState(false)
  const [pending, setPending] = useState<Set<string>>(new Set())
  const [reload, setReload] = useState(0)
  const selected = useRef(station)
  useEffect(() => {
    selected.current = station
  }, [station])

  useEffect(() => {
    const on = () => setOnline(true),
      off = () => {
        setOnline(false)
        setFresh(false)
      }
    window.addEventListener('online', on)
    window.addEventListener('offline', off)
    return () => {
      window.removeEventListener('online', on)
      window.removeEventListener('offline', off)
    }
  }, [])
  useEffect(() => {
    let active = true
    async function initialize() {
      try {
        await restoreSession()
        const rights = await staffRequest<StaffAccess>(
          tenantPath + '/staff/access',
        )
        if (!active) return
        setAccess(rights)
        setAuth(true)
        if (!rights.permissions.includes('kitchen.read')) {
          setLoadError('Your account cannot view kitchen tickets.')
          return
        }
        const list = await getStations()
        if (active) {
          setStations(list)
          setStation((previous) => previous || list[0]?.id || '')
        }
      } catch (e) {
        if (active) {
          setAuth(!(e instanceof ApiFailure && e.status === 401))
          setLoadError(e instanceof Error ? e.message : 'Could not connect.')
        }
      } finally {
        if (active) setInitializing(false)
      }
    }
    void initialize()
    return () => {
      active = false
    }
  }, [reload])

  useEffect(() => {
    if (!station || !online || !access?.permissions.includes('kitchen.read'))
      return
    let active = true,
      fetching = false,
      socket: WebSocket | null = null,
      reconnect: ReturnType<typeof setTimeout> | undefined
    let forbidden = false
    async function refresh() {
      if (fetching || !active || forbidden) return
      fetching = true
      try {
        const next = await getQueue(station)
        if (active) {
          setQueue(next)
          setFresh(true)
          setLoadError('')
        }
      } catch (e) {
        if (active) {
          setFresh(false)
          setLoadError(
            e instanceof Error ? e.message : 'Tickets could not refresh.',
          )
          if (e instanceof ApiFailure && [401, 403, 404].includes(e.status)) {
            forbidden = true
            setQueue(null)
            socket?.close()
            if (e.status === 401) setAuth(false)
          }
        }
      } finally {
        fetching = false
      }
    }
    function connect() {
      if (!active || forbidden) return
      socket = stationSocket(station)
      socket.onopen = () => {
        if (active) {
          setLive(true)
          void refresh()
        }
      }
      socket.onmessage = () => {
        void refresh()
      }
      socket.onerror = () => {
        if (active) setLive(false)
      }
      socket.onclose = (event) => {
        if (!active) return
        setLive(false)
        if (event.code === 1008) {
          void refresh()
          return
        }
        reconnect = setTimeout(connect, 1500)
      }
    }
    void refresh()
    connect()
    // REST reconciliation also covers missed notifications and proxies without WS.
    const timer = setInterval(() => {
      void refresh()
    }, 1000)
    return () => {
      active = false
      clearInterval(timer)
      clearTimeout(reconnect)
      socket?.close()
    }
  }, [station, online, access, reload])

  async function advance(line: TicketLine) {
    const target = nextStatus[line.status as keyof typeof nextStatus]
    if (!target || !fresh || !online || pending.has(line.order_line_id)) return
    const currentStation = station
    setPending((previous) => new Set(previous).add(line.order_line_id))
    setActionError('')
    try {
      const changed = await advanceLine(line.order_line_id, target)
      if (selected.current === currentStation) {
        setAnnouncement(
          `${line.name}: ${statusLabel[changed.status]}. Time recorded.`,
        )
        setQueue(await getQueue(currentStation))
      }
    } catch (e) {
      if (selected.current === currentStation) {
        setActionError(
          e instanceof Error
            ? e.message
            : 'Action not confirmed. Refresh before trying again.',
        )
        setFresh(false)
      }
    } finally {
      setPending((previous) => {
        const next = new Set(previous)
        next.delete(line.order_line_id)
        return next
      })
    }
  }
  const currentQueue =
    queue?.station_id === station &&
    access?.permissions.includes('kitchen.read')
      ? queue
      : null
  const synchronized = fresh && currentQueue !== null
  if (initializing)
    return (
      <section className="kitchen-notice" role="status">
        Connecting to your kitchen…
      </section>
    )
  if (!auth)
    return (
      <section className="kitchen-notice">
        <h2>Staff sign in required</h2>
        <p>Sign in to view and update kitchen tickets.</p>
        <a className="primary-button" href="#/staff">
          Go to staff sign in
        </a>
      </section>
    )
  return (
    <section className="kitchen-workspace" aria-label="Station kitchen display">
      <div className="kitchen-controls">
        <label>
          Station
          <select value={station} onChange={(e) => setStation(e.target.value)}>
            {stations.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        <p className="kitchen-connection" role="status">
          {!online
            ? 'Offline · Actions paused'
            : !synchronized
              ? 'Not synchronized · Actions paused'
              : live
                ? 'Live · Up to date'
                : 'Connected · Refreshing every second'}
        </p>
        <button onClick={() => setReload((n) => n + 1)}>Refresh access</button>
        {document.fullscreenEnabled && (
          <button
            onClick={() => {
              void (
                document.fullscreenElement
                  ? document.exitFullscreen()
                  : document.documentElement.requestFullscreen()
              ).catch(() => setActionError('Fullscreen is unavailable.'))
            }}
          >
            Toggle full screen
          </button>
        )}
      </div>
      {loadError && (
        <p className="kitchen-error" role="alert">
          {loadError}
        </p>
      )}
      {actionError && (
        <p className="kitchen-error" role="alert">
          {actionError}
        </p>
      )}
      {!access?.permissions.includes('kitchen.update') && (
        <p>View only. Your owner can grant kitchen updates.</p>
      )}
      {!stations.length && !loadError && (
        <p>No stations have been configured.</p>
      )}
      {currentQueue && (
        <>
          <div className="kitchen-queue-heading">
            <h2>{stations.find((s) => s.id === station)?.name}</h2>
            <p>Oldest first · {currentQueue.tickets.length} open tickets</p>
            <small>
              Last checked{' '}
              {new Date(currentQueue.generated_at).toLocaleTimeString()}
            </small>
          </div>
          {!currentQueue.tickets.length && (
            <div className="kitchen-notice">
              <h3>All caught up</h3>
              <p>New orders will appear here automatically.</p>
            </div>
          )}
          <div className="kitchen-tickets">
            {currentQueue.tickets.map((ticket) => (
              <article
                className="kitchen-ticket"
                key={ticket.order_id}
                aria-label={`Order ${ticket.display_number}`}
              >
                <header>
                  <h3>#{ticket.display_number}</h3>
                  <strong>
                    {ticket.table_label
                      ? `Table ${ticket.table_label}`
                      : 'Takeaway'}
                  </strong>
                  <time dateTime={ticket.placed_at}>
                    {new Date(ticket.placed_at).toLocaleTimeString([], {
                      hour: '2-digit',
                      minute: '2-digit',
                    })}
                  </time>
                </header>
                {ticket.lines.map((line) => (
                  <div
                    className={'kitchen-line state-' + line.status}
                    key={line.order_line_id}
                  >
                    <div>
                      <h4>
                        {line.quantity} × {line.name}
                      </h4>
                      <span className="kitchen-state">
                        {statusLabel[line.status]}
                      </span>
                      {line.notes && (
                        <p className="kitchen-notes">Note: {line.notes}</p>
                      )}
                      {(line.allergens || []).length > 0 && (
                        <p className="kitchen-allergens">
                          Allergens: {(line.allergens || []).join(', ')}
                        </p>
                      )}
                    </div>
                    {line.status !== 'served' && (
                      <button
                        disabled={
                          !synchronized ||
                          !online ||
                          !access?.permissions.includes('kitchen.update') ||
                          pending.has(line.order_line_id)
                        }
                        onClick={() => {
                          void advance(line)
                        }}
                      >
                        {pending.has(line.order_line_id)
                          ? 'Saving…'
                          : actionLabel[line.status]}
                      </button>
                    )}
                  </div>
                ))}
              </article>
            ))}
          </div>
        </>
      )}
      <p className="sr-only" role="status">
        {announcement}
      </p>
    </section>
  )
}
