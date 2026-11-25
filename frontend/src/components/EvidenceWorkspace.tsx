import { useEffect, useRef, useState } from 'react'
import type { components } from '../api/schema'
import { restoreSession, staffRequest, tenantPath } from '../api/staff'
import type { StaffAccess } from '../api/staff'
import './EvidenceWorkspace.css'

type S = components['schemas']
type Result = S['MetricResult']
type Page = S['EvidencePage']

// English first; translation remains deferred at the user's request.
export function EvidenceWorkspace() {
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
              : 'Report access is required.',
          )
        }
      } catch {
        if (active())
          setError('Sign in with report access to inspect evidence.')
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

  async function load(offset?: number) {
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setBusy(true)
    setError('')
    setPage(null)
    if (offset === undefined) setResult(null)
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
          tenantPath + `/insights/evidence?offset=${offset}&limit=50`,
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
          failure instanceof Error
            ? failure.message
            : 'Evidence could not be loaded. Try again.',
        )
      }
    } finally {
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  return (
    <section className="evidence-workspace" lang="en" dir="ltr">
      {checking && <p role="status">Checking report access…</p>}
      {error && (
        <p role="alert">
          {error} <a href="#/staff">Staff sign-in</a>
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
              Business date
              <input
                type="date"
                required
                value={date}
                onChange={(event) => setDate(event.target.value)}
              />
            </label>
            <label>
              Figure
              <select
                value={metric}
                onChange={(event) => setMetric(event.target.value)}
              >
                <option value="sales_summary">Sales summary</option>
                <option value="sales_breakdown">Sales by hour</option>
                <option value="top_dishes">Top dishes</option>
                <option value="sold_out_time">Sold-out time</option>
              </select>
            </label>
            <button disabled={busy}>Show figures</button>
          </form>
          {busy && <p role="status">Loading…</p>}
          {result && (
            <>
              <h2>{result.interpretation.restaurant_name}</h2>
              <p>{result.interpretation.period.description}</p>
              {result.status === 'unavailable' ? (
                <p role="status">{result.unavailable?.message}</p>
              ) : (
                <>
                  <div className="evidence-figures">
                    {result.rows.map((row, index) => (
                      <article key={index}>
                        <h3>{row.label}</h3>
                        <dl>
                          {row.measures.map((measure) => (
                            <div key={measure.name}>
                              <dt>{measure.name.replaceAll('_', ' ')}</dt>
                              <dd>
                                {measure.value} {measure.unit}
                              </dd>
                            </div>
                          ))}
                        </dl>
                      </article>
                    ))}
                  </div>
                  <button disabled={busy} onClick={() => void load(0)}>
                    View evidence
                  </button>
                </>
              )}
              <h3>Basis and assumptions</h3>
              <ul>
                {[
                  ...result.interpretation.defaults_applied,
                  ...result.interpretation.notes,
                  ...Object.entries(result.interpretation.filters).map(
                    ([key, value]) => `${key}: ${value}`,
                  ),
                ].map((note, index) => (
                  <li key={index}>{note}</li>
                ))}
              </ul>
            </>
          )}
          {page && (
            <section aria-label="Source records">
              <h3>Source records · {page.record_count} total</h3>
              <p>
                Recomputed from current records. Later changes may alter the
                figure or pages.
              </p>
              {JSON.stringify(page.rows) !== JSON.stringify(result?.rows) && (
                <p role="alert">
                  The records changed since this figure was loaded. Show figures
                  again before comparing totals.
                </p>
              )}
              {page.unavailable_reason && (
                <p role="status">{page.unavailable_reason}</p>
              )}
              <ul>
                {page.records.map((record) => (
                  <li key={record.id}>
                    <strong>
                      {page.record_kind.replaceAll('_', ' ')} · {record.id}
                    </strong>
                    <dl>
                      {Object.entries(record.values).map(([key, value]) => (
                        <div key={key}>
                          <dt>{key.replaceAll('_', ' ')}</dt>
                          <dd>
                            {value === null ? 'Still open' : String(value)}
                          </dd>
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
                  Previous records
                </button>
              )}
              {page.next_offset !== null && (
                <button
                  disabled={busy}
                  onClick={() => void load(page.next_offset!)}
                >
                  Next records
                </button>
              )}
            </section>
          )}
        </>
      )}
    </section>
  )
}
