import { ThemePicker } from './ThemePicker'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getMenu, takeEarlyMenu } from '../api/restaurant'
import type { ApiMenu } from '../api/restaurant'
import { filterItems, menuCategories, menuItems } from '../domain/menu'
import i18next from '../i18n'
import { DishCard } from './DishCard'
import { Icon } from './Icon'
import { LanguagePicker } from './LanguagePicker'
import './GuestMenu.css'

/**
 * The menu a guest opens from the table's QR code (SCRUM-54): no app, account or
 * login, in the phone's language. Reading only; ordering from the phone is SCRUM-55.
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
  useEffect(() => {
    const controller = new AbortController()
    const request = takeEarlyMenu() ?? getMenu(controller.signal)
    request
      .then((next) => {
        if (!controller.signal.aborted) setMenu(next)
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
        <p className="guest-intro">{t('guest.intro')}</p>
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
          {shown.map((item) => (
            <DishCard key={item.id} item={item} />
          ))}
        </div>
        {!loading && !error && shown.length === 0 && (
          <p className="guest-empty">{t('menu.noResults')}</p>
        )}
        <p className="menu-footnote">
          <Icon name="leaf" size={16} /> {t('menu.footnote')}
        </p>
      </main>
    </div>
  )
}
