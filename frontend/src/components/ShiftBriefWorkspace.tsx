import { useEffect, useRef, useState } from 'react'
import type { components } from '../api/schema'
import { restoreSession, staffRequest, tenantPath } from '../api/staff'
import './ShiftBriefWorkspace.css'

type Brief = components['schemas']['ShiftBrief']

// Translation is deferred. Figures stay as the server's exact strings.
export function ShiftBriefWorkspace() {
  const [brief, setBrief] = useState<Brief | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [reload, setReload] = useState(0)
  const request = useRef<AbortController | null>(null)
  useEffect(() => {
    const changed = () => {
      // Invalidate immediately, before React batches the session-change render.
      request.current?.abort()
      setBrief(null)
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
    async function load() {
      try {
        await restoreSession()
        if (controller.signal.aborted) return
        const result = await staffRequest<Brief>(
          tenantPath + '/insights/brief',
          'GET',
          undefined,
          controller.signal,
        )
        if (!controller.signal.aborted) setBrief(result)
      } catch (failure) {
        if (!controller.signal.aborted) {
          setBrief(null)
          setError(
            failure instanceof Error
              ? failure.message
              : 'The brief could not be loaded.',
          )
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false)
      }
    }
    void load()
    return () => controller.abort()
  }, [reload])
  const rises = brief?.price_rises ?? []
  const sold = brief?.sold_out.rows ?? []
  return (
    <section
      className="shift-brief"
      lang="en"
      dir="ltr"
      aria-label="Shift brief"
    >
      {loading && <p role="status">Preparing your brief…</p>}
      {error && (
        <p role="alert">
          {error} <a href="#/staff">Staff sign-in</a>
        </p>
      )}
      {brief && (
        <>
          <p className="brief-context">
            {brief.restaurant_name} · {brief.business_date} · {brief.timezone}
          </p>
          <section aria-label="Yesterday's figures">
            <h2>Yesterday</h2>
            {brief.sales.status === 'unavailable' ? (
              <p>No matching sales records.</p>
            ) : (
              brief.sales.rows.map((row, index) => {
                const get = (name: string) =>
                  row.measures.find((value) => value.name === name)?.value
                return (
                  <p key={index}>
                    <strong>
                      {get('net_sales')} {row.label}
                    </strong>{' '}
                    net · {get('orders')} orders · {get('discounts')} discounts
                  </p>
                )
              })
            )}
          </section>
          {rises.length > 0 && (
            <section aria-label="Ingredient price rises">
              <h2>Price rises · {brief.price_rise_count}</h2>
              <p className="brief-highlight">
                {rises[0].name}: {rises[0].old_unit_cost} →{' '}
                {rises[0].new_unit_cost} {rises[0].currency}/
                {rises[0].base_unit}
              </p>
            </section>
          )}
          {sold.length > 0 && (
            <section aria-label="Sold out yesterday">
              <h2>
                Sold out · {sold.length} {sold.length === 1 ? 'dish' : 'dishes'}
              </h2>
              <p className="brief-highlight">
                {sold[0].label} ·{' '}
                {
                  sold[0].measures.find(
                    (value) => value.name === 'hours_sold_out',
                  )?.value
                }{' '}
                hours
                {sold.length > 1 ? `; ${sold.length - 1} more in details` : ''}
              </p>
            </section>
          )}
          <p className="brief-missing">
            Unavailable: {brief.missing_inputs.join('; ')}.
          </p>
          <details>
            <summary>Basis &amp; details</summary>
            <p>
              Generated on demand at {brief.generated_at}. Covers{' '}
              {brief.sales.interpretation.period.description}.
            </p>
            <ul>
              {[
                ...brief.notes,
                ...brief.sales.interpretation.notes,
                ...brief.sold_out.interpretation.notes,
              ].map((note, index) => (
                <li key={index}>{note}</li>
              ))}
            </ul>
            {rises.map((rise) => (
              <p key={rise.source_id}>
                {rise.name}: {rise.old_unit_cost} → {rise.new_unit_cost}{' '}
                {rise.currency}/{rise.base_unit} · Cost history #
                {rise.source_id}
              </p>
            ))}
            {sold.map((row, index) => (
              <p key={index}>
                {row.label}:{' '}
                {
                  row.measures.find((value) => value.name === 'hours_sold_out')
                    ?.value
                }{' '}
                hours
              </p>
            ))}
            <p>
              Only the latest three price-rise events are listed. Empty
              recorded-event sections are omitted.
            </p>
          </details>
        </>
      )}
      <button
        disabled={loading}
        onClick={() => {
          request.current?.abort()
          setBrief(null)
          setError('')
          setLoading(true)
          setReload((value) => value + 1)
        }}
      >
        Refresh brief
      </button>
    </section>
  )
}
