import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { setDefaultPrepTime } from '../api/kitchen'
import type { TicketLine } from '../api/kitchen'

type Props = {
  line: TicketLine
  /** The queue's generated_at: start times are counted from the server's clock. */
  checkedAt: string
  canSetDefault: boolean
}

/**
 * When to start a line so the order's lines are ready together (SCRUM-145). Advice
 * only: the line's own Start button works at any time. An estimate can be corrected
 * by the head chef with the dish's usual time.
 */
export function KitchenStartTime({ line, checkedAt, canSetDefault }: Props) {
  const { t, i18n } = useTranslation()
  const [editing, setEditing] = useState(false)
  const [minutes, setMinutes] = useState('')
  const [message, setMessage] = useState('')
  if (line.status !== 'queued' || !line.start_at) return null
  const wait = Math.ceil(
    (Date.parse(line.start_at) - Date.parse(checkedAt)) / 60000,
  )
  const clock = new Date(line.start_at).toLocaleTimeString(
    i18n.resolvedLanguage || 'en',
    { hour: '2-digit', minute: '2-digit' },
  )

  async function save() {
    const value = Number(minutes)
    if (!Number.isInteger(value) || value < 1 || value > 240) return
    setMessage('')
    try {
      await setDefaultPrepTime(line.menu_item_id, value)
      setEditing(false)
      setMinutes('')
      setMessage(t('kitchenTiming.saved'))
    } catch {
      setMessage(t('kitchenTiming.failed'))
    }
  }

  return (
    <div className="kitchen-start">
      <p>
        <strong>
          {wait <= 0
            ? t('kitchenTiming.startNow')
            : t('kitchenTiming.startIn', { count: wait, time: clock })}
        </strong>
        {line.start_time_estimated && (
          <span className="kitchen-estimate">
            {' · '}
            {t('kitchenTiming.estimate')}
          </span>
        )}
      </p>
      {line.start_time_estimated && canSetDefault && !editing && (
        <button className="kitchen-link" onClick={() => setEditing(true)}>
          {t('kitchenTiming.setUsual')}
        </button>
      )}
      {editing && (
        <form
          onSubmit={(event) => {
            event.preventDefault()
            void save()
          }}
        >
          <label>
            {t('kitchenTiming.usualMinutes', { name: line.name })}
            <input
              inputMode="numeric"
              value={minutes}
              onChange={(event) => setMinutes(event.target.value.trim())}
            />
          </label>
          <button disabled={!/^\d{1,3}$/.test(minutes)}>
            {t('kitchenTiming.save')}
          </button>
        </form>
      )}
      {message && <p role="status">{message}</p>}
    </div>
  )
}
