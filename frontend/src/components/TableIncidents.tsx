import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { logTableIncident } from '../api/alerts'
import type { TableIncident } from '../api/alerts'
import { requireConnection } from '../connectivity'
import { isRefusal, pendingAttempt, sendAttempt } from '../domain/attempts'

export function TableIncidents({ order }: { order: string }) {
  const { t } = useTranslation()
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const scope = `table-incident:${order}`
  const pending = pendingAttempt<TableIncident>(scope)?.body.kind

  async function record(kind: TableIncident['kind']) {
    setSaving(true)
    setMessage('')
    setError('')
    try {
      requireConnection()
      await sendAttempt(scope, { kind }, (body, key) =>
        logTableIncident(order, body, key),
      )
      setMessage(t(`tableIncidents.saved.${kind}`))
    } catch (failure) {
      setError(
        isRefusal(failure) && failure.code === 'table_order_closed'
          ? t('tableIncidents.closed')
          : t('tableIncidents.failed'),
      )
    } finally {
      setSaving(false)
    }
  }

  return (
    <fieldset className="bills-discount-panel" disabled={saving}>
      <legend>{t('tableIncidents.label')}</legend>
      <div className="bills-actions">
        {(['service_request', 'remake'] as const).map((kind) => (
          <button
            type="button"
            key={kind}
            disabled={!!pending && pending !== kind}
            onClick={() => void record(kind)}
          >
            {t(`tableIncidents.${pending === kind ? 'retry' : 'log'}.${kind}`)}
          </button>
        ))}
      </div>
      {message && <p role="status">{message}</p>}
      {error && <p role="alert">{error}</p>}
    </fieldset>
  )
}
