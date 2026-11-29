import { formatList } from '../domain/menu'
import { useTranslation } from 'react-i18next'
import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import {
  ConnectionRequired,
  getDisconnectedAt,
  reportBrowserOffline,
  subscribeConnection,
} from '../connectivity'
import { ApiFailure } from '../api/restaurant'
import { restoreSession, staffRequest, tenantPath } from '../api/staff'
import { PrepSuggestions } from './PrepSuggestions'
import type { StaffAccess } from '../api/staff'
import {
  advanceLine,
  getQueue,
  getStations,
  stationSocket,
} from '../api/kitchen'
import type { Station, StationQueue, TicketLine } from '../api/kitchen'
import { KitchenAvailability } from './KitchenAvailability'
import { KitchenStartTime } from './KitchenStartTime'
import './KitchenWorkspace.css'

const nextStatus = {
  queued: 'preparing',
  preparing: 'ready',
  ready: 'served',
} as const
const actionLabel = {
  queued: 'kitchenActions.start',
  preparing: 'kitchenActions.ready',
  ready: 'kitchenActions.serve',
} as const
export const QUEUE_FRESHNESS_MS = 3000
export const QUEUE_TIMEOUT_MS = 5000

const statusLabel = {
  queued: 'kitchenDisplay.queued',
  preparing: 'kitchenDisplay.preparing',
  ready: 'kitchenDisplay.ready',
  served: 'kitchenDisplay.served',
} as const

