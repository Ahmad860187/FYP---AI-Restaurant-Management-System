import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'
import { staffRequest, tenantPath } from '../api/staff'
import { metricText } from '../domain/metricText'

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
  const heading = useRef<HTMLHeadingElement>(null)
  const original = source === 'prices' ? null : brief[source]
  useEffect(() => {
    heading.current?.focus()
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      await Promise.resolve()
      if (controller.signal.aborted) return
      setBusy(true)
      setError('')
      setPage(null)
      setPrices(null)
      try {
        if (source === 'prices') {
          const next = await staffRequest<S['BriefPriceEvidence']>(
            tenantPath +
              `/insights/brief/price-evidence?business_date=${encodeURIComponent(brief.business_date)}&offset=${offset}&limit=50`,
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
        if (!controller.signal.aborted)
          setError(
            failure instanceof Error ? failure.message : 'evidence.failure',
          )
      } finally {
        if (!controller.signal.aborted) setBusy(false)
      }
    }
    void load()
    return () => controller.abort()
  }, [brief, source, original, offset])
  const count = page?.record_count ?? prices?.record_count
  const next = page?.next_offset ?? prices?.next_offset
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
  const valueText = (key: string, value: unknown) => {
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
    return String(value)
  }
  return (
    <section
      className="brief-evidence"
      aria-label={t('evidence.records')}
      aria-busy={busy}
    >
      <h2 ref={heading} tabIndex={-1}>
        {t('evidence.records')}
      </h2>
      <p>
        {brief.restaurant_name} · {brief.business_date} · {brief.timezone}
      </p>
      <p>{t('evidence.current')}</p>
      {changed && <p role="alert">{t('evidence.changed')}</p>}
      {busy && <p role="status">{t('app.loading')}</p>}
      {error && (
        <p role="alert">{error === 'evidence.failure' ? t(error) : error}</p>
      )}
      {count !== undefined && <p>{t('evidence.total', { count })}</p>}
      {page?.unavailable_reason && (
        <p role="status">{metricText(page.unavailable_reason, t)}</p>
      )}
      {page && (
        <dl>
          {page.rows.flatMap((row, index) =>
            row.measures.map((measure) => (
              <div key={`${index}:${measure.name}`}>
                <dt>
                  {row.label} · {label(measure.name)}
                </dt>
                <dd>
                  <bdi>
                    {measure.value} {measure.unit}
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
        </ul>
      )}
      {source === 'prices' && (
        <ul>
          {brief.notes.map((note, i) => (
            <li key={i}>{metricText(note, t)}</li>
          ))}
        </ul>
      )}
      {page && (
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
                    <dd>
                      <bdi>{valueText(key, value)}</bdi>
                    </dd>
                  </div>
                ))}
              </dl>
            </li>
          ))}
        </ul>
      )}
      {prices && (
        <ul>
          {prices.records.map((rise) => (
            <li key={rise.source_id}>
              <strong>{rise.name}</strong> ·{' '}
              <bdi dir="ltr">
                {rise.old_unit_cost} → {rise.new_unit_cost} {rise.currency}/
                {rise.base_unit}
              </bdi>
              <p>
                {t('brief.history', { id: rise.source_id })} ·{' '}
                <bdi>{valueText('changed_at', rise.changed_at)}</bdi>
              </p>
            </li>
          ))}
        </ul>
      )}
      {offset > 0 && (
        <button
          disabled={busy}
          onClick={() => setOffset(Math.max(0, offset - 50))}
        >
          {t('evidence.previous')}
        </button>
      )}
      {next != null && (
        <button disabled={busy} onClick={() => setOffset(next)}>
          {t('evidence.next')}
        </button>
      )}
      <button onClick={close}>{t('brief.closeEvidence')}</button>
    </section>
  )
}
