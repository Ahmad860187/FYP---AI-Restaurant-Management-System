import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { setDefaultPrepTime } from '../api/kitchen'
import type { TicketLine } from '../api/kitchen'

type Props = {
  line: TicketLine
  /** The queue's generated_at: start times are counted from the server's clock. */
  checkedAt: string
  canSetDefault: boolean
}

/** How long "Usual time saved." stays on screen. */
export const SAVED_MESSAGE_MS = 4000

/**
 * When to start a line so the order's lines are ready together (SCRUM-145). Advice
 * only: the line's own Start button works at any time. An estimate can be corrected
 * by the head chef with the dish's usual time.
 */
export function KitchenStartTime({ line, checkedAt, canSetDefault }: Props) {
  const { t, i18n } = useTranslation()
  const [editing, setEditing] = useState(false)
  const [minutes, setMinutes] = useState('')
  const [saved, setSaved] = useState(false)
  const [failed, setFailed] = useState(false)
  // One request per edit: a second click while saving would race the first and could
  // leave both "saved" and "failed" on screen.
  const [saving, setSaving] = useState(false)
  const savingRef = useRef(false)
  // The confirmation is not left on a screen that stays open all service; a failure
  // stays until the next try.
  useEffect(() => {
    if (!saved) return
    const timer = setTimeout(() => setSaved(false), SAVED_MESSAGE_MS)
    return () => clearTimeout(timer)
  }, [saved])
  if (line.status !== 'queued' || !line.start_at) return null
  const canEdit = line.start_time_estimated && canSetDefault
  const value = Number(minutes)
  const valid = /^\d{1,3}$/.test(minutes) && value >= 1 && value <= 240
  const wait = Math.ceil(
    (Date.parse(line.start_at) - Date.parse(checkedAt)) / 60000,
  )
  const clock = new Date(line.start_at).toLocaleTimeString(
    i18n.resolvedLanguage || 'en',
    { hour: '2-digit', minute: '2-digit' },
  )

  async function save() {
    if (!valid || savingRef.current) return
    savingRef.current = true
    setSaving(true)
    setSaved(false)
    setFailed(false)
    try {
      await setDefaultPrepTime(line.menu_item_id, value)
      setEditing(false)
      setMinutes('')
      setSaved(true)
    } catch {
      setFailed(true)
    } finally {
      savingRef.current = false
      setSaving(false)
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
      {canEdit && !editing && (
        <button className="kitchen-link" onClick={() => setEditing(true)}>
          {t('kitchenTiming.setUsual')}
        </button>
      )}
      {canEdit && editing && (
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
              aria-invalid={minutes !== '' && !valid}
              onChange={(event) => setMinutes(event.target.value.trim())}
            />
          </label>
          {minutes !== '' && !valid && (
            <p className="kitchen-hint">{t('kitchenTiming.range')}</p>
          )}
          <button disabled={!valid || saving}>{t('kitchenTiming.save')}</button>
        </form>
      )}
      {saved && <p role="status">{t('kitchenTiming.saved')}</p>}
      {failed && <p role="alert">{t('kitchenTiming.failed')}</p>}
    </div>
  )
}
