import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  getPriceEffect,
  getPriceEffectOrders,
  getSuggestionOutcomes,
} from '../api/suggestions'
import type {
  EffectOrders,
  OutcomeReport,
  PriceEffect,
} from '../api/suggestions'
import { cents, formatCents } from '../domain/menu'
import { suggestionTitle } from '../domain/suggestionText'
import { EvidenceDrawer } from './EvidenceDrawer'
import './DailySuggestions.css'

function money(
  amount: string,
  currency: string,
  language: string,
  signed = false,
) {
  const negative = amount.startsWith('-')
  const units = cents(negative ? amount.slice(1) : amount)
  const sign = units === 0n ? '' : negative ? '−' : signed ? '+' : ''
  return sign + formatCents(units, currency, language)
}

type ChosenAction = {
  approvalId: string
  title: string
  trigger: HTMLButtonElement
}

export function ActionOutcomes() {
  const { t } = useTranslation()
  const [expanded, setExpanded] = useState(false)
  return (
    <details
      className="ask-panel"
      onToggle={(event) => setExpanded(event.currentTarget.open)}
    >
      <summary>{t('outcomes.heading')}</summary>
      {expanded && <MonthlyOutcomes />}
    </details>
  )
}

function MonthlyOutcomes() {
  const { t, i18n } = useTranslation()
  const [month, setMonth] = useState('')
  const [report, setReport] = useState<OutcomeReport | null>(null)
  const [failed, setFailed] = useState(false)
  const [retry, setRetry] = useState(0)
  const [action, setAction] = useState<ChosenAction | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    void getSuggestionOutcomes(month, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setReport(value)
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true)
      })
    return () => controller.abort()
  }, [month, retry])

  const visible = report && (!month || report.month === month) ? report : null
  return (
    <>
      <p className="ask-hint">
        {t('outcomes.monthBasis')} {t('outcomes.comparisonNote')}
      </p>
      <label>
        {t('outcomes.month')}
        <input
          type="month"
          value={month || report?.month || ''}
          onChange={(event) => {
            setFailed(false)
            setReport(null)
            setMonth(event.target.value)
          }}
        />
      </label>
      {failed ? (
        <p role="alert">
          {t('outcomes.failed')}{' '}
          <button
            type="button"
            onClick={() => {
              setFailed(false)
              setRetry((value) => value + 1)
            }}
          >
            {t('suggestions.refresh')}
          </button>
        </p>
      ) : !visible ? (
        <p role="status">{t('app.loading')}</p>
      ) : (
        <>
          <h3>{t('outcomes.monthlyTotal')}</h3>
          {visible.totals.length === 0 && <p>{t('outcomes.noMeasured')}</p>}
          {visible.totals.map((total) => (
            <p key={total.currency}>
              <bdi>
                {money(
                  total.margin_difference,
                  total.currency,
                  i18n.language,
                  true,
                )}
              </bdi>
              {' · '}
              {t('outcomes.actionCount', { count: total.action_count })}
            </p>
          ))}
          {visible.actions.length === 0 && <p>{t('outcomes.empty')}</p>}
          <ul className="suggestion-list">
            {visible.actions.map((row) => {
              const item = row.suggestion
              const title = suggestionTitle(item, t)
              const id = item.price_approval_id
              const estimate = item.expected_effect
              const status =
                row.status === 'measured' &&
                row.margin_difference?.startsWith('-')
                  ? 'loss'
                  : row.status
              return (
                <li className="suggestion-card" key={item.id}>
                  <h3 dir="auto">{title}</h3>
                  <p>
                    {row.approved_on} ·{' '}
                    {t('outcomes.status.' + status, { defaultValue: status })}
                  </p>
                  {row.margin_difference !== null &&
                    row.margin_difference !== undefined &&
                    row.currency && (
                      <p>
                        <bdi>
                          {money(
                            row.margin_difference,
                            row.currency,
                            i18n.language,
                            true,
                          )}
                        </bdi>
                      </p>
                    )}
                  {row.reason && (
                    <p>
                      {t('outcomes.reasons.' + row.reason, {
                        defaultValue: t('outcomes.status.' + row.status, {
                          defaultValue: row.status,
                        }),
                      })}
                    </p>
                  )}
                  {row.status === 'measuring' && row.measured_from && (
                    <p>
                      {t('outcomes.resultFrom', { date: row.measured_from })}
                    </p>
                  )}
                  <p className="ask-hint">
                    {t('outcomes.originalEstimate')}{' '}
                    <bdi>
                      {estimate.amount}{' '}
                      {estimate.unit === 'minutes'
                        ? t('suggestions.minutes')
                        : estimate.unit}
                    </bdi>
                  </p>
                  {id && (
                    <button
                      type="button"
                      aria-haspopup="dialog"
                      onClick={(event) =>
                        setAction({
                          approvalId: id,
                          title,
                          trigger: event.currentTarget,
                        })
                      }
                    >
                      {t('outcomes.evidence')}
                    </button>
                  )}
                </li>
              )
            })}
          </ul>
        </>
      )}
      {action && (
        <OutcomeEvidence
          key={action.approvalId}
          action={action}
          close={() => {
            setAction(null)
            action.trigger.focus()
          }}
        />
      )}
    </>
  )
}

