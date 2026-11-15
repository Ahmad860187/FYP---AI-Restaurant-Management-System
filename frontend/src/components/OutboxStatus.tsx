import { useTranslation } from 'react-i18next'
import { postOrder } from '../api/restaurant'
import type { OutboxEntry } from '../offline/outbox'
import { useOutbox } from '../offline/useOutbox'

// The key captured with the order is sent on every retry, so it applies once.
const sendOrder = (entry: OutboxEntry) => postOrder(entry.body, entry.key, true)

/** Orders saved on this device while the server was unreachable, and what became of them. */
export function OutboxStatus() {
  const { t, i18n } = useTranslation()
  const { entries, sent, sendNow, discard, clearSent } = useOutbox(sendOrder)
  const waiting = entries.filter((entry) => !entry.refused)
  const refused = entries.filter((entry) => entry.refused)
  if (!entries.length && !sent.length) return null
  const time = (entry: OutboxEntry) =>
    new Date(entry.createdAt).toLocaleTimeString(i18n.resolvedLanguage, {
      hour: '2-digit',
      minute: '2-digit',
    })
  return (
    <section className="outbox-status" aria-label={t('outbox.label')}>
      {waiting.length > 0 && (
        <p role="status">
          {t('outbox.waiting', { count: waiting.length })}{' '}
          <button onClick={() => void sendNow()}>{t('outbox.sendNow')}</button>
        </p>
      )}
      {refused.map((entry) => (
        <p key={entry.key} role="alert">
          {t('outbox.refused', {
            time: time(entry),
            message: entry.refused?.message,
          })}{' '}
          <button onClick={() => discard(entry.key)}>
            {t('outbox.discard')}
          </button>
        </p>
      ))}
      {sent.length > 0 && (
        <p role="status">
          {t('outbox.sent', { numbers: sent.join(', '), count: sent.length })}{' '}
          <button onClick={clearSent}>{t('order.dismiss')}</button>
        </p>
      )}
    </section>
  )
}
