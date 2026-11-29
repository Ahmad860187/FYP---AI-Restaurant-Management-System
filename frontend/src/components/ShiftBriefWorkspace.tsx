import { metricText } from '../domain/metricText'
import { useTranslation } from 'react-i18next'
import { cents, formatCents } from '../domain/menu'
import { useEffect, useRef, useState } from 'react'
import type { components } from '../api/schema'
import { restoreSession, staffRequest, tenantPath } from '../api/staff'
import './ShiftBriefWorkspace.css'
import { BriefEvidence } from './BriefEvidence'
import { PriceImpact } from './PriceImpact'
import { BriefShiftSections } from './BriefShiftSections'
import type { BriefSource } from './BriefEvidence'
import { ApiFailure } from '../api/restaurant'
import { DailySalesFindings } from './DailySalesFindings'

type Brief = components['schemas']['ShiftBrief']

export function ShiftBriefWorkspace({ shiftId }: { shiftId?: string }) {
  const { t, i18n } = useTranslation()
  const [brief, setBrief] = useState<Brief | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [reload, setReload] = useState(0)
  const [source, setSource] = useState<BriefSource | null>(null)
  const trigger = useRef<HTMLButtonElement | null>(null)
  const summary = useRef<HTMLElement>(null)
  const positioned = useRef(false)
  const evidenceButton = (value: BriefSource) => (
    <button
      className="brief-evidence-link"
      aria-haspopup="dialog"
      aria-expanded={source === value}
      aria-controls={source === value ? 'brief-source-records' : undefined}
      onClick={(event) => {
        trigger.current = event.currentTarget
        setSource(value)
      }}
    >
      {t('evidence.view')}
    </button>
  )
  const request = useRef<AbortController | null>(null)
  useEffect(() => {
    const changed = () => {
      // Invalidate immediately, before React batches the session-change render.
      request.current?.abort()
      setBrief(null)
      setSource(null)
      setError('')
      setLoading(true)
      setReload((value) => value + 1)
    }
    window.addEventListener('staff-session-changed', changed)
    return () => window.removeEventListener('staff-session-changed', changed)
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    request.current = controller
    const path = tenantPath + '/insights/brief'
    const query =
      shiftId === undefined ? '' : `?shift_id=${encodeURIComponent(shiftId)}`
    async function load() {
      try {
        await restoreSession()
        if (controller.signal.aborted) return
        const result = await staffRequest<Brief>(
          path + query,
          'GET',
          undefined,
          controller.signal,
        )
        if (!controller.signal.aborted) setBrief(result)
      } catch (failure) {
        if (!controller.signal.aborted) {
          setBrief(null)
          if (
            shiftId !== undefined &&
            failure instanceof ApiFailure &&
            failure.status === 404 &&
            failure.code === 'shift_not_found'
          ) {
            setError('brief.shiftUnavailable')
            return
          }
          setError(
            failure instanceof ApiFailure && failure.status === 401
              ? 'evidence.signinRequired'
              : failure instanceof ApiFailure && failure.status === 403
                ? 'evidence.permission'
                : 'brief.failure',
          )
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false)
      }
    }
    void load()
    return () => controller.abort()
  }, [reload, shiftId])
  useEffect(() => {
    if (
      brief &&
      !positioned.current &&
      window.matchMedia?.('(max-width: 600px)').matches
    ) {
      positioned.current = true
      summary.current?.scrollIntoView?.({ block: 'start' })
    }
  }, [brief])
  const rises = brief?.price_rises ?? []
  const hours = (row: Brief['sold_out']['rows'][number]) =>
    Number(row.measures.find((m) => m.name === 'hours_sold_out')?.value ?? 0)
  const sold = [...(brief?.sold_out.rows ?? [])].sort(
    (a, b) => hours(b) - hours(a),
  )
  const missing: Record<string, string> = {
    'Demand forecast': t('brief.forecast'),
    'Preparation quantities': t('brief.prep'),
    'Previous shift problems and actions': t('brief.problems'),
    'Scheduled delivery before shift start': t('brief.delivery'),
  }
  const price = (rise: Brief['price_rises'][number]) => (
    <bdi dir="ltr">
      {rise.old_unit_cost} → {rise.new_unit_cost} {rise.currency}/
      {t(`evidence.units.${rise.base_unit}` as 'evidence.units.g', {
        defaultValue: rise.base_unit,
      })}
    </bdi>
  )
  const refreshButton = (
    <button
      disabled={loading}
      onClick={() => {
        request.current?.abort()
        setBrief(null)
        setSource(null)
        setError('')
        setLoading(true)
        setReload((v) => v + 1)
      }}
    >
      {t('brief.refresh')}
    </button>
  )
  const unavailableShift = error === 'brief.shiftUnavailable'
  return (
    <section
      ref={summary}
      className="shift-brief"
      lang={i18n.language}
      dir={i18n.dir()}
      aria-label={t('brief.title')}
    >
      {loading && <p role="status">{t('brief.loading')}</p>}
      {error && (
        <p role="alert">
          {t(error as 'brief.failure', { defaultValue: error })}{' '}
          {unavailableShift ? (
            <a href="#/brief">{t('brief.openCurrent')}</a>
          ) : (
            <a href="#/staff">{t('staff.nav')}</a>
          )}
        </p>
      )}
      {brief && (
        <>
          <p className="brief-context">
            {brief.restaurant_name} · {brief.business_date} · {brief.timezone}
          </p>
          {brief.next_shift && (
            <p className="brief-next-shift">
              {t(
                Date.parse(brief.next_shift.starts_at) <=
                  Date.parse(brief.generated_at)
                  ? 'brief.currentShift'
                  : 'brief.nextShift',
                {
                  time: new Date(brief.next_shift.starts_at).toLocaleString(
                    i18n.language,
                    {
                      dateStyle: 'medium',
                      timeStyle: 'short',
                      timeZone: brief.timezone,
                    },
                  ),
                },
              )}
            </p>
          )}
          {brief.sales.status === 'ok' && (
            <section aria-label={t('brief.yesterdayLabel')}>
              <h2>
                {t('brief.yesterday')}
                {brief.can_open_sales_records !== false &&
                  evidenceButton('sales')}
              </h2>
              {brief.sales.rows.map((row, index) => {
                const get = (name: string) =>
                  row.measures.find((m) => m.name === name)?.value ?? '0.00'
                return (
                  <p key={index}>
                    <strong>
                      {formatCents(
                        cents(get('net_sales')),
                        row.label,
                        i18n.language,
                      )}
                    </strong>{' '}
                    {t('brief.net')} ·{' '}
                    {t('brief.orders', { count: Number(get('orders')) })} ·{' '}
                    {formatCents(
                      cents(get('discounts')),
                      row.label,
                      i18n.language,
                    )}{' '}
                    {t('brief.discounts')}
                  </p>
                )
              })}
            </section>
          )}
          {rises.length > 0 && (
            <section aria-label={t('brief.priceLabel')}>
              <h2>
                {t('brief.price', { count: brief.price_rise_count })}
                {evidenceButton('prices')}
              </h2>
              <p className="brief-highlight">
                {rises[0].name}: {price(rises[0])}
                <PriceImpact rise={rises[0]} compact />
              </p>
            </section>
          )}
          {sold.length > 0 && (
            <section aria-label={t('brief.soldLabel')}>
              <h2>
                {t('brief.sold', { count: sold.length })}
                {brief.can_open_sales_records !== false &&
                  evidenceButton('sold_out')}
              </h2>
              <p className="brief-highlight">
                {sold[0].label} · {t('brief.hours', { count: hours(sold[0]) })}
                {sold.length > 1
                  ? `; ${t('brief.more', { count: sold.length - 1 })}`
                  : ''}
              </p>
              {brief.still_sold_out?.length > 0 && (
                <p>
                  {t('brief.still')}: {brief.still_sold_out.join(', ')}
                </p>
              )}
            </section>
          )}
          <BriefShiftSections brief={brief} />
          {source && (
            <BriefEvidence
              key={source}
              brief={brief}
              source={source}
              close={() => {
                setSource(null)
                trigger.current?.focus()
              }}
            />
          )}
          {brief.daily_findings?.status === 'unusual' && (
            <DailySalesFindings
              daily={brief.daily_findings}
              canOpenRecords={brief.can_open_sales_records !== false}
            />
          )}
          {brief.missing_inputs.length > 0 && (
            <p className="brief-missing">
              {t('brief.missing')}:{' '}
              {brief.missing_inputs
                .map((input) => missing[input] ?? input)
                .join('; ')}
              .
            </p>
          )}
          <div className="brief-footer">
            <details>
              <summary>{t('brief.basis')}</summary>
              {brief.daily_findings &&
                brief.daily_findings.status !== 'unusual' && (
                  <DailySalesFindings
                    daily={brief.daily_findings}
                    canOpenRecords={brief.can_open_sales_records !== false}
                  />
                )}
              <p>
                {t('brief.generated', {
                  time: new Date(brief.generated_at).toLocaleString(
                    i18n.language,
                    { timeZone: brief.timezone },
                  ),
                })}
                .{' '}
                {t('brief.covers', {
                  date: brief.business_date,
                  timezone: brief.timezone,
                })}
                .
              </p>
              {brief.sales.status === 'unavailable' && (
                <p>{t('brief.noSales')}</p>
              )}
              <ul>
                {[
                  ...brief.notes,
                  ...brief.sales.interpretation.notes,
                  ...brief.sold_out.interpretation.notes,
                ].map((note, index) => (
                  <li key={index}>{metricText(note, t)}</li>
                ))}
              </ul>
              {rises.map((rise) => (
                <p key={rise.source_id}>
                  {rise.name}: {price(rise)}
                  <PriceImpact rise={rise} /> ·{' '}
                  {t('brief.history', { id: rise.source_id })}
                </p>
              ))}
              {sold.map((row, index) => (
                <p key={index}>
                  {row.label}: {t('brief.hours', { count: hours(row) })}
                </p>
              ))}
              <p>{t('brief.latest')}</p>
            </details>
            {refreshButton}
          </div>
        </>
      )}
      {!brief && !unavailableShift && refreshButton}
    </section>
  )
}
