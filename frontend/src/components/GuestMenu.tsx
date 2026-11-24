import { ThemePicker } from './ThemePicker'
import {
  lazy,
  Suspense,
  useEffect,
  useState,
  useSyncExternalStore,
} from 'react'
import { useTranslation } from 'react-i18next'
import { getMenu, takeEarlyMenu } from '../api/restaurant'
import type { ApiMenu } from '../api/restaurant'
import {
  addItem,
  canAdd,
  filterItems,
  formatCents,
  menuAllergens,
  menuCategories,
  menuItems,
  quantityOf,
  subtotalCents,
} from '../domain/menu'
import type { CartLine } from '../domain/menu'
import { isGuestSendUnconfirmed, subscribeGuestSend } from '../domain/guestSend'
import i18next from '../i18n'
import { DishCard } from './DishCard'
import { Icon } from './Icon'
import { LanguagePicker } from './LanguagePicker'
import './GuestMenu.css'

// Loaded after the menu is on screen, so ordering never slows the first view (SCRUM-54).
const GuestOrder = lazy(() =>
  import('./GuestOrder').then((module) => ({ default: module.GuestOrder })),
)

/**
 * The menu a guest opens from the table's QR code (SCRUM-54): no app, account or
 * login, in the phone's language. With a table in the link the guest can also order
 * from the phone (SCRUM-55); the label only names the table on the order.
 */
export function GuestMenu({ table }: { table: string }) {
  const { t, i18n } = useTranslation()
  const language = i18n.resolvedLanguage ?? 'en'
  const [menu, setMenu] = useState<ApiMenu | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [reload, setReload] = useState(0)
  // null = all dishes; otherwise a category id from the API.
  const [category, setCategory] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [lines, setLines] = useState<CartLine[]>([])
  const ordering = table !== ''
  // An unconfirmed send freezes the draft until the server answers (SCRUM-55).
  const frozen = useSyncExternalStore(
    subscribeGuestSend,
    isGuestSendUnconfirmed,
  )
  useEffect(() => {
    const controller = new AbortController()
    const request = takeEarlyMenu() ?? getMenu(controller.signal)
    request
      .then((next) => {
        if (controller.signal.aborted) return
        setMenu(next)
        // Dishes that are no longer offered leave the draft (prices come from here).
        const fresh = new Map(menuItems(next).map((item) => [item.id, item]))
        setLines((previous) =>
          previous.flatMap((line) => {
            const item = fresh.get(line.item.id)
            return item?.available ? [{ ...line, item }] : []
          }),
        )
      })
      .catch((failure: unknown) => {
        if (!controller.signal.aborted) {
          setError(
            failure instanceof Error
              ? failure.message
              : i18next.t('menu.loadFailed'),
          )
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [reload])

  const items = menu ? menuItems(menu, language, t('menu.otherCategory')) : []
  const categories = [null, ...(menu ? menuCategories(menu, language) : [])]
  const shown = filterItems(items, category, query)
  const itemsById = new Map(items.map((item) => [item.id, item]))
  // Lines keep the dish they were added with; show it in the current language.
  const shownLines = lines.map((line) => ({
    ...line,
    item: itemsById.get(line.item.id) ?? line.item,
  }))
  const quantity = lines.reduce((total, line) => total + line.quantity, 0)
  const currency = menu?.currency || 'USD'

  return (
    <div className="guest-shell">
      <header className="guest-header">
        <span className="brand" dir="ltr">
          mise<span className="brand-dot">.</span>
        </span>
        <div className="guest-place">
          <strong>{t('app.restaurant')}</strong>
          {table && <span>{t('guest.table', { table })}</span>}
        </div>
        <ThemePicker />
        <LanguagePicker />
      </header>
      <main id="workspace" className="guest-menu">
        <h1>{t('guest.title')}</h1>
        <p className="guest-intro">
          {t(ordering ? 'guest.orderIntro' : 'guest.intro')}
        </p>
        <div className="guest-filters">
          <label className="search-field">
            <Icon name="search" size={18} />
            <input
              type="search"
              aria-label={t('menu.search')}
              placeholder={t('menu.searchPlaceholder')}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
          <div className="categories" aria-label={t('menu.categories')}>
            {categories.map((entry) => (
              <button
                key={entry?.id ?? ''}
                aria-pressed={category === (entry?.id ?? null)}
                onClick={() => setCategory(entry?.id ?? null)}
              >
                {entry?.name ?? t('menu.allDishes')}
              </button>
            ))}
          </div>
        </div>
        {loading && <p role="status">{t('menu.loading')}</p>}
        {error && (
          <div className="menu-error" role="alert">
            <p>{error}</p>
            <button
              onClick={() => {
                setLoading(true)
                setError('')
                setReload((value) => value + 1)
              }}
            >
              {t('menu.retry')}
            </button>
          </div>
        )}
        <div className="menu-grid">
          {shown.map((item) => {
            const inOrder = quantityOf(lines, item.id)
            return (
              <DishCard
                key={item.id}
                item={item}
                action={
                  ordering &&
                  item.available && (
                    <button
                      className={'add-button' + (inOrder ? ' has-items' : '')}
                      aria-label={t('menu.add', { name: item.name })}
                      disabled={frozen || !canAdd(lines, item)}
                      onClick={() =>
                        setLines((previous) => addItem(previous, item))
                      }
                    >
                      {inOrder > 0 && <span>{inOrder}</span>}
                      <Icon name="plus" size={18} />
                    </button>
                  )
                }
              />
            )
          })}
        </div>
        {!loading && !error && shown.length === 0 && (
          <p className="guest-empty">{t('menu.noResults')}</p>
        )}
        {ordering && menu && (
          <Suspense fallback={null}>
            <GuestOrder
              lines={shownLines}
              setLines={setLines}
              allergenChoices={menuAllergens(items, language)}
              currency={currency}
              table={table}
              onMenuStale={() => setReload((value) => value + 1)}
            />
          </Suspense>
        )}
        <p className="menu-footnote">
          <Icon name="leaf" size={16} /> {t('menu.footnote')}
        </p>
      </main>
      {ordering && quantity > 0 && (
        <button
          className="guest-order-bar"
          onClick={() =>
            document.getElementById('guest-order')?.scrollIntoView({
              behavior: window.matchMedia('(prefers-reduced-motion: reduce)')
                .matches
                ? 'instant'
                : 'smooth',
              block: 'start',
            })
          }
        >
          <Icon name="order" size={18} />
          <span>{t('order.viewOrder', { count: quantity })}</span>
          <strong>
            {formatCents(subtotalCents(lines), currency, language)}
          </strong>
          <Icon name="arrow" size={18} />
        </button>
      )}
    </div>
  )
}
