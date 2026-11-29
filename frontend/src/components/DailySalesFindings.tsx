import { useState } from 'react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'
import { SourceEvidence } from './SourceEvidence'

type Schemas = components['schemas']
type Daily = Schemas['DailyFindings']
type Finding = Schemas['SalesFinding']
const hourLabel = (hour: number) =>
  `${String(hour).padStart(2, '0')}:00–${String((hour + 1) % 24).padStart(2, '0')}:00`

function FindingCause({
  finding,
  currency,
}: {
  finding: Finding
  currency: Daily['currency']
}) {
  const { t } = useTranslation()
  const cause = finding.cause
  if (!cause) return <p>{t('sourceEvidence.dailyNoCause')}</p>
  const labels: Record<string, string> = {
    discounts: t('evidence.fields.discounts'),
    'channel:dine_in': t('evidence.filters.dine_in'),
    'channel:takeaway': t('evidence.filters.takeaway'),
  }
  const key = cause.contributor_key.slice(
    0,
    cause.contributor_key.lastIndexOf(':'),
  )
  return (
    <p>
      {t('sourceEvidence.dailyCause', {
        date: cause.comparison_date,
        label: labels[key] ?? cause.label,
        amount: cause.change,
        currency,
      })}
    </p>
  )
}

export function DailySalesFindings({
  daily,
  canOpenRecords = true,
}: {
  daily: Daily
  canOpenRecords?: boolean
}) {
  const { t } = useTranslation()
  const [source, setSource] = useState<{
    finding: Finding
    trigger: HTMLButtonElement
  } | null>(null)
  const heading = t('sourceEvidence.dailyHeading')
  return (
    <section aria-label={heading}>
      <h2>{heading}</h2>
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
                {canOpenRecords && (
                  <button
                    className="brief-evidence-link"
                    aria-haspopup="dialog"
                    onClick={(event) =>
                      setSource({ finding, trigger: event.currentTarget })
                    }
                  >
                    {t('evidence.view')}
                  </button>
                )}
                <FindingCause finding={finding} currency={daily.currency} />
              </li>
            ))}
          </ul>
        </>
      ) : (
        <DailyFindingState
          status={daily.status}
          missing={daily.missing_dates}
        />
      )}
      {canOpenRecords && source && (
        <DailySalesOrderEvidence
          businessDate={daily.business_date}
          hour={source.finding.hour}
          finding={source.finding}
          close={() => {
            setSource(null)
            source.trigger.focus()
          }}
        />
      )}
    </section>
  )
}

function DailyFindingState({
  status,
  missing,
  withinHour,
}: {
  status: Daily['status']
  missing: string[]
  withinHour?: boolean
}) {
  const { t } = useTranslation()
  if (status === 'unavailable')
    return <p>{t('sourceEvidence.dailyUnavailable')}</p>
  if (status === 'insufficient_history')
    return (
      <p>{t('sourceEvidence.dailyMissing', { dates: missing.join(', ') })}</p>
    )
  return (
    <p>
      {t(
        withinHour && status === 'unusual'
          ? 'sourceEvidence.dailyHourNormal'
          : 'sourceEvidence.dailyNormal',
      )}
    </p>
  )
}

export function DailySalesOrderEvidence({
  businessDate,
  hour,
  finding,
  snapshot,
  close,
}: {
  businessDate: string
  hour: number
  finding?: Finding
  snapshot?: ReactNode
  close: () => void
}) {
  const { t, i18n } = useTranslation()
  const path =
    '/insights/brief/daily-sales-evidence?' +
    new URLSearchParams({ business_date: businessDate, hour: String(hour) })
  return (
    <SourceEvidence<Schemas['DailySalesEvidence']>
      id="daily-sales-source-records"
      context={hourLabel(hour) + ' · ' + businessDate}
      path={path}
      close={close}
    >
      {(page) => (
        <>
          {snapshot}
          <p>{t('sourceEvidence.dailyBasis')}</p>
          {finding &&
            JSON.stringify(page.finding) !== JSON.stringify(finding) && (
              <p role="alert">{t('brief.evidenceChanged')}</p>
            )}
          {!page.finding && (
            <DailyFindingState
              status={page.status}
              missing={page.missing_dates}
              withinHour
            />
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
              <FindingCause finding={page.finding} currency={page.currency} />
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
                {order.cause_amount != null && (
                  <p>
                    {t('sourceEvidence.dailyCauseAmount', {
                      amount: order.cause_amount,
                      currency: page.currency,
                    })}
                  </p>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </SourceEvidence>
  )
}
