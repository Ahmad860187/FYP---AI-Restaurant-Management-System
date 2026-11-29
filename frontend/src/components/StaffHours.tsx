import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'
import { staffRequest, tenantPath } from '../api/staff'

type Clock = components['schemas']['ClockView']
type Report = components['schemas']['PayrollReport']
const clockPath = tenantPath + '/staff/time-clock'
const hours = (seconds: number) => (seconds / 3600).toFixed(2)

export function StaffTimeClock() {
  const { t, i18n } = useTranslation()
  const [clock, setClock] = useState<Clock | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const abort = new AbortController()
    staffRequest<Clock>(clockPath, 'GET', undefined, abort.signal)
      .then((current) => {
        if (!abort.signal.aborted) setClock(current)
      })
      .catch((failure: unknown) => {
        if (!abort.signal.aborted) setError(String(failure))
      })
    return () => abort.abort()
  }, [])

  async function update(current?: Clock) {
    setBusy(true)
    setError('')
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
      setError(String(failure))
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
      {error && <p role="alert">{error}</p>}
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
  const { t } = useTranslation()
  const [report, setReport] = useState<Report | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function load(data: FormData) {
    setReport(null)
    setBusy(true)
    setError('')
    try {
      const query = new URLSearchParams({
        start_date: String(data.get('start_date')),
        end_date: String(data.get('end_date')),
      })
      setReport(
        await staffRequest<Report>(tenantPath + '/staff/payroll?' + query),
      )
    } catch (failure) {
      setError(String(failure))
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
      {error && <p role="alert">{error}</p>}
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
                <tr key={row.login}>
                  <th scope="row">{row.login}</th>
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
        </>
      )}
    </section>
  )
}
