import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'
import { staffRequest, tenantPath } from '../api/staff'
import { metricText } from '../domain/metricText'
import { cents, formatCents } from '../domain/menu'
import { ApiFailure } from '../api/restaurant'
import { EvidenceDrawer } from './EvidenceDrawer'
import { PriceImpact } from './PriceImpact'

type S = components['schemas']
export type BriefSource = 'sales' | 'sold_out' | 'prices'

export function BriefEvidence({
  brief,
  source,
  close,
}: {
  brief: S['ShiftBrief']
  source: BriefSource
  close: () => void
}) {
  const { t, i18n } = useTranslation()
  const [offset, setOffset] = useState(0)
  const [page, setPage] = useState<S['EvidencePage'] | null>(null)
  const [prices, setPrices] = useState<S['BriefPriceEvidence'] | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(true)
  const [retry, setRetry] = useState(0)
  const heading = useRef<HTMLHeadingElement>(null)
  const previousButton = useRef<HTMLButtonElement>(null)
  const nextButton = useRef<HTMLButtonElement>(null)
  const retryButton = useRef<HTMLButtonElement>(null)
  const moved = useRef<'previous' | 'next' | null>(null)
  const original = source === 'prices' ? null : brief[source]
  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      await Promise.resolve()
      if (controller.signal.aborted) return
      setBusy(true)
      setError('')
      try {
        if (source === 'prices') {
          const next = await staffRequest<S['BriefPriceEvidence']>(
            tenantPath +
              `/insights/brief/price-evidence?business_date=${encodeURIComponent(brief.business_date)}&offset=${offset}&limit=50` +
              (brief.price_rises_until
                ? `&since=${encodeURIComponent(brief.price_rises_since)}&until=${encodeURIComponent(brief.price_rises_until)}`
                : '') +
              (brief.price_evidence_brief_id
                ? `&brief_id=${encodeURIComponent(brief.price_evidence_brief_id)}`
                : ''),
            'GET',
            undefined,
            controller.signal,
          )
          if (!controller.signal.aborted) setPrices(next)
        } else if (original) {
          const next = await staffRequest<S['EvidencePage']>(
            tenantPath + `/insights/evidence?offset=${offset}&limit=50`,
            'POST',
            original.evidence.recompute,
            controller.signal,
          )
          if (!controller.signal.aborted) setPage(next)
        }
      } catch (failure) {
        if (!controller.signal.aborted) {
          setError(
            failure instanceof ApiFailure && failure.status === 401
              ? 'evidence.signinRequired'
              : failure instanceof ApiFailure && failure.status === 403
                ? 'evidence.permission'
                : 'evidence.failure',
          )
        }
      } finally {
        if (!controller.signal.aborted) setBusy(false)
      }
    }
    void load()
    return () => controller.abort()
  }, [brief, source, original, offset, retry])
  useLayoutEffect(() => {
    if (busy || !moved.current) return
    const preferred = error
      ? retryButton.current
      : moved.current === 'next'
        ? nextButton.current
        : previousButton.current
    const fallback =
      moved.current === 'next' ? previousButton.current : nextButton.current
    if (preferred && !preferred.disabled) preferred.focus()
    else if (fallback && !fallback.disabled) fallback.focus()
    else heading.current?.focus()
    moved.current = null
  }, [busy, page, prices, error])
  const count = page?.record_count ?? prices?.record_count
  const next = page?.next_offset ?? prices?.next_offset
  const paged = (count ?? 0) > 50 || offset > 0 || next != null
  const changed =
    page && original
      ? JSON.stringify(page.rows) !== JSON.stringify(original.rows) ||
        page.record_count !== original.evidence.record_count
      : prices &&
        (prices.record_count !== brief.price_rise_count ||
          (offset === 0 &&
            JSON.stringify(prices.records.slice(0, 3)) !==
              JSON.stringify(brief.price_rises)))
  const label = (key: string) =>
    t(`evidence.fields.${key}` as 'evidence.fields.net_sales', {
      defaultValue: key,
    })
  const money = (value: string, currency: string) =>
    formatCents(cents(value), currency, i18n.language)
  const unit = (value: string) =>
    t(`evidence.units.${value}` as 'evidence.units.hours', {
      defaultValue: value,
    })
  // Instants shown in the restaurant's own timezone, like the records below.
  const localTime = (value: string) =>
    new Date(value).toLocaleString(i18n.language, { timeZone: brief.timezone })
  const valueText = (
    key: string,
    value: unknown,
    values: Record<string, unknown> = {},
  ) => {
    if (value === null) return t('evidence.open')
    if (
      typeof value === 'string' &&
      [
        'created_at',
        'started_at',
        'ended_at',
        'counted_from',
        'counted_until',
        'changed_at',
      ].includes(key)
    ) {
      return new Date(value).toLocaleString(i18n.language, {
        timeZone: brief.timezone,
      })
    }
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
  return (
    <EvidenceDrawer
      id="brief-source-records"
      className="brief-evidence"
      title={t('evidence.records')}
      context={t(
        source === 'sales'
          ? 'brief.yesterdayLabel'
          : source === 'prices'
            ? 'brief.priceLabel'
            : 'brief.soldLabel',
      )}
      closeLabel={t('brief.closeEvidence')}
      onClose={close}
      busy={busy}
      headingRef={heading}
    >
      <p>
        {brief.restaurant_name} ·{' '}
        {source === 'prices' &&
        brief.price_rises_since &&
        brief.price_rises_until
          ? t('brief.priceCovers', {
              start: localTime(brief.price_rises_since),
              end: localTime(brief.price_rises_until),
              timezone: brief.timezone,
            })
          : t('brief.covers', {
              date: brief.business_date,
              timezone: brief.timezone,
            })}
      </p>
      <p>{t('evidence.current')}</p>
      {!busy && !error && changed && (
        <p role="alert">{t('brief.evidenceChanged')}</p>
      )}
      {busy && <p role="status">{t('app.loading')}</p>}
      {error && (
        <p role="alert">
          {t(error as 'evidence.failure')}{' '}
          <button
            ref={retryButton}
            onClick={() => {
              moved.current = 'next'
              setBusy(true)
              setRetry((value) => value + 1)
            }}
          >
            {t('evidence.retry')}
          </button>
        </p>
      )}
      {count !== undefined && !busy && !error && (
        <p>{t('evidence.total', { count })}</p>
      )}
      {count === 0 && !busy && !error && (
        <p role="status">{t('evidence.empty')}</p>
      )}
      {page?.unavailable_reason && !busy && !error && (
        <p role="status">{metricText(page.unavailable_reason, t)}</p>
      )}
      {page && !busy && !error && (
        <dl>
          {page.rows.flatMap((row, index) =>
            row.measures.map((measure) => (
              <div key={`${index}:${measure.name}`}>
                <dt>
                  {row.label} · {label(measure.name)}
                </dt>
                <dd>
                  <bdi>
                    {/^(USD|LBP)$/.test(measure.unit)
                      ? money(measure.value, measure.unit)
                      : `${measure.value} ${unit(measure.unit ?? '')}`}
                  </bdi>
                </dd>
              </div>
            )),
          )}
        </dl>
      )}
      {original && (
        <ul>
          {original.interpretation.notes.map((note, i) => (
            <li key={i}>{metricText(note, t)}</li>
          ))}
          {Object.entries(original.interpretation.filters ?? {}).map(
            ([key, value]) => (
              <li key={key}>
                {label(key)}:{' '}
                {t(`evidence.filters.${value}` as 'evidence.filters.all', {
                  defaultValue: value,
                })}
              </li>
            ),
          )}
        </ul>
      )}
      {source === 'prices' && <p>{t('brief.priceEvidenceBasis')}</p>}
      {page && !busy && !error && (
        <ul className="brief-evidence-records">
          {page.records.map((record) => (
            <li key={record.id}>
              <strong>
                {label(page.record_kind)} · {record.id}
              </strong>
              <dl>
                {Object.entries(record.values).map(([key, value]) => (
                  <div key={key}>
                    <dt>{label(key)}</dt>
                    <dd>
                      <bdi>{valueText(key, value, record.values)}</bdi>
                    </dd>
                  </div>
                ))}
              </dl>
            </li>
          ))}
        </ul>
      )}
      {prices && !busy && !error && (
        <ul className="brief-evidence-records">
          {prices.records.map((rise) => (
            <li key={rise.source_id}>
              <strong>{rise.name}</strong> ·{' '}
              <bdi dir="ltr">
                {rise.old_unit_cost} → {rise.new_unit_cost} {rise.currency}/
                {unit(rise.base_unit)}
              </bdi>
              <PriceImpact rise={rise} />
              <p>
                {t('brief.history', { id: rise.source_id })} ·{' '}
                <bdi>{valueText('changed_at', rise.changed_at)}</bdi>
              </p>
              {rise.invoice ? (
                <p>
                  {t('invoice.source')}{' '}
                  <bdi>
                    {[
                      rise.invoice.supplier,
                      rise.invoice.supplier_reference,
                      rise.invoice.invoice_date,
                    ]
                      .filter(Boolean)
                      .join(' · ')}{' '}
                    · {rise.invoice.quantity} {unit(rise.invoice.unit)} ·{' '}
                    {rise.invoice.unit_cost} {rise.invoice.currency}/
                    {unit(rise.invoice.unit)}
                  </bdi>
                  <br />
                  {t('invoice.lineId', { id: rise.invoice.line_id })}
                  {rise.invoice.unit !== rise.invoice.base_unit && (
                    <>
                      <br />
                      {t('invoice.exactBaseRate', {
                        amount: rise.invoice.exact_base_unit_cost,
                        currency: rise.invoice.currency,
                        unit: unit(rise.invoice.base_unit),
                      })}
                      <br />
                      {t('invoice.converted')}
                    </>
                  )}
                </p>
              ) : (
                <p>{t('invoice.noSource')}</p>
              )}
            </li>
          ))}
        </ul>
      )}
      {paged && (
        <>
          <button
            ref={previousButton}
            disabled={busy || offset === 0}
            onClick={() => {
              moved.current = 'previous'
              setBusy(true)
              setOffset(Math.max(0, offset - 50))
            }}
          >
            {t('evidence.previous')}
          </button>
          <button
            ref={nextButton}
            disabled={busy || next == null || !!error}
            onClick={() => {
              if (next != null) {
                moved.current = 'next'
                setBusy(true)
                setOffset(next)
              }
            }}
          >
            {t('evidence.next')}
          </button>
        </>
      )}
    </EvidenceDrawer>
  )
}
