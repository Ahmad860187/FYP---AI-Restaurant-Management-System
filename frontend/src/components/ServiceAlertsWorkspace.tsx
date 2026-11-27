import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getStationLoads } from '../api/kitchen'
import type { StationLoad } from '../api/kitchen'
import { ApiFailure } from '../api/restaurant'
import { restoreSession, staffRequest, tenantPath } from '../api/staff'
import type { StaffAccess } from '../api/staff'
import { formatList } from '../domain/menu'
import './ServiceAlertsWorkspace.css'

/** How often the manager's screen checks the stations during service. */
export const ALERTS_REFRESH_MS = 15000

/**
 * Service alerts for the manager on the floor. An overloaded station is one warning
 * naming its tables and the expected delay (SCRUM-108); a station with too little
 * timing data says it is still learning instead of warning.
 */
export function ServiceAlertsWorkspace() {
  const { t, i18n } = useTranslation()
  const language = i18n.resolvedLanguage || 'en'
  const [auth, setAuth] = useState(true)
  const [allowed, setAllowed] = useState<boolean | null>(null)
  const [loads, setLoads] = useState<StationLoad[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    async function start() {
      try {
        await restoreSession()
        const access = await staffRequest<StaffAccess>(
          tenantPath + '/staff/access',
        )
        if (active) setAllowed(access.permissions.includes('kitchen.read'))
      } catch (e) {
        if (!active) return
        if (e instanceof ApiFailure && e.status === 401) setAuth(false)
        else setError(e instanceof Error ? e.message : t('alerts.loadError'))
      }
    }
    void start()
    return () => {
      active = false
    }
  }, [t])

  useEffect(() => {
    if (!allowed) return
    let active = true
    let controller: AbortController | undefined
    async function refresh() {
      controller?.abort()
      controller = new AbortController()
      try {
        const next = await getStationLoads(controller.signal)
        if (active) {
          setLoads(next)
          setError('')
        }
      } catch (e) {
        if (active && !controller.signal.aborted)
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
  }, [allowed, t])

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
  return (
    <section className="alerts-workspace" aria-label={t('alerts.label')}>
      {error && (
        <p className="alerts-error" role="alert">
          {error}
        </p>
      )}
      {!loads && !error && <p role="status">{t('alerts.checking')}</p>}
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
      {loads && !overloaded.length && (
        <p className="alerts-calm" role="status">
          {t('alerts.allNormal')}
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
