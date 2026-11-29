import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { staffRequest, tenantPath } from '../api/staff'
import { ApiFailure } from '../api/restaurant'
import type { components } from '../api/schema'
import { SourceEvidence } from './SourceEvidence'

const parts = ['morning', 'lunch', 'evening'] as const
type Plan = components['schemas']['PrepPlan']

export function PrepSuggestions() {
  const { t, i18n } = useTranslation()
  const dateFormatter = new Intl.DateTimeFormat(i18n.resolvedLanguage, {
    dateStyle: 'medium',
    timeZone: 'UTC',
  })
  const formatDate = (day: string) => dateFormatter.format(new Date(day))
  const [plan, setPlan] = useState<Plan | null>(null)
  const [minDate, setMinDate] = useState<string>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [bookings, setBookings] = useState<
    Record<(typeof parts)[number], string>
  >({
    morning: '0',
    lunch: '0',
    evening: '0',
  })
  const [source, setSource] = useState<{
    row: Plan['rows'][number]
    part: (typeof parts)[number]
    trigger: HTMLButtonElement
  } | null>(null)

  async function suggest(data: FormData) {
    setBusy(true)
    setError('')
    setPlan(null)
    setSource(null)
    const query = new URLSearchParams({
      business_date: String(data.get('business_date')),
    })
    const entered = {
      morning: String(data.get('morning')),
      lunch: String(data.get('lunch')),
      evening: String(data.get('evening')),
    }
    for (const part of parts) query.set(part + '_bookings', entered[part])
    try {
      const next = await staffRequest<Plan>(
        tenantPath + '/insights/prep-suggestions?' + query.toString(),
      )
      setMinDate(next.today)
      setBookings(entered)
      setPlan(next)
    } catch (failure) {
      setError(
        failure instanceof ApiFailure && failure.code === 'prep_date_in_past'
          ? t('prep.pastDate')
          : t('prep.error'),
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <details className="kitchen-prep">
      <summary>{t('prep.heading')}</summary>
      <p>{t('prep.bookingsHelp')}</p>
      <form
        className="kitchen-controls"
        onSubmit={(event) => {
          event.preventDefault()
          void suggest(new FormData(event.currentTarget))
        }}
      >
        <label>
          {t('prep.date')}
          <input type="date" name="business_date" min={minDate} required />
        </label>
        {parts.map((part) => (
          <label key={part}>
            {t(`prep.${part}`)}
            <input
              type="number"
              name={part}
              min={0}
              max={1000}
              inputMode="numeric"
              required
            />
          </label>
        ))}
        <button disabled={busy}>{t('prep.calculate')}</button>
      </form>
      {error && <p role="alert">{error}</p>}
      {plan && (
        <>
          <p role="status">
            {t('prep.sample', {
              date: formatDate(plan.business_date),
              timezone: plan.timezone,
              count: plan.sample_days,
            })}
          </p>
          {plan.sample_days < plan.minimum_sample_days ? (
            <p>
              {t('prep.needHistory', {
                available: plan.sample_days,
                needed: plan.minimum_sample_days,
              })}
            </p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th scope="col">{t('prep.dish')}</th>
                  {parts.map((part) => (
                    <th key={part} scope="col">
                      {t(`prep.${part}`)}
                    </th>
                  ))}
                  <th scope="col">{t('prep.costs')}</th>
                </tr>
              </thead>
              <tbody>
                {plan.rows.map((row) => (
                  <tr key={row.item_id}>
                    <th scope="row">{row.item}</th>
                    {parts.map((part) => {
                      const basis = row.basis[part]
                      const shortHistory =
                        basis.dates.length < plan.minimum_sample_days
                      return (
                        <td key={part}>
                          {row[part] ??
                            (shortHistory
                              ? t('prep.needHistory', {
                                  available: basis.dates.length,
                                  needed: plan.minimum_sample_days,
                                })
                              : t('prep.noItemHistory'))}
                          {basis.bookings_ignored && (
                            <p>{t('prep.bookingsIgnored')}</p>
                          )}
                          {(basis.dates.length > 0 ||
                            basis.sold_out_dates.length > 0) && (
                            <details>
                              <summary>{t('prep.basis')}</summary>
                              {basis.typical_quantity != null && (
                                <p>
                                  {t('prep.typical', {
                                    quantity: basis.typical_quantity,
                                  })}
                                </p>
                              )}
                              {basis.bookings_raised_quantity && (
                                <p>{t('prep.bookingsRaised')}</p>
                              )}
                              {basis.dates.length > 0 && (
                                <p>{basis.dates.map(formatDate).join(', ')}</p>
                              )}
                              {basis.sold_out_dates.length > 0 && (
                                <p>
                                  {t('prep.soldOutExcluded', {
                                    dates: basis.sold_out_dates
                                      .map(formatDate)
                                      .join(', '),
                                  })}
                                </p>
                              )}
                            </details>
                          )}
                          {basis &&
                            (row[part] !== null || basis.dates.length > 0) && (
                              <button
                                aria-haspopup="dialog"
                                onClick={(event) =>
                                  setSource({
                                    row,
                                    part,
                                    trigger: event.currentTarget,
                                  })
                                }
                              >
                                {t('evidence.view')}
                              </button>
                            )}
                        </td>
                      )
                    })}
                    <td>
                      <p>
                        {t('prep.wastePerPortion', {
                          amount:
                            row.waste_per_extra_portion == null
                              ? t('prep.missingCost')
                              : `${row.waste_per_extra_portion} ${plan.currency}`,
                        })}
                      </p>
                      <p>
                        {t('prep.salesPerPortion', {
                          amount:
                            row.sales_per_missing_portion == null
                              ? t('prep.missingCost')
                              : `${row.sales_per_missing_portion} ${plan.currency}`,
                        })}
                      </p>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
      {plan && source && (
        <SourceEvidence<components['schemas']['PrepEvidence']>
          id="prep-source-records"
          context={
            source.row.item +
            ' · ' +
            t(`prep.${source.part}`) +
            ' · ' +
            formatDate(plan.business_date)
          }
          path={
            '/insights/prep-suggestions/evidence?' +
            new URLSearchParams({
              business_date: plan.business_date,
              item_id: source.row.item_id,
              part: source.part,
              bookings: bookings[source.part],
              as_of: plan.today,
            })
          }
          close={() => {
            setSource(null)
            source.trigger.focus()
          }}
        >
          {(page) => (
            <>
              <p>{t('sourceEvidence.prepBasis')}</p>
              <p>
                {t('sourceEvidence.prepBookings', { count: page.bookings })}
              </p>
              {(page.quantity !== source.row[source.part] ||
                JSON.stringify(page.basis) !==
                  JSON.stringify(source.row.basis[source.part])) && (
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
                    <strong>
                      {t('sourceEvidence.order', {
                        number: order.display_number,
                      })}
                    </strong>{' '}
                    <bdi>
                      {formatDate(order.business_date)} ·{' '}
                      {new Date(order.placed_at).toLocaleTimeString(
                        i18n.language,
                        {
                          timeZone: page.timezone,
                        },
                      )}
                    </bdi>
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
      )}
    </details>
  )
}
