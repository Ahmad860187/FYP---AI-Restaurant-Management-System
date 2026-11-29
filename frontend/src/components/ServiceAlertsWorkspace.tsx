import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getServiceAlerts } from '../api/alerts'
import type { ServiceAlerts } from '../api/alerts'
import { getStationLoads } from '../api/kitchen'
import type { StationLoad } from '../api/kitchen'
import { ApiFailure } from '../api/restaurant'
import { restoreSession, staffRequest, tenantPath } from '../api/staff'
import type { StaffAccess } from '../api/staff'
import { formatList } from '../domain/menu'
import { TableAlertCard } from './TableAlertCard'
import './ServiceAlertsWorkspace.css'

/** How often the manager's screen checks the stations during service. */
export const ALERTS_REFRESH_MS = 15000

/**
 * Service alerts for the manager on the floor. A deteriorating table is one warning
 * with one suggested action (SCRUM-105, for staff with both the orders and kitchen
 * grants and the current time-clock assignment). An overloaded station is one warning naming its tables and the expected
 * delay (SCRUM-108); a station with too little timing data says it is still learning.
 */
export function ServiceAlertsWorkspace() {
  const { t, i18n } = useTranslation()
  const language = i18n.resolvedLanguage || 'en'
  const [auth, setAuth] = useState(true)
  const [allowed, setAllowed] = useState<boolean | null>(null)
  const [canReadTables, setCanReadTables] = useState(false)
  const [loads, setLoads] = useState<StationLoad[] | null>(null)
  const [tables, setTables] = useState<ServiceAlerts | null>(null)
  const [error, setError] = useState('')
  // Bumped when the signed-in account changes or access is checked again, so every
  // read from before is dropped and nothing from the previous account stays on screen.
  const [session, setSession] = useState(0)
  // Raised at once on an account change, before React renders again, so a read that
  // finishes in the same moment is still recognised as belonging to the old account.
  const generation = useRef(0)

  function restart() {
    generation.current += 1
    setAuth(true)
    setAllowed(null)
    setCanReadTables(false)
    setLoads(null)
    setTables(null)
    setError('')
    setSession((n) => n + 1)
  }

  useEffect(() => {
    window.addEventListener('staff-session-changed', restart)
    return () => window.removeEventListener('staff-session-changed', restart)
  }, [])

  useEffect(() => {
    let active = true
    const mine = generation.current
    const current = () => active && generation.current === mine
    async function start() {
      try {
        await restoreSession()
        const access = await staffRequest<StaffAccess>(
          tenantPath + '/staff/access',
        )
        if (!current()) return
        setCanReadTables(
          access.permissions.includes('orders.read') &&
            access.permissions.includes('staff.schedule.manage'),
        )
        setAllowed(access.permissions.includes('kitchen.read'))
      } catch (e) {
        if (!current()) return
        if (e instanceof ApiFailure && e.status === 401) setAuth(false)
        else setError(t('alerts.accessError'))
      }
    }
    void start()
    return () => {
      active = false
    }
  }, [session, t])

  useEffect(() => {
    if (!allowed) return
    let active = true
    let controller: AbortController | undefined
    const mine = generation.current
    async function refresh() {
      // Each read keeps its own controller: replacing it must not make the old read's
      // cancellation look like a failure of the new one.
      const request = new AbortController()
      controller?.abort()
      controller = request
      const current = () =>
        active && !request.signal.aborted && generation.current === mine
      try {
        const [next, table] = await Promise.all([
          getStationLoads(request.signal),
          canReadTables ? getServiceAlerts(request.signal) : null,
        ])
        if (current()) {
          setLoads(next)
          // A check that started before an action was recorded must not bring its
          // buttons back: an action already recorded here is kept (the server keeps
          // the first record too).
          setTables((current) =>
            table && current
              ? {
                  ...table,
                  alerts: table.alerts.map((alert) => {
                    const known = current.alerts.find((a) => a.id === alert.id)
                    return known?.action && !alert.action ? known : alert
                  }),
                }
              : table,
          )
          setError('')
        }
      } catch (e) {
        if (!current()) return
        // Signed out or access removed: drop the warnings, never show them as current.
        if (e instanceof ApiFailure && (e.status === 401 || e.status === 403)) {
          setLoads(null)
          setTables(null)
          if (e.status === 401) setAuth(false)
          else setAllowed(false)
          return
        }
        setError(e instanceof Error ? e.message : t('alerts.loadError'))
      }
    }
    void refresh()
    const timer = setInterval(() => void refresh(), ALERTS_REFRESH_MS)
    return () => {
      active = false
      clearInterval(timer)
      controller?.abort()
    }
  }, [allowed, canReadTables, session, t])

  if (!auth)
    return (
      <section className="alerts-notice">
        <h2>{t('alerts.signInTitle')}</h2>
        <a className="primary-button" href="#/staff">
          {t('alerts.signInLink')}
        </a>
      </section>
    )
  if (allowed === false)
    return <p className="alerts-notice">{t('alerts.noPermission')}</p>

  const overloaded = (loads || []).filter((s) => s.state === 'overloaded')
  const learning = (loads || []).filter((s) => s.state === 'learning')
  // Only stations with a measured normal level can be called normal.
  const measured = (loads || []).filter((s) => s.state === 'normal')
  return (
    <section className="alerts-workspace" aria-label={t('alerts.label')}>
      {error && (
        <p className="alerts-error" role="alert">
          {error}
        </p>
      )}
      {error && allowed === null && (
        <button onClick={restart}>{t('alerts.retry')}</button>
      )}
      {!loads && !error && allowed !== null && (
        <p role="status">{t('alerts.checking')}</p>
      )}
      {tables?.on_duty === false && <p>{t('alerts.offDuty')}</p>}
      {tables?.service_note && (
        <article
          className="alert-card"
          role="alert"
          aria-label={t('alerts.serviceSlow')}
        >
          <h2>{t('alerts.serviceSlow')}</h2>
          <p>
            {t('alerts.serviceSlowDetail', {
              slow: tables.service_note.slow_tables,
              open: tables.service_note.open_tables,
            })}
          </p>
          <p>
            {t('alerts.serviceSlowSince', {
              time: new Date(
                tables.service_note.detected_at,
              ).toLocaleTimeString(language, {
                hour: '2-digit',
                minute: '2-digit',
              }),
            })}
          </p>
          <p className="alert-action">
            <strong>{t('alerts.serviceSlowAction')}</strong>
          </p>
        </article>
      )}
      {!!tables?.not_notified && !tables.service_note && (
        <p className="alerts-learning">
          {t('alerts.heldBack', { count: tables.not_notified })}
        </p>
      )}
      {tables?.alerts.map((alert) => (
        <TableAlertCard
          alert={alert}
          key={alert.id}
          onRecorded={(updated) =>
            setTables(
              (current) =>
                current && {
                  ...current,
                  alerts: current.alerts.map((a) =>
                    a.id === updated.id ? updated : a,
                  ),
                },
            )
          }
        />
      ))}
      {tables?.learning && (
        <p className="alerts-learning">{t('alerts.tablesLearning')}</p>
      )}
      {overloaded.map((station) => (
        <article
          className="alert-card"
          role="alert"
          key={station.station_id}
          aria-label={t('alerts.stationOverloaded', { station: station.name })}
        >
          <h2>{t('alerts.stationOverloaded', { station: station.name })}</h2>
          <p>
            {t('alerts.openItems', {
              count: station.open_items,
              normal: station.normal_items,
            })}
          </p>
          <p>
            {t('alerts.tables', {
              tables: formatList(station.tables || [], language),
            })}
          </p>
          <p>
            <strong>
              {t('alerts.delay', {
                count: station.expected_delay_minutes ?? 0,
              })}
            </strong>
          </p>
        </article>
      ))}
      {loads && !overloaded.length && measured.length > 0 && (
        <p className="alerts-calm" role="status">
          {learning.length ? t('alerts.measuredNormal') : t('alerts.allNormal')}
        </p>
      )}
      {learning.map((station) => (
        <p className="alerts-learning" key={station.station_id}>
          {t('alerts.learning', { station: station.name })}
        </p>
      ))}
    </section>
  )
}
