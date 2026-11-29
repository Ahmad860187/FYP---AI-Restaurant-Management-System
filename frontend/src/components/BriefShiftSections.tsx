import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'
import {
  BriefDemandEvidence,
  BriefPreviousEvidence,
  PreviousWarning,
} from './BriefShiftEvidence'
import type { PreviousRecord } from './BriefShiftEvidence'
import { PrepSourceEvidence } from './PrepSourceEvidence'

const parts = ['morning', 'lunch', 'evening'] as const
const partLabels = {
  morning: 'prep.morning',
  lunch: 'prep.lunch',
  evening: 'prep.evening',
} as const
type Brief = components['schemas']['ShiftBrief']
type Part = (typeof parts)[number]
type Source =
  | { kind: 'demand'; part: Part }
  | { kind: 'prep'; part: Part; dish: components['schemas']['PrepSuggestion'] }
  | { kind: 'previous'; record: PreviousRecord }

export function BriefShiftSections({ brief }: { brief: Brief }) {
  const { t, i18n } = useTranslation()
  const [selection, setSelection] = useState<{
    source: Source
    trigger: HTMLButtonElement
  } | null>(null)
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
  const source = selection?.source
  const close = () => {
    setSelection(null)
    selection?.trigger.focus()
  }
  const evidence = (source: Source, label: string) => (
    <button
      type="button"
      className="brief-evidence-link"
      aria-haspopup="dialog"
      aria-label={t('brief.viewNamedEvidence', { label })}
      onClick={(event) =>
        setSelection({ source, trigger: event.currentTarget })
      }
    >
      {t('evidence.view')}
    </button>
  )

  return (
    <>
      {forecast.length > 0 && (
        <section aria-label={t('brief.forecast')}>
          <h2>{t('brief.forecast')}</h2>
          {forecast.map(({ part, estimate }) => (
            <p className="brief-figure" key={part}>
              <span>
                {t(partLabels[part])} ·{' '}
                {t('brief.orders', { count: estimate.expected_orders })}
              </span>
              {evidence({ kind: 'demand', part }, t(partLabels[part]))}
            </p>
          ))}
          <details className="brief-compact-details">
            <summary>{t('brief.forecastBasis')}</summary>
            <p>{t('brief.forecastMethod')}</p>
            {forecast.map(({ part, estimate }) => (
              <p key={part}>
                <strong>{t(partLabels[part])}</strong>{' '}
                {Object.entries(estimate.orders_by_date)
                  .map(
                    ([date, count]) =>
                      formatDate(date) + ' · ' + t('brief.orders', { count }),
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
                  <strong>{dish.item}</strong>
                  {parts.map((part) => {
                    const quantity = dish[part]
                    if (quantity == null) return null
                    return (
                      <p className="brief-figure" key={part}>
                        <span>
                          {t(partLabels[part])} · {number.format(quantity)}
                        </span>
                        {evidence(
                          { kind: 'prep', part, dish },
                          dish.item + ' · ' + t(partLabels[part]),
                        )}
                      </p>
                    )
                  })}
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
              {previous.service_notes.map((note) => (
                <p className="brief-figure" key={note.id}>
                  <span>
                    {t('alerts.serviceSlowDetail', {
                      slow: note.slow_tables,
                      open: note.open_tables,
                    })}
                  </span>
                  {evidence(
                    { kind: 'previous', record: note },
                    t('alerts.serviceSlow'),
                  )}
                </p>
              ))}
              {previous.warnings.map((alert) => (
                <div className="brief-figure" key={alert.id}>
                  <div>
                    <PreviousWarning record={alert} timezone={brief.timezone} />
                  </div>
                  {evidence(
                    { kind: 'previous', record: alert },
                    t('alerts.tableTitle', { table: alert.table_label }),
                  )}
                </div>
              ))}
            </details>
          </section>
        )}
      {source?.kind === 'demand' && plan && (
        <BriefDemandEvidence plan={plan} part={source.part} close={close} />
      )}
      {source?.kind === 'prep' && plan && (
        <PrepSourceEvidence
          plan={plan}
          row={source.dish}
          part={source.part}
          bookings="0"
          fromBrief
          close={close}
        />
      )}
      {source?.kind === 'previous' && previous && (
        <BriefPreviousEvidence
          shift={previous.shift}
          record={source.record}
          timezone={brief.timezone}
          close={close}
        />
      )}
    </>
  )
}
