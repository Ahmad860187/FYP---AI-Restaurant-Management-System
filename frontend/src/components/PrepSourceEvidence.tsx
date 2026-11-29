import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'
import { SourceEvidence } from './SourceEvidence'

type S = components['schemas']

function businessDateLabel(day: string, language: string) {
  return new Intl.DateTimeFormat(language, {
    dateStyle: 'medium',
    timeZone: 'UTC',
  }).format(new Date(day))
}

export function OrderSourceLabel({
  order,
  timezone,
}: {
  order: S['ForecastOrderSource']
  timezone: string
}) {
  const { t, i18n } = useTranslation()
  return (
    <>
      <strong>
        {t('sourceEvidence.order', { number: order.display_number })}
      </strong>{' '}
      <bdi>
        {businessDateLabel(order.business_date, i18n.language)} ·{' '}
        {new Date(order.placed_at).toLocaleTimeString(i18n.language, {
          timeZone: timezone,
        })}
      </bdi>
    </>
  )
}

export function PrepSourceEvidence({
  plan,
  row,
  part,
  bookings,
  fromBrief = false,
  close,
}: {
  plan: S['PrepPlan']
  row: S['PrepSuggestion']
  part: S['PrepEvidence']['part']
  bookings: string
  fromBrief?: boolean
  close: () => void
}) {
  const { t, i18n } = useTranslation()
  const formatDate = (day: string) => businessDateLabel(day, i18n.language)
  const query = new URLSearchParams({
    business_date: plan.business_date,
    item_id: row.item_id,
    part,
  })
  if (!fromBrief) query.set('bookings', bookings)
  query.set('as_of', plan.today)
  const endpoint = fromBrief
    ? 'brief/prep-evidence'
    : 'prep-suggestions/evidence'
  return (
    <SourceEvidence<S['PrepEvidence']>
      id={fromBrief ? 'brief-prep-records' : 'prep-source-records'}
      context={
        row.item +
        ' · ' +
        t(`prep.${part}`) +
        ' · ' +
        formatDate(plan.business_date)
      }
      path={`/insights/${endpoint}?${query}`}
      close={close}
    >
      {(page) => (
        <>
          <p>{t('sourceEvidence.prepBasis')}</p>
          <p>{t('sourceEvidence.prepBookings', { count: page.bookings })}</p>
          {(page.quantity !== row[part] ||
            JSON.stringify(page.basis) !== JSON.stringify(row.basis[part])) && (
            <p role="alert">{t('brief.evidenceChanged')}</p>
          )}
          {page.quantity === null ? (
            <p>
              {page.basis.dates.length < page.minimum_sample_days
                ? t('prep.needHistory', {
                    available: page.basis.dates.length,
                    needed: page.minimum_sample_days,
                  })
                : t('sourceEvidence.prepUnavailable')}
            </p>
          ) : (
            <>
              <p>
                {t('sourceEvidence.prepQuantity', {
                  quantity: page.quantity,
                })}
              </p>
              {page.basis.typical_quantity !== null && (
                <p>
                  {t('prep.typical', {
                    quantity: page.basis.typical_quantity,
                  })}
                </p>
              )}
            </>
          )}
          {page.basis.dates.length > 0 && (
            <p>{page.basis.dates.map(formatDate).join(', ')}</p>
          )}
          {page.basis.sold_out_dates.length > 0 && (
            <p>
              {t('prep.soldOutExcluded', {
                dates: page.basis.sold_out_dates.map(formatDate).join(', '),
              })}
            </p>
          )}
          <p>{t('sourceEvidence.prepZero')}</p>
          {page.stockouts.map((record) => (
            <p key={record.business_date}>
              {t('prep.soldOutExcluded', {
                dates: formatDate(record.business_date),
              })}{' '}
              <bdi>
                {[record.starts_at, record.ends_at]
                  .map((instant) =>
                    instant
                      ? new Date(instant).toLocaleString(i18n.language, {
                          timeZone: page.timezone,
                        })
                      : t('evidence.open'),
                  )
                  .join(' – ')}
              </bdi>
            </p>
          ))}
          <ul className="brief-evidence-records">
            {page.records.map((order) => (
              <li key={order.id}>
                <OrderSourceLabel order={order} timezone={page.timezone} />
                <p>
                  {t('sourceEvidence.prepOrder', {
                    quantity: order.dish_quantity,
                    channel: t(
                      `evidence.filters.${order.channel}` as 'evidence.filters.dine_in',
                      { defaultValue: order.channel },
                    ),
                  })}
                </p>
              </li>
            ))}
          </ul>
        </>
      )}
    </SourceEvidence>
  )
}
