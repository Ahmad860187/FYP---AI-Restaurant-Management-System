import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiFailure } from '../api/restaurant'
import type { components } from '../api/schema'
import { staffRequest, tenantPath } from '../api/staff'
import { SourceEvidence } from './SourceEvidence'

type Clock = components['schemas']['ClockView']
type Report = components['schemas']['PayrollReport']
type ClockError =
  | 'hours.clockLoadFailed'
  | 'hours.clockSaveFailed'
  | 'hours.clockChanged'
  | 'hours.clockRefreshFailed'
type PayrollError =
  'hours.dateOrder' | 'hours.invalidPeriod' | 'hours.payrollLoadFailed'
const clockPath = tenantPath + '/staff/time-clock'
const hours = (seconds: number) => (seconds / 3600).toFixed(2)

export function StaffTimeClock() {
  const { t, i18n } = useTranslation()
  const [clock, setClock] = useState<Clock | null>(null)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState<ClockError | null>(null)

  useEffect(() => {
    const abort = new AbortController()
    staffRequest<Clock>(clockPath, 'GET', undefined, abort.signal)
      .then((current) => {
        if (!abort.signal.aborted) setClock(current)
      })
      .catch(() => {
        if (!abort.signal.aborted) setError('hours.clockLoadFailed')
      })
      .finally(() => {
        if (!abort.signal.aborted) setBusy(false)
      })
    return () => abort.abort()
  }, [])

  async function update(current?: Clock) {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      setClock(
        current
          ? await staffRequest<Clock>(clockPath, 'PUT', {
              clocked_in: !current.clocked_in,
              version: current.version,
            })
          : await staffRequest<Clock>(clockPath),
      )
    } catch (failure) {
      if (
        current &&
        failure instanceof ApiFailure &&
        failure.code === 'clock_changed'
      ) {
        setClock(null)
        try {
          setClock(await staffRequest<Clock>(clockPath))
          setError('hours.clockChanged')
        } catch {
          setError('hours.clockRefreshFailed')
        }
      } else {
        setError(current ? 'hours.clockSaveFailed' : 'hours.clockLoadFailed')
      }
    } finally {
      setBusy(false)
    }
  }

  const latest = clock?.clocked_in ? clock.starts_at : clock?.ends_at
  return (
    <section className="staff-card" aria-busy={busy}>
      <h2>{t('hours.clock')}</h2>
      {clock && (
        <>
          <p role="status">
            {t(clock.clocked_in ? 'hours.clockedIn' : 'hours.clockedOut')}
            {latest && ` · ${new Date(latest).toLocaleString(i18n.language)}`}
          </p>
          <button
            className="primary-button"
            disabled={busy}
            onClick={() => void update(clock)}
          >
            {t(clock.clocked_in ? 'hours.clockOut' : 'hours.clockIn')}
          </button>
        </>
      )}
      <button disabled={busy} onClick={() => void update()}>
        {t('hours.refresh')}
      </button>
      {error && <p role="alert">{t(error)}</p>}
    </section>
  )
}

function csvCell(value: string) {
  const literal = /^[-=+@\t\r\n]/.test(value) ? "'" + value : value
  return '"' + literal.replaceAll('"', '""') + '"'
}

function reportCsv(report: Report) {
  const headers =
    'staff,scheduled_hours,actual_hours,scheduled_seconds,actual_seconds,open_punch'
  const rows = report.rows.map((row) =>
    [
      csvCell(row.login),
      hours(row.scheduled_seconds),
      hours(row.actual_seconds),
      row.scheduled_seconds,
      row.actual_seconds,
      row.open_punch,
    ].join(','),
  )
  return [headers, ...rows].join('\r\n')
}

function csvLink(report: Report) {
  return 'data:text/csv;charset=utf-8,' + encodeURIComponent(reportCsv(report))
}

