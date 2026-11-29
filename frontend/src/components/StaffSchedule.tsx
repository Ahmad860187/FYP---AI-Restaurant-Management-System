import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'
import { ApiFailure } from '../api/restaurant'
import { staffRequest, tenantPath } from '../api/staff'

type Schedule = components['schemas']['ScheduleView']
type Shift = components['schemas']['ScheduleShiftInput'] & {
  has_started: boolean
}
const path = tenantPath + '/staff/schedule'

export function StaffSchedule({ canManage }: { canManage: boolean }) {
  const { t, i18n } = useTranslation()
  const [personal, setPersonal] = useState(false)
  const manage = canManage && !personal
  const [week, setWeek] = useState('')
  const [schedule, setSchedule] = useState<Schedule | null>(null)
  const [shifts, setShifts] = useState<Shift[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [published, setPublished] = useState(false)
  const loadingWeek = !schedule && !error
  const weekFormat = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: 'medium',
    timeZone: 'UTC',
  })
  const shiftFormat = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone: 'UTC',
  })

  function show(next: Schedule) {
    setSchedule(next)
    setWeek(next.week_start)
    setShifts(next.shifts)
  }

  useEffect(() => {
    const controller = new AbortController()
    const query = manage ? '?manage=true' : ''
    staffRequest<Schedule>(path + query, 'GET', undefined, controller.signal)
      .then((next) => {
        if (!controller.signal.aborted) show(next)
      })
      .catch((failure: unknown) => {
        if (!controller.signal.aborted) setError(String(failure))
      })
    return () => controller.abort()
  }, [manage])

  useEffect(() => {
    if (
      manage ||
      !schedule?.notice_version ||
      !schedule.unread_weeks?.includes(schedule.week_start)
    )
      return
    const controller = new AbortController()
    void staffRequest<void>(
      path + '/seen',
      'POST',
      {
        week_start: schedule.week_start,
        version: schedule.notice_version,
      },
      controller.signal,
    )
      .then(() => {
        if (!controller.signal.aborted)
          window.dispatchEvent(new Event('staff-schedule-seen'))
      })
      .catch(() => {
        // The notice remains unread if the acknowledgement did not reach the server.
      })
    return () => controller.abort()
  }, [manage, schedule])

  function showError(failure: unknown) {
    if (failure instanceof ApiFailure) {
      setError(
        t(`schedule.errors.${failure.code}`, { defaultValue: failure.message }),
      )
    } else {
      setError(t('schedule.errors.failed'))
    }
  }

  async function load(requested: string) {
    setBusy(true)
    setError('')
    setPublished(false)
    try {
      const query = new URLSearchParams({
        week_start: requested,
        manage: String(manage),
      })
      show(await staffRequest<Schedule>(path + '?' + query))
    } catch (failure) {
      showError(failure)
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
        shifts: shifts.map(({ id, member_id, starts_at, ends_at }) => ({
          id,
          member_id,
          starts_at,
          ends_at,
        })),
      })
      show(saved)
      setPublished(true)
      window.dispatchEvent(new Event('staff-schedule-published'))
    } catch (failure) {
      showError(failure)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="staff-card" aria-busy={busy}>
      <h2>{t('schedule.heading')}</h2>
      {canManage && (
        <button
          type="button"
          disabled={busy || loadingWeek}
          onClick={() => {
            setSchedule(null)
            setWeek('')
            setShifts([])
            setPublished(false)
            setError('')
            setPersonal(!personal)
          }}
        >
          {t(manage ? 'schedule.personal' : 'schedule.roster')}
        </button>
      )}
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
            {weekFormat.format(new Date(schedule.week_start + 'T00:00:00Z'))} ·{' '}
            {schedule.timezone}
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
                  {weekFormat.format(new Date(start + 'T00:00:00Z'))}
                </button>
              ))}
            </div>
          )}
          {manage ? (
            <form
              onSubmit={(event) => {
                event.preventDefault()
                void publish(schedule)
              }}
            >
              <fieldset disabled={busy}>
                <legend>{t('schedule.edit')}</legend>
                {shifts.map((shift, index) => (
                  <div
                    className="staff-schedule-controls"
                    key={shift.id ?? index}
                  >
                    <label>
                      {t('schedule.employee')}
                      <select
                        required
                        disabled={shift.has_started}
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
                          disabled={shift.has_started}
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
                      disabled={shift.has_started}
                      onClick={() =>
                        setShifts((items) =>
                          items.filter((_, i) => i !== index),
                        )
                      }
                    >
                      {t('schedule.remove')}
                    </button>
                    {shift.has_started && <span>{t('schedule.started')}</span>}
                  </div>
                ))}
                <button
                  type="button"
                  onClick={() =>
                    setShifts((items) => [
                      ...items,
                      {
                        member_id: '',
                        starts_at: '',
                        ends_at: '',
                        has_started: false,
                      },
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
                <li key={shift.id}>
                  {shiftFormat.format(new Date(shift.starts_at + 'Z'))} –{' '}
                  {shiftFormat.format(new Date(shift.ends_at + 'Z'))}
                </li>
              ))}
            </ul>
          )}
          {!manage && !schedule.shifts.length && (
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
