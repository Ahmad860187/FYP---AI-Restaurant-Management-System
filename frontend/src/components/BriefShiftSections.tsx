import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'

const parts = ['morning', 'lunch', 'evening'] as const
const partLabels = {
  morning: 'prep.morning',
  lunch: 'prep.lunch',
  evening: 'prep.evening',
} as const
const actionLabels = {
  serve_ready: 'alerts.suggest.serve_ready',
  check_station: 'alerts.suggest.check_station',
  other: 'alerts.handledOtherwise',
} as const
type Brief = components['schemas']['ShiftBrief']

export function BriefShiftSections({ brief }: { brief: Brief }) {
  const { t, i18n } = useTranslation()
  const number = new Intl.NumberFormat(i18n.language)
  const day = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: 'medium',
    timeZone: 'UTC',
  })
  const formatDate = (value: string) => day.format(new Date(value))
  const plan = brief.prep
  const forecast = parts.flatMap((part) => {
    const estimate = plan?.demand?.[part]
    return estimate ? [{ part, estimate }] : []
  })
  const dishes =
    plan?.rows.filter((row) => parts.some((part) => row[part] != null)) ?? []
  const previous = brief.previous_shift

  return (
    <>
      {forecast.length > 0 && (
        <section aria-label={t('brief.forecast')}>
          <h2>{t('brief.forecast')}</h2>
          <p>
            {forecast
              .map(
                ({ part, estimate }) =>
                  t(partLabels[part]) +
                  ' · ' +
                  t('brief.orders', { count: estimate.expected_orders }),
              )
              .join(' / ')}
          </p>
          <details className="brief-compact-details">
            <summary>{t('brief.forecastBasis')}</summary>
            <p>{t('brief.forecastMethod')}</p>
            {forecast.map(({ part, estimate }) => (
              <p key={part}>
                <strong>{t(partLabels[part])}</strong>{' '}
                {Object.entries(estimate.orders_by_date)
                  .map(
                    ([date, count]) =>
                      formatDate(date) +
                      ' · ' +
                      t('brief.orders', { count }),
                  )
                  .join(' / ')}
              </p>
            ))}
          </details>
        </section>
      )}
      {dishes.length > 0 && (
        <section aria-label={t('brief.prep')}>
          <details className="brief-compact-details">
            <summary>{t('brief.prep')}</summary>
            <p>{t('brief.prepBasis')}</p>
            <ul>
              {dishes.map((dish) => (
                <li key={dish.item_id}>
                  <strong>{dish.item}</strong>{' '}
                  {parts
                    .flatMap((part) => {
                      const quantity = dish[part]
                      return quantity == null
                        ? []
                        : [
                            t(partLabels[part]) +
                              ' · ' +
                              number.format(quantity),
                          ]
                    })
                    .join(' / ')}
                  <details>
                    <summary>{t('prep.basis')}</summary>
                    {parts.map((part) => {
                      if (dish[part] == null) return null
                      const { dates, sold_out_dates } = dish.basis[part]
                      return (
                        <div key={part}>
                          <p>
                            <strong>{t(partLabels[part])}</strong>{' '}
                            {dates.map(formatDate).join(', ')}
                          </p>
                          {sold_out_dates.length > 0 && (
                            <p>
                              {t('prep.soldOutExcluded', {
                                dates: sold_out_dates
                                  .map(formatDate)
                                  .join(', '),
                              })}
                            </p>
                          )}
                        </div>
                      )
                    })}
                  </details>
                </li>
              ))}
            </ul>
          </details>
        </section>
      )}
      {previous &&
        (previous.warnings.length > 0 || previous.service_notes.length > 0) && (
          <section aria-label={t('brief.problems')}>
            <details className="brief-compact-details">
              <summary>{t('brief.problems')}</summary>
              {previous.service_notes.map((note, index) => (
                <p key={`${note.detected_at}-${index}`}>
                  {t('alerts.serviceSlowDetail', {
                    slow: note.slow_tables,
                    open: note.open_tables,
                  })}
                </p>
              ))}
              {previous.warnings.map((alert) => {
                const words = {
                  item: alert.item_name,
                  station: alert.station_name,
                }
                return (
                  <div key={alert.id}>
                    <p>
                      <strong>
                        {t('alerts.tableTitle', { table: alert.table_label })}
                      </strong>{' '}
                      {t('alerts.waiting', {
                        ...words,
                        waited: alert.waited_minutes,
                        usual: alert.usual_minutes,
                      })}
                    </p>
                    {alert.action && alert.acted_at && (
                      <p>
                        {t('alerts.recorded', {
                          action: t(actionLabels[alert.action], words),
                          time: new Date(alert.acted_at).toLocaleTimeString(
                            i18n.language,
                            {
                              timeZone: brief.timezone,
                              hour: '2-digit',
                              minute: '2-digit',
                            },
                          ),
                        })}
                      </p>
                    )}
                  </div>
                )
              })}
            </details>
          </section>
        )}
    </>
  )
}