export function PayrollHours() {
  const { t, i18n } = useTranslation()
  const [report, setReport] = useState<Report | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<PayrollError | null>(null)
  const [source, setSource] = useState<{
    row: Report['rows'][number]
    trigger: HTMLButtonElement
  } | null>(null)

  async function load(data: FormData) {
    if (busy) return
    setSource(null)
    setReport(null)
    const startDate = String(data.get('start_date'))
    const endDate = String(data.get('end_date'))
    if (endDate < startDate) {
      setError('hours.dateOrder')
      return
    }
    setBusy(true)
    setError(null)
    try {
      const query = new URLSearchParams({
        start_date: startDate,
        end_date: endDate,
      })
      setReport(
        await staffRequest<Report>(tenantPath + '/staff/payroll?' + query),
      )
    } catch (failure) {
      setError(
        failure instanceof ApiFailure &&
          failure.code === 'invalid_payroll_period'
          ? 'hours.invalidPeriod'
          : 'hours.payrollLoadFailed',
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="staff-card" aria-busy={busy}>
      <h2>{t('hours.payroll')}</h2>
      <form
        className="staff-schedule-controls"
        onSubmit={(event) => {
          event.preventDefault()
          void load(new FormData(event.currentTarget))
        }}
      >
        <label>
          {t('hours.from')}
          <input type="date" name="start_date" required />
        </label>
        <label>
          {t('hours.through')}
          <input type="date" name="end_date" required />
        </label>
        <button disabled={busy}>{t('hours.load')}</button>
      </form>
      {error && <p role="alert">{t(error)}</p>}
      {report && (
        <>
          <p>
            {report.start_date} – {report.end_date} · {report.timezone}
          </p>
          <table>
            <thead>
              <tr>
                <th scope="col">{t('schedule.employee')}</th>
                <th scope="col">{t('hours.scheduled')}</th>
                <th scope="col">{t('hours.actual')}</th>
                <th scope="col">{t('hours.needsReview')}</th>
              </tr>
            </thead>
            <tbody>
              {report.rows.map((row) => (
                <tr key={row.member_id}>
                  <th scope="row">
                    <div>{row.login}</div>
                    <button
                      aria-haspopup="dialog"
                      onClick={(event) =>
                        setSource({ row, trigger: event.currentTarget })
                      }
                    >
                      {t('evidence.view')}
                    </button>
                  </th>
                  <td>{hours(row.scheduled_seconds)}</td>
                  <td>{hours(row.actual_seconds)}</td>
                  <td>{row.open_punch && t('hours.openPunch')}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <a
            download={`payroll-${report.start_date}-${report.end_date}.csv`}
            href={csvLink(report)}
          >
            {t('hours.csv')}
          </a>
          {source && (
            <SourceEvidence<components['schemas']['PayrollEvidence']>
              id="payroll-source-records"
              context={
                source.row.login +
                ' · ' +
                report.start_date +
                ' – ' +
                report.end_date
              }
              path={
                '/staff/payroll/evidence?' +
                new URLSearchParams({
                  member_id: source.row.member_id,
                  start_date: report.start_date,
                  end_date: report.end_date,
                })
              }
              close={() => {
                setSource(null)
                source.trigger.focus()
              }}
            >
              {(page) => {
                const dateTime = (iso: string) =>
                  new Date(iso).toLocaleString(i18n.language, {
                    timeZone: page.timezone,
                  })
                const changed =
                  page.row.actual_seconds !== source.row.actual_seconds ||
                  page.row.scheduled_seconds !== source.row.scheduled_seconds ||
                  page.row.open_punch !== source.row.open_punch
                return (
                  <>
                    <p>{t('sourceEvidence.payrollBasis')}</p>
                    {changed && (
                      <p role="alert">{t('brief.evidenceChanged')}</p>
                    )}
                    <p>
                      {t('sourceEvidence.payrollTotals', {
                        scheduled: page.row.scheduled_seconds,
                        actual: page.row.actual_seconds,
                      })}
                    </p>
                    <ul className="brief-evidence-records">
                      {page.records.map((record) => (
                        <li key={record.kind + ':' + record.id}>
                          <strong>
                            {t(
                              record.kind === 'shift'
                                ? 'sourceEvidence.plannedInterval'
                                : 'sourceEvidence.actualInterval',
                            )}
                          </strong>
                          <p>
                            {record.ends_at
                              ? t('sourceEvidence.interval', {
                                  start: dateTime(record.starts_at),
                                  end: dateTime(record.ends_at),
                                })
                              : dateTime(record.starts_at)}
                          </p>
                          <p>
                            {record.counted_microseconds === null ||
                            !record.counted_from ||
                            !record.counted_until
                              ? t('sourceEvidence.unclosed')
                              : t('sourceEvidence.includedInterval', {
                                  start: dateTime(record.counted_from),
                                  end: dateTime(record.counted_until),
                                  seconds: (
                                    record.counted_microseconds / 1_000_000
                                  ).toFixed(6),
                                })}
                          </p>
                        </li>
                      ))}
                    </ul>
                  </>
                )
              }}
            </SourceEvidence>
          )}
        </>
      )}
    </section>
  )
}