function OutcomeEvidence({
  action,
  close,
}: {
  action: ChosenAction
  close: () => void
}) {
  const { t, i18n } = useTranslation()
  const [result, setResult] = useState<PriceEffect | null>(null)
  const [detailFailed, setDetailFailed] = useState(false)
  const [window, setWindow] = useState<'before' | 'after'>('before')
  const [offset, setOffset] = useState(0)
  const [page, setPage] = useState<EffectOrders | null>(null)
  const [pageFailed, setPageFailed] = useState(false)
  const { approvalId } = action

  useEffect(() => {
    const controller = new AbortController()
    void getPriceEffect(approvalId, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setResult(value)
      })
      .catch(() => {
        if (!controller.signal.aborted) setDetailFailed(true)
      })
    return () => controller.abort()
  }, [approvalId])

  useEffect(() => {
    if (!result) return
    const controller = new AbortController()
    void getPriceEffectOrders(approvalId, window, offset, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setPage(value)
      })
      .catch(() => {
        if (!controller.signal.aborted) setPageFailed(true)
      })
    return () => controller.abort()
  }, [approvalId, result, window, offset])

  function choose(next: 'before' | 'after', pageOffset: number) {
    if (next === window && pageOffset === offset) return
    setPage(null)
    setPageFailed(false)
    setWindow(next)
    setOffset(pageOffset)
  }

  const period = result?.[window]
  const comparisonWindows = result ? [result.before, result.after] : []
  const stale = Boolean(
    page && period && page.dishes_sold !== period.dishes_sold,
  )
  const failed = detailFailed || pageFailed
  return (
    <EvidenceDrawer
      id="action-outcome-evidence"
      title={t('outcomes.evidence')}
      context={action.title}
      closeLabel={t('sourceEvidence.close')}
      onClose={close}
      busy={!failed && (!result || !page)}
    >
      {failed && <p role="alert">{t('outcomes.failed')}</p>}
      {result && (
        <>
          <p>
            {t('outcomes.method')} {t('outcomes.comparisonNote')}
          </p>
          <p>
            {t('outcomes.price')}{' '}
            <bdi>
              {result.approval.old_price} → {result.approval.new_price}{' '}
              {result.approval.currency}
            </bdi>
            {' · '}
            {t('outcomes.cost')}{' '}
            <bdi>
              {result.cost_per_dish} {result.approval.currency}
            </bdi>
          </p>
          {result.outcome.margin_difference !== null &&
            result.outcome.expected_margin !== null &&
            result.outcome.observed_margin !== null && (
              <dl className="suggestion-evidence">
                <div>
                  <dt>{t('outcomes.expected')}</dt>
                  <dd>
                    <bdi>
                      {money(
                        result.outcome.expected_margin,
                        result.approval.currency,
                        i18n.language,
                      )}
                    </bdi>
                  </dd>
                </div>
                <div>
                  <dt>{t('outcomes.observed')}</dt>
                  <dd>
                    <bdi>
                      {money(
                        result.outcome.observed_margin,
                        result.approval.currency,
                        i18n.language,
                      )}
                    </bdi>
                  </dd>
                </div>
                <div>
                  <dt>{t('outcomes.difference')}</dt>
                  <dd>
                    <bdi>
                      {money(
                        result.outcome.margin_difference,
                        result.approval.currency,
                        i18n.language,
                        true,
                      )}
                    </bdi>
                  </dd>
                </div>
              </dl>
            )}
          <table className="outcome-inputs">
            <caption>{t('outcomes.comparisonInputs')}</caption>
            <thead>
              <tr>
                <td />
                <th scope="col">{t('outcomes.before')}</th>
                <th scope="col">{t('outcomes.after')}</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">{t('outcomes.dates')}</th>
                {comparisonWindows.map((period) => (
                  <td key={period.start_date}>
                    <bdi>{period.start_date}</bdi> –{' '}
                    <bdi>{period.end_date}</bdi>
                  </td>
                ))}
              </tr>
              <tr>
                <th scope="row">{t('outcomes.dishesSold')}</th>
                {comparisonWindows.map((period) => (
                  <td key={period.start_date}>{period.dishes_sold}</td>
                ))}
              </tr>
              <tr>
                <th scope="row">{t('outcomes.openDays')}</th>
                {comparisonWindows.map((period) => (
                  <td key={period.start_date}>{period.open_days}</td>
                ))}
              </tr>
              <tr>
                <th scope="row">{t('outcomes.marginPerOpenDay')}</th>
                {comparisonWindows.map((period) => (
                  <td key={period.start_date}>
                    {period.margin_per_day === null ? (
                      '—'
                    ) : (
                      <bdi>
                        {money(
                          period.margin_per_day,
                          result.approval.currency,
                          i18n.language,
                        )}
                      </bdi>
                    )}
                  </td>
                ))}
              </tr>
            </tbody>
          </table>
          <div className="suggestion-actions">
            <button
              type="button"
              aria-pressed={window === 'before'}
              onClick={() => choose('before', 0)}
            >
              {t('outcomes.before')}
            </button>
            <button
              type="button"
              aria-pressed={window === 'after'}
              onClick={() => choose('after', 0)}
            >
              {t('outcomes.after')}
            </button>
          </div>
          {stale && <p role="alert">{t('outcomes.evidenceChanged')}</p>}
          {page && !stale && (
            <>
              <ul className="brief-evidence-records">
                {page.rows.map((row) => (
                  <li key={row.order_id}>
                    {t('outcomes.order', { number: row.display_number })} ·{' '}
                    {row.business_date}
                    {' · '}
                    {t('outcomes.dishCount', { count: row.dishes_sold })}
                  </li>
                ))}
              </ul>
              <div className="suggestion-actions">
                {offset > 0 && (
                  <button
                    type="button"
                    onClick={() => choose(window, Math.max(0, offset - 50))}
                  >
                    {t('outcomes.previous')}
                  </button>
                )}
                {page.next_offset !== null && (
                  <button
                    type="button"
                    onClick={() => choose(window, page.next_offset ?? 0)}
                  >
                    {t('outcomes.next')}
                  </button>
                )}
              </div>
            </>
          )}
        </>
      )}
    </EvidenceDrawer>
  )
}
