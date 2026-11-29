import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'
import { staffRequest, tenantPath } from '../api/staff'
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
  suggestions = false,
  canOpenRecords = true,
}: {
  daily: Daily
  suggestions?: boolean
  /** Order-level sales need reports.read; a brief.read-only member sees the finding only. */
  canOpenRecords?: boolean
}) {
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
  const heading = t(
    suggestions
      ? 'sourceEvidence.dailySuggestions'
      : 'sourceEvidence.dailyHeading',
  )
  return (
    <section aria-label={heading}>
      <h2>{heading}</h2>
      {suggestions && (
        <p>
          {t('brief.covers', {
            date: daily.business_date,
            timezone: daily.timezone,
          })}
        </p>
      )}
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
                    {t(
                      suggestions
                        ? 'sourceEvidence.dailyReviewOrders'
                        : 'evidence.view',
                    )}
                  </button>
                )}
                <FindingCause finding={finding} currency={daily.currency} />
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
                  <FindingCause
                    finding={page.finding}
                    currency={page.currency}
                  />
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
      )}
    </section>
  )
}

export function DailySalesSuggestions() {
  const { t } = useTranslation()
  const [daily, setDaily] = useState<Daily | 'unavailable' | null>(null)
  useEffect(() => {
    let controller: AbortController | undefined
    function load() {
      controller?.abort()
      const request = new AbortController()
      controller = request
      void staffRequest<Daily>(
        tenantPath + '/insights/daily-findings',
        'GET',
        undefined,
        request.signal,
      )
        .then((result) => {
          if (!request.signal.aborted) setDaily(result)
        })
        .catch(() => {
          if (!request.signal.aborted) setDaily('unavailable')
        })
    }
    function changeSession() {
      setDaily(null)
      load()
    }
    load()
    window.addEventListener('staff-session-changed', changeSession)
    return () => {
      controller?.abort()
      window.removeEventListener('staff-session-changed', changeSession)
    }
  }, [])

  return (
    <div className="ask-panel">
      {daily === null && <p role="status">{t('app.loading')}</p>}
      {daily === 'unavailable' && <p role="alert">{t('evidence.failure')}</p>}
      {daily && daily !== 'unavailable' && (
        <DailySalesFindings daily={daily} suggestions />
      )}
    </div>
  )
}
