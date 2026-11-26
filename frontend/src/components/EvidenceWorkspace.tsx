import { metricText } from '../domain/metricText'
import { useTranslation } from 'react-i18next'
import { cents, formatCents } from '../domain/menu'
import { useEffect, useRef, useState } from 'react'
import type { components } from '../api/schema'
import { restoreSession, staffRequest, tenantPath } from '../api/staff'
import type { StaffAccess } from '../api/staff'
import './EvidenceWorkspace.css'

type S = components['schemas']
type Result = S['MetricResult']
type Page = S['EvidencePage']

export function EvidenceWorkspace() {
  const { t, i18n } = useTranslation()
  const label = (key: string) =>
    t(`evidence.fields.${key}` as 'evidence.fields.net_sales', {
      defaultValue: key,
    })
  const [dish, setDish] = useState<string | null>(null)
  const money = (value: string, unit: string) =>
    /^(USD|LBP)$/.test(unit)
      ? formatCents(cents(value), unit, i18n.language)
      : `${value} ${unit}`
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
          page?.timezone || result?.interpretation.timezone || 'Asia/Beirut',
      })
    if (
      ['net_sales', 'gross_sales', 'discounts', 'unit_price'].includes(key) &&
      typeof value === 'string' &&
      typeof values.currency === 'string'
    )
      return money(value, values.currency)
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
  const request = useRef<AbortController | null>(null)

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
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setBusy(true)
    setError('')
    if (offset === undefined) {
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
      } else if (result) {
        const next = await staffRequest<Page>(
          tenantPath +
            `/insights/evidence?offset=${offset}&limit=50${selectedDish ? `&menu_item_id=${encodeURIComponent(selectedDish)}` : ''}`,
          'POST',
          result.evidence.recompute,
          controller.signal,
        )
        if (!controller.signal.aborted) setPage(next)
      }
    } catch (failure) {
      if (!controller.signal.aborted) {
        setResult(null)
        setError(
          failure instanceof Error ? failure.message : t('evidence.failure'),
        )
      }
    } finally {
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  return (
    <section
      className="evidence-workspace"
      lang={i18n.language}
      dir={i18n.dir()}
    >
      {checking && <p role="status">{t('evidence.checking')}</p>}
      {error && (
        <p role="alert">
          {error === 'evidence.permission' ||
          error === 'evidence.signinRequired'
            ? t(error)
            : error}{' '}
          <a href="#/staff">{t('evidence.signin')}</a>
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
            <button disabled={busy}>{t('evidence.show')}</button>
          </form>
          {busy && <p role="status">{t('app.loading')}</p>}
          {result && (
            <>
              <h2>{result.interpretation.restaurant_name}</h2>
              <p>
                {t('evidence.scope', {
                  start: result.interpretation.period.start_date,
                  end: result.interpretation.period.end_date,
                  timezone: result.interpretation.timezone,
                })}
              </p>
              {result.status === 'unavailable' ? (
                <p role="status">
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
                            <div key={measure.name}>
                              <dt>{label(measure.name)}</dt>
                              <dd>{money(measure.value, measure.unit)}</dd>
                            </div>
                          ))}
                        </dl>
                        {metric === 'top_dishes' && row.key && (
                          <button
                            disabled={busy}
                            onClick={() => {
                              setDish(row.key!)
                              void load(0, row.key!)
                            }}
                          >
                            {t('evidence.view')}
                          </button>
                        )}
                      </article>
                    ))}
                  </div>
                  {metric !== 'top_dishes' && (
                    <button
                      disabled={busy}
                      onClick={() => {
                        setDish(null)
                        void load(0, null)
                      }}
                    >
                      {t('evidence.view')}
                    </button>
                  )}
                </>
              )}
              <h3>{t('evidence.basis')}</h3>
              <ul>
                {[
                  ...result.interpretation.defaults_applied,
                  ...result.interpretation.notes,
                  ...Object.entries(result.interpretation.filters).map(
                    ([key, value]) =>
                      `${t(`evidence.filters.${key}` as 'evidence.filters.channel', { defaultValue: key })}: ${t(`evidence.filters.${value}` as 'evidence.filters.all', { defaultValue: value })}`,
                  ),
                ].map((note, index) => (
                  <li key={index}>{metricText(note, t)}</li>
                ))}
              </ul>
            </>
          )}
          {page && (
            <section aria-label={t('evidence.records')} aria-busy={busy}>
              <h3>
                {t('evidence.records')} ·{' '}
                {t('evidence.total', { count: page.record_count })}
              </h3>
              <p>{t('evidence.current')}</p>
              {!dish &&
                result &&
                (page.record_count !== result?.evidence.record_count ||
                  (!result.evidence.ids_truncated &&
                    page.offset === 0 &&
                    page.next_offset === null &&
                    JSON.stringify(page.records.map((r) => r.id)) !==
                      JSON.stringify(result.evidence.record_ids))) && (
                  <p role="alert">{t('evidence.changed')}</p>
                )}
              {page.unavailable_reason && (
                <p role="status">{metricText(page.unavailable_reason, t)}</p>
              )}
              <ul>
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
              {page.offset > 0 && (
                <button
                  disabled={busy}
                  onClick={() => void load(Math.max(0, page.offset - 50))}
                >
                  {t('evidence.previous')}
                </button>
              )}
              {page.next_offset !== null && (
                <button
                  disabled={busy}
                  onClick={() => void load(page.next_offset!)}
                >
                  {t('evidence.next')}
                </button>
              )}
            </section>
          )}
        </>
      )}
    </section>
  )
}
