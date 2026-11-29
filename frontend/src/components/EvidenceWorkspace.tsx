import { metricText } from '../domain/metricText'
import { useTranslation } from 'react-i18next'
import { cents, formatCents } from '../domain/menu'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { components } from '../api/schema'
import { restoreSession, staffRequest, tenantPath } from '../api/staff'
import type { StaffAccess } from '../api/staff'
import { EvidenceDrawer } from './EvidenceDrawer'
import { ApiFailure } from '../api/restaurant'
import './EvidenceWorkspace.css'

type S = components['schemas']
type Result = S['MetricResult']
type Page = S['EvidencePage']

export function EvidenceWorkspace() {
  const { t, i18n } = useTranslation()
  const label = (key: string) =>
    t(`evidence.fields.${key}` as 'evidence.fields.net_sales', {
      defaultValue: t(`evidence.filters.${key}` as 'evidence.filters.channel', {
        defaultValue: key,
      }),
    })
  const [dish, setDish] = useState<string | null>(null)
  const money = (value: string, unit: string) =>
    /^(USD|LBP)$/.test(unit)
      ? formatCents(cents(value), unit, i18n.language)
      : `${value} ${t(`evidence.units.${unit}` as 'evidence.units.hours', { defaultValue: unit })}`
  const valueText = (
    key: string,
    value: unknown,
    values: Record<string, unknown>,
  ) => {
    if (value === null) return t('evidence.open')
    if (
      [
        'created_at',
        'started_at',
        'ended_at',
        'counted_from',
        'counted_until',
      ].includes(key) &&
      typeof value === 'string'
    )
      return new Date(value).toLocaleString(i18n.language, {
        timeZone:
          page?.timezone ||
          drawerResult?.interpretation.timezone ||
          result?.interpretation.timezone ||
          'Asia/Beirut',
      })
    if (
      ['net_sales', 'gross_sales', 'discounts', 'unit_price'].includes(key) &&
      typeof value === 'string' &&
      typeof values.currency === 'string'
    )
      return money(value, values.currency)
    if (['channel', 'reason'].includes(key) && typeof value === 'string')
      return t(`evidence.filters.${value}` as 'evidence.filters.dine_in', {
        defaultValue: value,
      })
    return String(value)
  }
  const [allowed, setAllowed] = useState(false)
  const [checking, setChecking] = useState(true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [date, setDate] = useState('')
  const [metric, setMetric] = useState('sales_summary')
  const [result, setResult] = useState<Result | null>(null)
  const [page, setPage] = useState<Page | null>(null)
  const [drawerResult, setDrawerResult] = useState<Result | null>(null)
  const trigger = useRef<HTMLButtonElement | null>(null)
  const showButton = useRef<HTMLButtonElement>(null)
  const signInLink = useRef<HTMLAnchorElement>(null)
  const evidenceHeading = useRef<HTMLHeadingElement>(null)
  const previousButton = useRef<HTMLButtonElement>(null)
  const nextButton = useRef<HTMLButtonElement>(null)
  const retryButton = useRef<HTMLButtonElement>(null)
  const moved = useRef<'previous' | 'next' | null>(null)
  const [evidenceOffset, setEvidenceOffset] = useState(0)
  const restoreFocus = useRef(false)
  const displayedMetric = result?.evidence.recompute.metric ?? metric
  const request = useRef<AbortController | null>(null)

  useLayoutEffect(() => {
    if (drawerResult || busy || !restoreFocus.current) return
    restoreFocus.current = false
    if (trigger.current?.isConnected) trigger.current.focus()
    else if (showButton.current) showButton.current.focus()
    else signInLink.current?.focus()
  }, [drawerResult, busy])

  useLayoutEffect(() => {
    if (busy || !drawerResult || !moved.current) return
    const preferred = error
      ? retryButton.current
      : moved.current === 'next'
        ? nextButton.current
        : previousButton.current
    const fallback =
      moved.current === 'next' ? previousButton.current : nextButton.current
    if (preferred && !preferred.disabled) preferred.focus()
    else if (fallback && !fallback.disabled) fallback.focus()
    else evidenceHeading.current?.focus()
    moved.current = null
  }, [busy, drawerResult, error, page])

  const paging =
    (page?.record_count ?? 0) > 50 ||
    evidenceOffset > 0 ||
    page?.next_offset != null
  const originalRows = dish
    ? drawerResult?.rows.filter((row) => row.key === dish)
    : drawerResult?.rows
  const figuresChanged =
    page &&
    drawerResult &&
    (drawerResult.evidence.recompute.metric !== 'sold_out_time' ||
      page.period_complete) &&
    JSON.stringify(page.rows) !== JSON.stringify(originalRows)

  const recordsChanged =
    page &&
    drawerResult &&
    !dish &&
    (page.record_count !== drawerResult.evidence.record_count ||
      (!drawerResult.evidence.ids_truncated &&
        page.offset === 0 &&
        page.next_offset === null &&
        JSON.stringify(page.records.map((record) => record.id)) !==
          JSON.stringify(drawerResult.evidence.record_ids)))

  useEffect(() => {
    const controller = new AbortController()
    let generation = 0
    async function checkAccess() {
      const current = ++generation
      const active = () => !controller.signal.aborted && current === generation
      setAllowed(false)
      setChecking(true)
      setResult(null)
      setPage(null)
      setDrawerResult(null)
      setBusy(false)
      request.current?.abort()
      try {
        await restoreSession()
        if (!active()) return
        const rights = await staffRequest<StaffAccess>(
          tenantPath + '/staff/access',
          'GET',
          undefined,
          controller.signal,
        )
        if (active()) {
          setAllowed(rights.permissions.includes('reports.read'))
          setError(
            rights.permissions.includes('reports.read')
              ? ''
              : 'evidence.permission',
          )
        }
      } catch {
        if (active()) setError('evidence.signinRequired')
      } finally {
        if (active()) setChecking(false)
      }
    }
    void checkAccess()
    window.addEventListener('staff-session-changed', checkAccess)
    return () => {
      controller.abort()
      request.current?.abort()
      window.removeEventListener('staff-session-changed', checkAccess)
    }
  }, [])

  async function load(offset?: number, selectedDish: string | null = dish) {
    const origin = drawerResult ?? result
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setBusy(true)
    setError('')
    if (offset !== undefined) setEvidenceOffset(offset)
    if (offset === undefined) {
      setDrawerResult(null)
      setPage(null)
      setResult(null)
      setDish(null)
    }
    try {
      if (offset === undefined) {
        const body = {
          metric,
          period: { start_date: date, end_date: date },
          ...(metric === 'sales_breakdown' ? { by: 'hour' } : {}),
        }
        const next = await staffRequest<Result>(
          tenantPath + '/insights/metrics/query',
          'POST',
          body,
          controller.signal,
        )
        if (!controller.signal.aborted) setResult(next)
      } else if (origin) {
        const next = await staffRequest<Page>(
          tenantPath +
            `/insights/evidence?offset=${offset}&limit=50${selectedDish ? `&menu_item_id=${encodeURIComponent(selectedDish)}` : ''}`,
          'POST',
          origin.evidence.recompute,
          controller.signal,
        )
        if (!controller.signal.aborted) setPage(next)
      }
    } catch (failure) {
      if (!controller.signal.aborted) {
        const refused =
          failure instanceof ApiFailure && [401, 403].includes(failure.status)
        setError(
          failure instanceof ApiFailure && failure.status === 401
            ? 'evidence.signinRequired'
            : refused
              ? 'evidence.permission'
              : 'evidence.failure',
        )
        if (offset === undefined || refused) setResult(null)
        if (refused) {
          setPage(null)
          setDrawerResult(null)
          setAllowed(false)
          restoreFocus.current = true
        }
      }
    } finally {
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  function openEvidence(
    button: HTMLButtonElement,
    selectedDish: string | null,
  ) {
    if (!result) return
    trigger.current = button
    setDrawerResult(result)
    setPage(null)
    setDish(selectedDish)
    void load(0, selectedDish)
  }

  function closeEvidence() {
    setError('')
    request.current?.abort()
    setBusy(false)
    restoreFocus.current = true
    setDrawerResult(null)
    setPage(null)
  }

  return (
    <section
      className="evidence-workspace"
      lang={i18n.language}
      dir={i18n.dir()}
    >
      {checking && <p role="status">{t('evidence.checking')}</p>}
      {error && !drawerResult && (
        <p role="alert">
          {t(error as 'evidence.failure')}{' '}
          <a ref={signInLink} href="#/staff">
            {t('evidence.signin')}
          </a>
        </p>
      )}
      {allowed && (
        <>
          <form
            onSubmit={(event) => {
              event.preventDefault()
              void load()
            }}
          >
            <label>
              {t('evidence.date')}
              <input
                type="date"
                required
                value={date}
                onChange={(event) => setDate(event.target.value)}
              />
            </label>
            <label>
              {t('evidence.figure')}
              <select
                value={metric}
                onChange={(event) => setMetric(event.target.value)}
              >
                <option value="sales_summary">
                  {t('evidence.metrics.sales_summary')}
                </option>
                <option value="sales_breakdown">
                  {t('evidence.metrics.sales_breakdown')}
                </option>
                <option value="top_dishes">
                  {t('evidence.metrics.top_dishes')}
                </option>
                <option value="sold_out_time">
                  {t('evidence.metrics.sold_out_time')}
                </option>
              </select>
            </label>
            <button ref={showButton} className="primary-button" disabled={busy}>
              {t('evidence.show')}
            </button>
          </form>
          <p className="evidence-other-reports">
            <a href="#/giveaways">{t('giveaways.open')}</a>
          </p>
          {busy && !drawerResult && <p role="status">{t('app.loading')}</p>}
          {!result && !busy && !error && (
            <div className="evidence-start">
              <h2>{t('evidence.startTitle')}</h2>
              <p>{t('evidence.startHint')}</p>
            </div>
          )}
          {result && (
            <section className="evidence-report">
              <header className="evidence-report-heading">
                <p>{result.interpretation.restaurant_name}</p>
                <h2>
                  {t(
                    `evidence.metrics.${displayedMetric}` as 'evidence.metrics.sales_summary',
                  )}
                </h2>
              </header>
              <p className="evidence-scope">
                {t('evidence.scope', {
                  start: result.interpretation.period.start_date,
                  end: result.interpretation.period.end_date,
                  timezone: result.interpretation.timezone,
                })}
              </p>
              {result.status === 'unavailable' ? (
                <p className="evidence-empty" role="status">
                  {metricText(result.unavailable?.message ?? '', t)}
                </p>
              ) : (
                <>
                  <div className="evidence-figures">
                    {result.rows.map((row, index) => (
                      <article key={index}>
                        <h3>{row.label}</h3>
                        <dl>
                          {row.measures.map((measure) => (
                            <div
                              key={measure.name}
                              data-primary={measure.name === 'net_sales'}
                            >
                              <dt>{label(measure.name)}</dt>
                              <dd>{money(measure.value, measure.unit)}</dd>
                            </div>
                          ))}
                        </dl>
                        {displayedMetric === 'top_dishes' && row.key && (
                          <button
                            disabled={busy}
                            aria-haspopup="dialog"
                            aria-expanded={!!drawerResult && dish === row.key}
                            aria-controls={
                              drawerResult && dish === row.key
                                ? 'report-source-records'
                                : undefined
                            }
                            onClick={(event) =>
                              openEvidence(event.currentTarget, row.key!)
                            }
                          >
                            {t('evidence.view')}
                          </button>
                        )}
                      </article>
                    ))}
                  </div>
                  {displayedMetric !== 'top_dishes' && (
                    <button
                      disabled={busy}
                      aria-haspopup="dialog"
                      aria-expanded={!!drawerResult}
                      aria-controls={
                        drawerResult ? 'report-source-records' : undefined
                      }
                      onClick={(event) =>
                        openEvidence(event.currentTarget, null)
                      }
                    >
                      {t('evidence.view')}
                    </button>
                  )}
                </>
              )}
              <details className="evidence-basis">
                <summary>{t('evidence.basis')}</summary>
                <ul>
                  {[
                    ...result.interpretation.defaults_applied,
                    ...result.interpretation.notes,
                    ...Object.entries(result.interpretation.filters).map(
                      ([key, value]) =>
                        `${label(key)}: ${t(`evidence.filters.${value}` as 'evidence.filters.all', { defaultValue: value })}`,
                    ),
                  ].map((note, index) => (
                    <li key={index}>{metricText(note, t)}</li>
                  ))}
                </ul>
              </details>
            </section>
          )}
          {drawerResult && (
            <EvidenceDrawer
              id="report-source-records"
              className="evidence-sources"
              title={t('evidence.records')}
              context={
                t(
                  `evidence.metrics.${drawerResult.evidence.recompute.metric}` as 'evidence.metrics.sales_summary',
                ) +
                (dish
                  ? ` · ${drawerResult.rows.find((row) => row.key === dish)?.label ?? ''}`
                  : '')
              }
              closeLabel={t('evidence.close')}
              onClose={closeEvidence}
              busy={busy}
              headingRef={evidenceHeading}
            >
              <p>
                {drawerResult.interpretation.restaurant_name} ·{' '}
                {t('evidence.scope', {
                  start: drawerResult.interpretation.period.start_date,
                  end: drawerResult.interpretation.period.end_date,
                  timezone: drawerResult.interpretation.timezone,
                })}
              </p>
              <p>{t('evidence.current')}</p>
              {busy && <p role="status">{t('app.loading')}</p>}
              {error && (
                <p role="alert">
                  {t(error as 'evidence.failure')}{' '}
                  <button
                    ref={retryButton}
                    onClick={() => {
                      moved.current = 'next'
                      void load(evidenceOffset)
                    }}
                  >
                    {t('evidence.retry')}
                  </button>
                </p>
              )}
              {page && !busy && !error && (
                <>
                  <p>{t('evidence.total', { count: page.record_count })}</p>
                  {(figuresChanged || recordsChanged) && (
                    <p role="alert">{t('evidence.changed')}</p>
                  )}
                  {page.unavailable_reason && (
                    <p role="status">
                      {metricText(page.unavailable_reason, t)}
                    </p>
                  )}
                  <ul className="evidence-record-list">
                    {page.records.map((record) => (
                      <li key={record.id}>
                        <strong>
                          {label(page.record_kind)} · {record.id}
                        </strong>
                        <dl>
                          {Object.entries(record.values).map(([key, value]) => (
                            <div key={key}>
                              <dt>{label(key)}</dt>
                              <dd>{valueText(key, value, record.values)}</dd>
                            </div>
                          ))}
                        </dl>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {paging && (
                <>
                  <button
                    ref={previousButton}
                    disabled={busy || evidenceOffset === 0}
                    onClick={() => {
                      moved.current = 'previous'
                      void load(Math.max(0, evidenceOffset - 50))
                    }}
                  >
                    {t('evidence.previous')}
                  </button>
                  <button
                    ref={nextButton}
                    disabled={busy || !!error || page?.next_offset == null}
                    onClick={() => {
                      if (page?.next_offset != null) {
                        moved.current = 'next'
                        void load(page.next_offset)
                      }
                    }}
                  >
                    {t('evidence.next')}
                  </button>
                </>
              )}
            </EvidenceDrawer>
          )}
        </>
      )}
    </section>
  )
}
