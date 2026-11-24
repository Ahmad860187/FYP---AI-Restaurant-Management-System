import { useEffect, useState, useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'
import { getDisconnectedAt, subscribeConnection } from '../connectivity'
import { isGuestSendUnconfirmed, subscribeGuestSend } from '../domain/guestSend'
import './ConnectionStatus.css'

/**
 * Guests reading the menu from a table code get guest wording (SCRUM-54). While a
 * guest's order is unconfirmed it may already be in the kitchen, so the banner never
 * tells them to order through a waiter (SCRUM-55).
 */
export function ConnectionStatus({ guest = false }: { guest?: boolean }) {
  const { t, i18n } = useTranslation()
  const since = useSyncExternalStore(subscribeConnection, getDisconnectedAt)
  const pending = useSyncExternalStore(
    subscribeGuestSend,
    isGuestSendUnconfirmed,
  )
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    if (since === null) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [since])
  if (since === null) return null
  const seconds = Math.max(0, Math.floor((now - since) / 1000))
  return (
    <aside className="connection-banner" aria-label={t('connection.title')}>
      <strong role="status">{t('connection.offline')}</strong>
      <span role="timer" aria-live="off">
        {t('connection.elapsed', {
          seconds: new Intl.NumberFormat(i18n.resolvedLanguage).format(seconds),
        })}
      </span>
      <p>
        {t(
          !guest
            ? 'connection.limit'
            : pending
              ? 'guest.offlinePending'
              : 'connection.guestLimit',
        )}
      </p>
    </aside>
  )
}
