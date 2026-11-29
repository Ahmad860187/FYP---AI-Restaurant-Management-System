import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { recordAlertAction } from '../api/alerts'
import type { AlertAction, TableAlert } from '../api/alerts'

export function TableAlertDetail({ alert }: { alert: TableAlert }) {
  const { t } = useTranslation()
  if (alert.kind === 'service_request' || alert.kind === 'remake') {
    return t(`alerts.incident.${alert.kind}`, {
      count: alert.incident_count ?? 0,
      usual: alert.usual_count,
    })
  }
  return t('alerts.waiting', {
    item: alert.item_name,
    waited: alert.waited_minutes,
    usual: alert.usual_minutes,
  })
}

type Props = { alert: TableAlert; onRecorded: (alert: TableAlert) => void }

/**
 * One table warning, readable on a phone held in one hand (SCRUM-105 AC2): the table,
 * one line on what is unusual, and one suggested action. Tapping the action records
 * that it was done, attached to the visit's warning (SCRUM-107).
 */
export function TableAlertCard({ alert, onRecorded }: Props) {
  const { t, i18n } = useTranslation()
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const title = t('alerts.tableTitle', { table: alert.table_label })
  const words = { item: alert.item_name, station: alert.station_name }

  async function record(action: AlertAction) {
    if (saving) return
    setSaving(true)
    setError('')
    try {
      onRecorded(await recordAlertAction(alert.id, action))
    } catch {
      setError(t('alerts.actionFailed'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <article className="alert-card table-alert" role="alert" aria-label={title}>
      <h2>{title}</h2>
      <p>
        <TableAlertDetail alert={alert} />
      </p>
      {alert.action ? (
        <p className="alert-done">
          {t('alerts.recorded', {
            action:
              alert.action === 'other'
                ? t('alerts.handledOtherwise')
                : t(`alerts.suggest.${alert.action}`, words),
            time: new Date(alert.acted_at ?? '').toLocaleTimeString(
              i18n.resolvedLanguage || 'en',
              { hour: '2-digit', minute: '2-digit' },
            ),
          })}
        </p>
      ) : (
        <div className="alert-buttons">
          <button
            className="primary-button"
            disabled={saving}
            onClick={() => void record(alert.suggestion)}
          >
            {t(`alerts.suggest.${alert.suggestion}`, words)}
          </button>
          <button disabled={saving} onClick={() => void record('other')}>
            {t('alerts.handledOtherwise')}
          </button>
        </div>
      )}
      {error && <p className="alerts-error">{error}</p>}
    </article>
  )
}
