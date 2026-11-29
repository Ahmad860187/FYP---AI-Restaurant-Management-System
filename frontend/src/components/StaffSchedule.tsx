import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'
import { staffRequest, tenantPath } from '../api/staff'

type Schedule = components['schemas']['ScheduleView']
type Shift = components['schemas']['ScheduleShift']
const path = tenantPath + '/staff/schedule'

export function StaffSchedule({ canManage }: { canManage: boolean }) {
  const { t } = useTranslation()
  const [week, setWeek] = useState('')
  const [schedule, setSchedule] = useState<Schedule | null>(null)
  const [shifts, setShifts] = useState<Shift[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [published, setPublished] = useState(false)
  const loadingWeek = !schedule && !error

  function show(next: Schedule) {
    setSchedule(next)
    setWeek(next.week_start)
    setShifts(next.shifts)
  }

  useEffect(() => {
    const controller = new AbortController()
    const query = canManage ? '?manage=true' : ''
    staffRequest<Schedule>(path + query, 'GET', undefined, controller.signal)
      .then((next) => {
        if (!controller.signal.aborted) show(next)
      })
      .catch((failure: unknown) => {
        if (!controller.signal.aborted) setError(String(failure))
      })
    return () => controller.abort()
  }, [canManage])

  async function load(requested: string) {
    setBusy(true)
    setError('')
    setPublished(false)
    try {
      const query = new URLSearchParams({
        week_start: requested,
        manage: String(canManage),
      })
      show(await staffRequest<Schedule>(path + '?' + query))
    } catch (failure) {
      setError(String(failure))
    } finally {
      setBusy(false)
    }
  }

  async function publish(current: Schedule) {
    setBusy(true)
    setError('')
    setPublished(false)
    try {
      const saved = await staffRequest<Schedule>(path, 'PUT', {
        week_start: current.week_start,
        version: current.version,
        shifts,
      })
      show(saved)
      setPublished(true)
      window.dispatchEvent(new Event('staff-schedule-published'))
    } catch (failure) {
      setError(String(failure))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="staff-card" aria-busy={busy}>
      <h2>{t('schedule.heading')}</h2>
      <form
        className="staff-schedule-controls"
        onSubmit={(event) => {
          event.preventDefault()
          void load(week)
        }}
      >
        <label>
          {t('schedule.week')}
          <input
            type="date"
            value={week}
            onChange={(event) => setWeek(event.target.value)}
            disabled={busy || loadingWeek}
            required
          />
        </label>
        <button disabled={busy || loadingWeek}>{t('schedule.open')}</button>
      </form>
      {schedule && (
        <>
          <p>
            {schedule.week_start} · {schedule.timezone}
          </p>
          {schedule.published_weeks.length > 0 && (
            <div className="staff-schedule-controls">
              {schedule.published_weeks.map((start) => (
                <button
                  key={start}
                  disabled={busy}
                  aria-pressed={start === schedule.week_start}
                  onClick={() => void load(start)}
                >
                  {start}
                </button>
              ))}
            </div>
          )}
          {schedule.published_at && <p role="status">{t('schedule.notice')}</p>}
          {canManage ? (
            <form
              onSubmit={(event) => {
                event.preventDefault()
                void publish(schedule)
              }}
            >
              <fieldset disabled={busy}>
                <legend>{t('schedule.edit')}</legend>
                {shifts.map((shift, index) => (
                  <div className="staff-schedule-controls" key={index}>
                    <label>
                      {t('schedule.employee')}
                      <select
                        required
                        aria-label={t('schedule.employee')}
                        value={shift.member_id}
                        onChange={(event) => {
                          const member_id = event.target.value
                          setShifts((items) =>
                            items.map((item, position) =>
                              position === index
                                ? { ...item, member_id }
                                : item,
                            ),
                          )
                        }}
                      >
                        <option value="">{t('schedule.chooseEmployee')}</option>
                        {schedule.members.map((person) => (
                          <option
                            key={person.id}
                            value={person.id}
                            disabled={!person.active}
                          >
                            {person.login}
                          </option>
                        ))}
                      </select>
                    </label>
                    {(['starts_at', 'ends_at'] as const).map((field) => (
                      <label key={field}>
                        {t(`schedule.${field}`)}
                        <input
                          type="datetime-local"
                          required
                          value={shift[field].slice(0, 16)}
                          onChange={(event) => {
                            const value = event.target.value
                            setShifts((items) =>
                              items.map((item, position) =>
                                position === index
                                  ? { ...item, [field]: value }
                                  : item,
                              ),
                            )
                          }}
                        />
                      </label>
                    ))}
                    <button
                      type="button"
                      onClick={() =>
                        setShifts((items) =>
                          items.filter((_, i) => i !== index),
                        )
                      }
                    >
                      {t('schedule.remove')}
                    </button>
                  </div>
                ))}
                <button
                  type="button"
                  onClick={() =>
                    setShifts((items) => [
                      ...items,
                      { member_id: '', starts_at: '', ends_at: '' },
                    ])
                  }
                >
                  {t('schedule.add')}
                </button>
                <button className="primary-button">
                  {t('schedule.publish')}
                </button>
              </fieldset>
            </form>
          ) : (
            <ul>
              {schedule.shifts.map((shift) => (
                <li key={shift.starts_at}>
                  {shift.starts_at.slice(0, 16).replace('T', ' ')} –{' '}
                  {shift.ends_at.slice(0, 16).replace('T', ' ')}
                </li>
              ))}
            </ul>
          )}
          {!canManage && !schedule.shifts.length && (
            <p>
              {t(
                schedule.version
                  ? 'schedule.noShifts'
                  : 'schedule.notPublished',
              )}
            </p>
          )}
        </>
      )}
      {published && <p role="status">{t('schedule.saved')}</p>}
      {error && <p role="alert">{error}</p>}
    </section>
  )
}
