import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'
import { SourceEvidence } from './SourceEvidence'

type Schemas = components['schemas']
type Daily = Schemas['DailyFindings']
type Finding = Schemas['SalesFinding']
const hourLabel = (hour: number) =>
  `${String(hour).padStart(2, '0')}:00–${String((hour + 1) % 24).padStart(2, '0')}:00`

export function DailySalesFindings({ daily }: { daily: Daily }) {
  const { t, i18n } = useTranslation()
  const [source, setSource] = useState<{
    finding: Finding
    trigger: HTMLButtonElement
  } | null>(null)
  const path =
    source &&
    '/insights/brief/daily-sales-evidence?' +
      new URLSearchParams({
        business_date: daily.business_date,
        hour: String(source.finding.hour),
      })
  const stateMessage = (status: Daily['status'], missing: string[]) => {
    if (status === 'unavailable') return t('sourceEvidence.dailyUnavailable')
    if (status === 'insufficient_history')
      return t('sourceEvidence.dailyMissing', { dates: missing.join(', ') })
    return t('sourceEvidence.dailyNormal')
  }
  return (
    <section aria-label={t('sourceEvidence.dailyHeading')}>
      <h2>{t('sourceEvidence.dailyHeading')}</h2>
      {daily.status === 'unusual' ? (
        <>
          <p>{t('sourceEvidence.dailyBasis')}</p>
          <ul>
            {daily.findings.map((finding) => (
              <li key={finding.hour}>
                <bdi>
                  {hourLabel(finding.hour)} · {finding.difference}{' '}
                  {daily.currency}
                </bdi>{' '}
                <button
                  className="brief-evidence-link"
                  aria-haspopup="dialog"
                  onClick={(event) =>
                    setSource({ finding, trigger: event.currentTarget })
                  }
                >
                  {t('evidence.view')}
                </button>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p>{stateMessage(daily.status, daily.missing_dates)}</p>
      )}
      {source && path && (
        <SourceEvidence<Schemas['DailySalesEvidence']>
          id="daily-sales-source-records"
          context={hourLabel(source.finding.hour) + ' · ' + daily.business_date}
          path={path}
          close={() => {
            setSource(null)
            source.trigger.focus()
          }}
        >
          {(page) => (
            <>
              <p>{t('sourceEvidence.dailyBasis')}</p>
              {JSON.stringify(page.finding) !==
                JSON.stringify(source.finding) && (
                <p role="alert">{t('brief.evidenceChanged')}</p>
              )}
              {!page.finding && (
                <p>
                  {page.status === 'unusual'
                    ? t('sourceEvidence.dailyHourNormal')
                    : stateMessage(page.status, page.missing_dates)}
                </p>
              )}
              {page.finding && (
                <>
                  <p>
                    {t('sourceEvidence.dailyFigures', {
                      observed: page.finding.observed,
                      expected: page.finding.expected,
                      lower: page.finding.lower,
                      upper: page.finding.upper,
                      difference: page.finding.difference,
                      currency: page.currency,
                    })}
                  </p>
                  <ul>
                    {page.finding.history.map((sample) => (
                      <li key={sample.business_date}>
                        <bdi>
                          {sample.business_date} · {sample.net_sales}{' '}
                          {page.currency}
                        </bdi>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              <ul className="brief-evidence-records">
                {page.records.map((order) => (
                  <li key={order.id}>
                    <strong>
                      {t('sourceEvidence.order', {
                        number: order.display_number,
                      })}
                    </strong>{' '}
                    <bdi>
                      {order.business_date} ·{' '}
                      {new Date(order.placed_at).toLocaleString(i18n.language, {
                        timeZone: page.timezone,
                      })}
                    </bdi>
                    <p>
                      {t('sourceEvidence.salesOrder', {
                        gross: order.gross_sales,
                        discount: order.discounts,
                        net: order.net_sales,
                        currency: page.currency,
                      })}
                    </p>
                  </li>
                ))}
              </ul>
            </>
          )}
        </SourceEvidence>
      )}
    </section>
  )
}