export function KitchenWorkspace() {
  const { t, i18n } = useTranslation()
  const language = i18n.resolvedLanguage || 'en'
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
  const [showAvailability, setShowAvailability] = useState(false)
  const disconnectedAt = useSyncExternalStore(
    subscribeConnection,
    getDisconnectedAt,
  )
  // The browser's online flag is only a hint (connectivity.ts): with an in-restaurant
  // server the kitchen keeps working while the internet is down (ADR-0003).
  const online = disconnectedAt === null
  const [live, setLive] = useState(false)
  const [pending, setPending] = useState<Set<string>>(new Set())
  const [reload, setReload] = useState(0)
  const [queueReload, setQueueReload] = useState(0)
  const selected = useRef(station)
  useEffect(() => {
    selected.current = station
  }, [station])

  useEffect(() => {
    // Pause at once; the next API response resumes the screen if the server answers.
    const off = () => {
      reportBrowserOffline()
      setFresh(false)
    }
    window.addEventListener('offline', off)
    return () => window.removeEventListener('offline', off)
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
          setLoadError(t('kitchenDisplay.noPermission'))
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
          setLoadError(
            e instanceof Error ? e.message : t('kitchenDisplay.connectError'),
          )
        }
      } finally {
        if (active) setInitializing(false)
      }
    }
    void initialize()
    return () => {
      active = false
    }
  }, [reload, t])

  useEffect(() => {
    if (!station || !online || !access?.permissions.includes('kitchen.read'))
      return
    let active = true,
      fetching = false,
      socket: WebSocket | null = null,
      reconnect: ReturnType<typeof setTimeout> | undefined
    let forbidden = false
    let request: AbortController | undefined
    let deadline: ReturnType<typeof setTimeout> | undefined
    let freshness: ReturnType<typeof setTimeout> | undefined
    async function refresh() {
      if (fetching || !active || forbidden) return
      fetching = true
      const controller = new AbortController()
      request = controller
      try {
        const timeout = new Promise<never>((_, reject) => {
          deadline = setTimeout(() => {
            reject(new Error(t('kitchenDisplay.timeout')))
            controller.abort()
          }, QUEUE_TIMEOUT_MS)
        })
        // The deadline releases the refresh lock even if a transport ignores abort.
        // A late result from that request cannot replace the reconciled queue.
        const next = await Promise.race([
          getQueue(station, controller.signal),
          timeout,
        ])
        if (active) {
          setQueue(next)
          setFresh(true)
          setLoadError('')
          clearTimeout(freshness)
          freshness = setTimeout(() => {
            setFresh(false)
            setLoadError(t('kitchenDisplay.staleError'))
          }, QUEUE_FRESHNESS_MS)
        }
      } catch (e) {
        if (active) {
          setFresh(false)
          setLoadError(
            e instanceof Error ? e.message : t('kitchenDisplay.refreshError'),
          )
          if (e instanceof ApiFailure && [401, 403, 404].includes(e.status)) {
            forbidden = true
            setQueue(null)
            socket?.close()
            if (e.status === 401) setAuth(false)
          }
        }
      } finally {
        clearTimeout(deadline)
        request = undefined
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
      clearTimeout(deadline)
      clearTimeout(freshness)
      request?.abort()
      socket?.close()
    }
  }, [station, online, access, reload, queueReload, t])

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
          t('kitchenActions.recorded', {
            name: line.name,
            status: t(statusLabel[changed.status]),
          }),
        )
        setFresh(false)
        setQueueReload((n) => n + 1)
      }
    } catch (e) {
      if (selected.current === currentStation) {
        setActionError(
          e instanceof ConnectionRequired
            ? e.message
            : e instanceof ApiFailure && e.code === 'invalid_status_transition'
              ? t('kitchenActions.invalidTransition')
              : e instanceof ApiFailure && e.code === 'permission_denied'
                ? t('kitchenActions.permissionDenied')
                : t('kitchenActions.failed'),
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
  const canManageAvailability =
    access?.permissions.includes('kitchen.read') &&
    access.permissions.includes('kitchen.update')
  if (initializing)
    return (
      <section className="kitchen-notice" role="status">
        {t('kitchenDisplay.connecting')}
      </section>
    )
  if (!auth)
    return (
      <section className="kitchen-notice">
        <h2>{t('kitchenDisplay.signInTitle')}</h2>
        <p>{t('kitchenDisplay.signInText')}</p>
        <a className="primary-button" href="#/staff">
          {t('kitchenDisplay.signInLink')}
        </a>
      </section>
    )
  return (
    <section
      className="kitchen-workspace"
      aria-label={t('kitchenDisplay.displayLabel')}
    >
      <div className="kitchen-controls">
        <label>
          {t('kitchenDisplay.station')}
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
            ? t('kitchenDisplay.offline')
            : !synchronized
              ? t('kitchenDisplay.stale')
              : live
                ? t('kitchenDisplay.live')
                : t('kitchenDisplay.polling')}
        </p>
        <button onClick={() => setReload((n) => n + 1)}>
          {t('kitchenDisplay.refreshAccess')}
        </button>
        {canManageAvailability && (
          <button
            aria-expanded={showAvailability}
            onClick={() => setShowAvailability((shown) => !shown)}
          >
            {t('kitchenAvailability.title')}
          </button>
        )}
        {document.fullscreenEnabled && (
          <button
            onClick={() => {
              void (
                document.fullscreenElement
                  ? document.exitFullscreen()
                  : document.documentElement.requestFullscreen()
              ).catch(() => setActionError(t('kitchenDisplay.fullscreenError')))
            }}
          >
            {t('kitchenDisplay.fullscreen')}
          </button>
        )}
      </div>
      {canManageAvailability && showAvailability && (
        <KitchenAvailability online={online} />
      )}
      <PrepSuggestions />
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
        <p>{t('kitchenActions.viewOnly')}</p>
      )}
      {!stations.length && !loadError && (
        <p>{t('kitchenDisplay.noStations')}</p>
      )}
      {currentQueue && (
        <>
          <div className="kitchen-queue-heading">
            <h2>{stations.find((s) => s.id === station)?.name}</h2>
            <p>
              {t('kitchenDisplay.openTickets', {
                count: currentQueue.tickets.length,
              })}
            </p>
            <small>
              {t('kitchenDisplay.lastChecked', {
                time: new Date(currentQueue.generated_at).toLocaleTimeString(
                  language,
                ),
              })}
            </small>
          </div>
          {!currentQueue.tickets.length && (
            <div className="kitchen-notice">
              <h3>{t('kitchenDisplay.caughtUp')}</h3>
              <p>{t('kitchenDisplay.automatic')}</p>
            </div>
          )}
          <div className="kitchen-tickets">
            {currentQueue.tickets.map((ticket) => (
              <article
                className="kitchen-ticket"
                key={ticket.order_id}
                aria-label={t('kitchenDisplay.order', {
                  number: ticket.display_number,
                })}
              >
                <header>
                  <h3>#{ticket.display_number}</h3>
                  <strong>
                    {ticket.table_label
                      ? t('kitchenDisplay.table', { table: ticket.table_label })
                      : t('kitchenDisplay.takeaway')}
                  </strong>
                  {ticket.lines.some(
                    (line) => (line.allergen_requirements || []).length > 0,
                  ) && (
                    <span className="kitchen-allergy-badge">
                      {t('kitchenDisplay.allergyAlert')}
                    </span>
                  )}
                  <time dateTime={ticket.placed_at}>
                    {new Date(ticket.placed_at).toLocaleTimeString(language, {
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
                      {(line.allergen_requirements || []).length > 0 && (
                        <p className="kitchen-allergy" role="note">
                          {t('kitchenDisplay.allergyRequirement', {
                            allergens: formatList(
                              line.allergen_requirements || [],
                              language,
                            ),
                          })}
                        </p>
                      )}
                      <span className="kitchen-state">
                        {t(statusLabel[line.status])}
                      </span>
                      <KitchenStartTime
                        line={line}
                        checkedAt={currentQueue.generated_at}
                        canSetDefault={
                          !!access?.permissions.includes(
                            'kitchen.prep_time.manage',
                          )
                        }
                      />
                      {(line.modifiers || []).length > 0 && (
                        <p className="kitchen-notes kitchen-modifiers">
                          {t('kitchenDisplay.modifiers', {
                            modifiers: formatList(
                              (line.modifiers || []).map(({ name }) => name),
                              language,
                            ),
                          })}
                        </p>
                      )}
                      {line.notes && (
                        <p className="kitchen-notes">
                          {t('kitchenDisplay.note', { note: line.notes })}
                        </p>
                      )}
                      {(line.allergens || []).length > 0 && (
                        <p className="kitchen-allergens">
                          {t('kitchenDisplay.allergens', {
                            allergens: formatList(
                              line.allergens || [],
                              language,
                            ),
                          })}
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
                          ? t('kitchenActions.saving')
                          : t(actionLabel[line.status])}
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
