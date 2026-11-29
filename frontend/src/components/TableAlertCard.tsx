import { useTranslation } from 'react-i18next'
import type { TableAlert } from '../api/alerts'

/**
 * One table warning, readable on a phone held in one hand (SCRUM-105 AC2): the table,
 * one line on what is unusual, and one suggested action.
 */
export function TableAlertCard({ alert }: { alert: TableAlert }) {
  const { t } = useTranslation()
  const title = t('alerts.tableTitle', { table: alert.table_label })
  return (
    <article className="alert-card table-alert" role="alert" aria-label={title}>
      <h2>{title}</h2>
      <p>
        {t('alerts.waiting', {
          item: alert.item_name,
          waited: alert.waited_minutes,
          usual: alert.usual_minutes,
        })}
      </p>
      <p className="alert-action">
        <strong>
          {t(`alerts.suggest.${alert.suggestion}`, {
            item: alert.item_name,
            station: alert.station_name,
          })}
        </strong>
      </p>
    </article>
  )
}
