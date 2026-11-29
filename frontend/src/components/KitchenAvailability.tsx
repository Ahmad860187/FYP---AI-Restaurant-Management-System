import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { setDishAvailability } from '../api/kitchen'
import type { DishAvailabilityUpdate } from '../api/kitchen'
import { getMenu } from '../api/restaurant'
import type { ApiMenu } from '../api/restaurant'
import { ConnectionRequired } from '../connectivity'
import { MAX_NOTES_LENGTH } from '../domain/menu'

const reasons = [
  'sold_out',
  'missing_ingredient',
  'equipment',
  'other',
] as const satisfies readonly Extract<
  DishAvailabilityUpdate,
  { status: 'unavailable' }
>['reason'][]

export function KitchenAvailability({ online }: { online: boolean }) {
  const { t, i18n } = useTranslation()
  const [items, setItems] = useState<ApiMenu['items'] | null>(null)
  const [itemId, setItemId] = useState('')
  const [loadingError, setLoadingError] = useState(false)
  const [reload, setReload] = useState(0)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [announcement, setAnnouncement] = useState('')
  const savingRef = useRef(false)

  useEffect(() => {
    const request = new AbortController()
    getMenu(request.signal).then(
      (menu) => {
        if (!request.signal.aborted) setItems(menu.items)
      },
      () => {
        if (!request.signal.aborted) setLoadingError(true)
      },
    )
    return () => request.abort()
  }, [reload])

  const item = items?.find((entry) => entry.id === itemId)
  const language = i18n.resolvedLanguage || 'en'
  const dishName = (entry: ApiMenu['items'][number]) =>
    entry.translations?.[language]?.name ?? entry.name

  async function save(data: FormData) {
    if (!item || !online || savingRef.current) return
    const reason = reasons.find((option) => option === data.get('reason'))
    if (item.available && !reason) return
    const update: DishAvailabilityUpdate = reason
      ? { status: 'unavailable', reason, note: String(data.get('note') ?? '') }
      : { status: 'available' }
    savingRef.current = true
    setSaving(true)
    setError('')
    setAnnouncement('')
    try {
      const changed = await setDishAvailability(item.id, update)
      setItems(
        (previous) =>
          previous?.map((entry) =>
            entry.id === changed.menu_item_id
              ? { ...entry, available: changed.available }
              : entry,
          ) ?? null,
      )
      setAnnouncement(
        t(
          changed.available
            ? 'kitchenAvailability.restored'
            : 'kitchenAvailability.marked',
          { name: dishName(item) },
        ),
      )
    } catch (failure) {
      setError(
        failure instanceof ConnectionRequired
          ? failure.message
          : t('kitchenAvailability.saveFailed'),
      )
    } finally {
      savingRef.current = false
      setSaving(false)
    }
  }

  return (
    <section
      className="kitchen-notice"
      aria-label={t('kitchenAvailability.title')}
    >
      {loadingError ? (
        <div className="kitchen-controls">
          <p role="alert">{t('menu.loadFailed')}</p>
          <button
            type="button"
            onClick={() => {
              setLoadingError(false)
              setReload((previous) => previous + 1)
            }}
          >
            {t('menu.retry')}
          </button>
        </div>
      ) : !items ? (
        <p role="status">{t('menu.loading')}</p>
      ) : items.length === 0 ? (
        <p>{t('kitchenAvailability.empty')}</p>
      ) : (
        <form
          className="kitchen-controls kitchen-availability"
          onSubmit={(event) => {
            event.preventDefault()
            void save(new FormData(event.currentTarget))
          }}
        >
          <label>
            {t('kitchenAvailability.dish')}
            <select
              value={itemId}
              disabled={saving}
              onChange={(event) => {
                setItemId(event.target.value)
                setError('')
                setAnnouncement('')
              }}
            >
              <option value="">{t('kitchenAvailability.pickDish')}</option>
              {items.map((entry) => (
                <option key={entry.id} value={entry.id}>
                  {entry.available
                    ? dishName(entry)
                    : t('kitchenAvailability.unavailableDish', {
                        name: dishName(entry),
                      })}
                </option>
              ))}
            </select>
          </label>
          {item?.available && (
            <div className="kitchen-controls" key={item.id}>
              <label>
                {t('kitchenAvailability.reason')}
                <select
                  name="reason"
                  required
                  disabled={saving}
                  defaultValue=""
                >
                  <option value="" disabled>
                    {t('kitchenAvailability.pickReason')}
                  </option>
                  {reasons.map((reason) => (
                    <option key={reason} value={reason}>
                      {t(`kitchenAvailability.reasons.${reason}`)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t('kitchenAvailability.note')}
                <input
                  name="note"
                  maxLength={MAX_NOTES_LENGTH}
                  disabled={saving}
                />
              </label>
            </div>
          )}
          {item && (
            <button disabled={saving || !online}>
              {t(
                saving
                  ? 'kitchenActions.saving'
                  : item.available
                    ? 'kitchenAvailability.mark'
                    : 'kitchenAvailability.restore',
              )}
            </button>
          )}
        </form>
      )}
      {error && <p role="alert">{error}</p>}
      {announcement && <p role="status">{announcement}</p>}
    </section>
  )
}
