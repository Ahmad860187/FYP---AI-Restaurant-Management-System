import {
  lazy,
  Suspense,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react'
import { useTranslation } from 'react-i18next'
import { ApiFailure, getMenu, postOrder } from './api/restaurant'
import type { ApiMenu, ApiOrder } from './api/restaurant'
import { AllergyPicker } from './components/AllergyPicker'
import { DishCard } from './components/DishCard'
import { FoodArt } from './components/FoodArt'
import { Icon } from './components/Icon'
import { LanguagePicker } from './components/LanguagePicker'
import { OutboxStatus } from './components/OutboxStatus'
import { ReviewDialog } from './components/ReviewDialog'
import { enqueue } from './offline/outbox'
import {
  addItem,
  canAdd,
  cents,
  changeQuantity,
  commitAllergyDrafts,
  filterItems,
  formatCents,
  formatList,
  hasAllergyDrafts,
  hasStuckAllergyDrafts,
  MAX_NOTES_LENGTH,
  MAX_ORDER_LINES,
  MAX_QUANTITY,
  menuAllergens,
  menuCategories,
  menuItems,
  money,
  orderBody,
  quantityOf,
  removeLine,
  setAllergyDraft,
  setLineNotes,
  shownAllergies,
  subtotalCents,
  toggleAllergenRequirement,
  toggleModifier,
} from './domain/menu'
import type { CartLine, MenuItem } from './domain/menu'
import {
  ConnectionRequired,
  getDisconnectedAt,
  subscribeConnection,
} from './connectivity'
import i18next from './i18n'
import { getRoute, subscribeRoute } from './routing'

const UNAVAILABLE_CODES = ['menu_item_unavailable', 'menu_item_not_found']
// Staff, bills and kitchen screens load on first visit, so guests and waiters
// download less.
const BillsWorkspace = lazy(() =>
  import('./components/BillsWorkspace').then((module) => ({
    default: module.BillsWorkspace,
  })),
)
const StaffWorkspace = lazy(() =>
  import('./components/StaffWorkspace').then((module) => ({
    default: module.StaffWorkspace,
  })),
)
const KitchenWorkspace = lazy(() =>
  import('./components/KitchenWorkspace').then((module) => ({
    default: module.KitchenWorkspace,
  })),
)

/**
 * How screen readers name a line. The stated allergies are part of it, so a plain
 * portion and an allergy portion of the same dish never sound alike.
 */
function lineLabel(
  line: CartLine,
  withAllergies: (label: string, allergens: string[]) => string,
): string {
  const notes = line.notes.trim()
  const label = line.item.name + (notes ? ' (' + notes + ')' : '')
  const allergens = shownAllergies(line)
  return allergens.length > 0 ? withAllergies(label, allergens) : label
}

function App() {
  const { t, i18n } = useTranslation()
  const language = i18n.resolvedLanguage ?? 'en'
  const disconnectedAt = useSyncExternalStore(
    subscribeConnection,
    getDisconnectedAt,
  )
  const route = useSyncExternalStore(subscribeRoute, getRoute)
  const [menu, setMenu] = useState<ApiMenu | null>(null)
  const [menuError, setMenuError] = useState('')
  const [menuLoading, setMenuLoading] = useState(true)
  const [reloadToken, setReloadToken] = useState(0)
  // null = all dishes; otherwise a category id from the API.
  const [category, setCategory] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [lines, setLines] = useState<CartLine[]>([])
  const [service, setService] = useState<'Dine in' | 'Takeaway'>('Dine in')
  const [table, setTable] = useState('T12')
  const [reviewing, setReviewing] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState<string[]>([])
  // The last attempt may or may not have reached the server, so it can be queued.
  const [canQueue, setCanQueue] = useState(false)
  const [confirmed, setConfirmed] = useState<ApiOrder | null>(null)
  const attempt = useRef<{ body: string; key: string } | null>(null)
  const [announcement, setAnnouncement] = useState('')
  // Counts blocked review taps, so each one shows (and announces) the message again.
  const [allergyBlocked, setAllergyBlocked] = useState(0)
  const allergyStuck = hasStuckAllergyDrafts(lines)
  // Once nothing is stuck, a later draft must not bring back an old message.
  if (!allergyStuck && allergyBlocked !== 0) setAllergyBlocked(0)
  useEffect(() => {
    const controller = new AbortController()
    getMenu(controller.signal)
      .then((next) => {
        if (controller.signal.aborted) return
        setMenu(next)
        const fresh = new Map(menuItems(next).map((item) => [item.id, item]))
        setLines((previous) =>
          previous.flatMap((line) => {
            const item = fresh.get(line.item.id)
            return item?.available ? [{ ...line, item }] : []
          }),
        )
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setMenu(null)
          setMenuError(
            error instanceof Error
              ? error.message
              : i18next.t('menu.loadFailed'),
          )
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setMenuLoading(false)
      })
    return () => controller.abort()
  }, [reloadToken])
  const staff = route === '/staff'
  const kitchen = route === '/kitchen'
  const billsRoute = route === '/bills'
  const knownRoute = [
    '/menu',
    '/orders/new',
    '/kitchen',
    '/bills',
    '/staff',
  ].includes(route)
  const quantity = lines.reduce((total, line) => total + line.quantity, 0)
  const items = menu ? menuItems(menu, language, t('menu.otherCategory')) : []
  const itemsById = new Map(items.map((item) => [item.id, item]))
  const allergenChoices = menuAllergens(items, language)
  // Lines keep the dish they were added with; show it in the current language.
  const shownLines = lines.map((line) => ({
    ...line,
    item: itemsById.get(line.item.id) ?? line.item,
  }))
  const categories = [null, ...(menu ? menuCategories(menu, language) : [])]
  const currency = menu?.currency || 'USD'
  const draftTotal = formatCents(subtotalCents(lines), currency, language)
  const serviceLabel = (name: 'Dine in' | 'Takeaway') =>
    name === 'Dine in' ? t('order.dineIn') : t('order.takeaway')
  const filtered = filterItems(items, category, query)

  function add(item: MenuItem) {
    if (!canAdd(lines, item)) {
      setAnnouncement(
        !item.available
          ? t('order.notAvailable', { name: item.name })
          : lines.length >= MAX_ORDER_LINES
            ? t('order.maxLines', { max: MAX_ORDER_LINES })
            : t('order.maxQuantity', { max: MAX_QUANTITY }),
      )
      return
    }
    setConfirmed(null)
    setLines((previous) => addItem(previous, item))
    setAnnouncement(t('order.added', { name: item.name }))
  }

  async function submitOrder() {
    if (!menu || submitting || lines.length === 0) return
    if (service === 'Dine in' && !table.trim()) {
      setSubmitError([t('order.needTable')])
      return
    }
    const body = orderBody(lines, service, table)
    const serialized = JSON.stringify(body)
    const key =
      attempt.current?.body === serialized
        ? attempt.current.key
        : crypto.randomUUID()
    attempt.current = { body: serialized, key }
    setSubmitting(true)
    setSubmitError([])
    setCanQueue(false)
    try {
      const saved = await postOrder(body, key)
      setConfirmed(saved)
      setReviewing(false)
      setLines([])
      attempt.current = null
      setAnnouncement(
        t('order.savedAnnouncement', { number: saved.display_number }),
      )
    } catch (error) {
      setCanQueue(
        !(error instanceof ApiFailure) ||
          error.status >= 500 ||
          [408, 429].includes(error.status),
      )
      if (
        error instanceof ApiFailure &&
        UNAVAILABLE_CODES.includes(error.code)
      ) {
        // Name each dish the server refused, then refresh the menu; the reload
        // drops dishes that are no longer available from this draft.
        setSubmitError([
          t('order.partlyUnavailable'),
          ...error.details.map((detail) =>
            t('order.noLongerAvailable', {
              name:
                shownLines[Number(detail.location[2])]?.item.name ??
                t('order.anItem'),
            }),
          ),
          t('order.removedRetry'),
        ])
        setReloadToken((value) => value + 1)
      } else if (error instanceof ConnectionRequired) {
        setSubmitError([
          t(
            error.reason === 'required'
              ? 'connection.orderRequired'
              : 'connection.orderUncertain',
          ),
        ])
      } else if (error instanceof ApiFailure) {
        setSubmitError([
          error.message,
          ...error.details.map((detail) => detail.message),
        ])
      } else {
        setSubmitError([t('order.connectionFailed')])
      }
    } finally {
      setSubmitting(false)
    }
  }

  // Keep the attempt's key: if the lost request did reach the server, the queued
  // copy is recognised as the same order and applied once (US-048a).
  function queueOrder() {
    const current = attempt.current
    if (!current) return
    enqueue(JSON.parse(current.body), current.key)
    attempt.current = null
    setLines([])
    setReviewing(false)
    setSubmitError([])
    setCanQueue(false)
    setAnnouncement(t('outbox.queued'))
  }

  return (
    <div className="app-shell">
      <a
        className="skip-link"
        href="#workspace"
        onClick={(event) => {
          event.preventDefault()
          document.getElementById('workspace')?.focus()
        }}
      >
        {t('app.skipToWorkspace')}
      </a>
      <aside className="sidebar">
        <a
          href="#/menu"
          className="brand"
          aria-label={t('app.home')}
          // The Latin brand keeps its order in Arabic too.
          dir="ltr"
        >
          <span className="brand-mark">
            <i />
            <i />
            <i />
            <i />
          </span>
          mise<span className="brand-dot">.</span>
        </a>
        <p className="sidebar-caption">{t('app.caption')}</p>
        <div className="workspace-selector">
          <span className="restaurant-avatar">M</span>
          <div>
            <strong>{t('app.restaurant')}</strong>
            <small>{t('app.restaurantNote')}</small>
          </div>
          <Icon name="chevron" size={15} />
        </div>
        <p className="nav-label">{t('app.workspace')}</p>
        <nav aria-label={t('app.mainNavigation')}>
          <a
            href="#/menu"
            aria-label={t('nav.menu')}
            aria-current={route === '/menu' ? 'page' : undefined}
          >
            <Icon name="menu" />
            <span>{t('nav.menu')}</span>
          </a>
          <a
            href="#/orders/new"
            aria-label={t('nav.newOrder')}
            aria-current={route === '/orders/new' ? 'page' : undefined}
          >
            <Icon name="order" />
            <span>{t('nav.newOrder')}</span>
            {quantity > 0 && <span className="nav-count">{quantity}</span>}
          </a>
          <a
            href="#/kitchen"
            aria-label={t('nav.kitchen')}
            aria-current={kitchen ? 'page' : undefined}
          >
            <Icon name="kitchen" />
            <span>{t('nav.kitchen')}</span>
            <span className="soon-dot" />
          </a>
          <a
            href="#/bills"
            aria-label={t('nav.bills')}
            aria-current={billsRoute ? 'page' : undefined}
          >
            <Icon name="order" />
            <span>{t('nav.bills')}</span>
          </a>
          <a
            aria-label={t('staff.nav')}
            href="#/staff"
            aria-current={staff ? 'page' : undefined}
          >
            <Icon name="order" />
            <span>{t('staff.nav')}</span>
          </a>
        </nav>
        <div className="sidebar-bottom">
          <div className="slow-note">
            <Icon name="leaf" size={27} />
            <p>
              {t('app.lessFriction')}
              <br />
              <em>{t('app.moreHospitality')}</em>
            </p>
            <span>{t('app.madeForTeam')}</span>
          </div>
          <div className="profile">
            <span className="profile-avatar">DS</span>
            <div>
              <strong>{t('app.staffName')}</strong>
              <small>{t('app.staffNote')}</small>
            </div>
            <span className="profile-status" />
          </div>
        </div>
      </aside>
      <div className="main-shell">
        <header className="topbar">
          <div className="breadcrumb">
            {t('app.workspaceCrumb')} <Icon name="chevron" size={13} />
            <strong>
              {staff
                ? t('staff.nav')
                : billsRoute
                  ? t('nav.bills')
                  : kitchen
                    ? t('nav.kitchen')
                    : route === '/orders/new'
                      ? t('nav.newOrder')
                      : t('nav.menu')}
            </strong>
          </div>
          <div className="topbar-actions">
            <LanguagePicker />
            <div className="preview-pill">
              <span />{' '}
              {disconnectedAt !== null
                ? t('connection.offline')
                : menuError
                  ? t('status.unavailable')
                  : menuLoading
                    ? t('status.connecting')
                    : t('status.connected')}{' '}
              <span className="preview-pill-detail">
                {t('status.synthetic')}
              </span>
            </div>
          </div>
        </header>
        <main id="workspace" tabIndex={-1} className="workspace">
          <div className="page-heading">
            <div>
              <p className="eyebrow">{t('app.eyebrow')}</p>
              <h1>
                {staff
                  ? t('staff.heading')
                  : billsRoute
                    ? t('heading.bills')
                    : !knownRoute
                      ? t('heading.notFound')
                      : kitchen
                        ? t('heading.kitchen')
                        : route === '/orders/new'
                          ? t('heading.newOrder')
                          : t('heading.menu')}
              </h1>
              <p>
                {staff
                  ? t('staff.intro')
                  : billsRoute
                    ? t('heading.billsIntro')
                    : kitchen
                      ? t('kitchenDisplay.intro')
                      : t('heading.serviceIntro')}
              </p>
            </div>
            <div className="heading-stamp">
              <Icon name="leaf" size={25} />
              <span>
                {t('app.madeFor')}
                <br />
                <strong>{t('app.hospitality')}</strong>
              </span>
            </div>
          </div>
          {staff ? (
            <Suspense fallback={<p role="status">{t('app.loading')}</p>}>
              <StaffWorkspace />
            </Suspense>
          ) : billsRoute ? (
            <Suspense fallback={<p role="status">{t('app.loading')}</p>}>
              <BillsWorkspace />
            </Suspense>
          ) : !knownRoute ? (
            <section className="empty-route">
              <h2>{t('notFound.title')}</h2>
              <a href="#/menu" className="primary-button">
                {t('notFound.back')} <Icon name="arrow" />
              </a>
            </section>
          ) : kitchen ? (
            <Suspense fallback={<p role="status">{t('app.loading')}</p>}>
              <KitchenWorkspace />
            </Suspense>
          ) : (
            <div className="service-layout">
              <section className="menu-section" aria-labelledby="menu-heading">
                <OutboxStatus />
                {confirmed && (
                  <div className="order-confirmation" role="status">
                    <strong>
                      {t('order.saved', { number: confirmed.display_number })}
                    </strong>
                    <span>
                      {t('order.savedLines', {
                        count: confirmed.lines.length,
                        total: money(confirmed.total, language),
                      })}
                    </span>
                    <button onClick={() => setConfirmed(null)}>
                      {t('order.dismiss')}
                    </button>
                  </div>
                )}
                <div className="section-heading">
                  <div>
                    <h2 id="menu-heading">
                      {t('menu.title')} <span>{items.length}</span>
                    </h2>
                    <p>{t('menu.intro')}</p>
                  </div>
                  <label className="search-field">
                    <Icon name="search" size={18} />
                    <input
                      type="search"
                      aria-label={t('menu.search')}
                      placeholder={t('menu.searchPlaceholder')}
                      value={query}
                      onChange={(event) => setQuery(event.target.value)}
                    />
                    <span className="search-hint">âŒ•</span>
                  </label>
                </div>
                <div className="categories" aria-label={t('menu.categories')}>
                  {categories.map((entry) => (
                    <button
                      key={entry?.id ?? ''}
                      aria-pressed={category === (entry?.id ?? null)}
                      onClick={() => setCategory(entry?.id ?? null)}
                    >
                      {entry === null && <Icon name="menu" size={15} />}
                      {entry?.name ?? t('menu.allDishes')}
                    </button>
                  ))}
                </div>
                {menuLoading && <p role="status">{t('menu.loading')}</p>}
                {menuError && (
                  <div className="menu-error" role="alert">
                    <p>{menuError}</p>
                    <button
                      onClick={() => {
                        setMenuLoading(true)
                        setMenuError('')
                        setReloadToken((value) => value + 1)
                      }}
                    >
                      {t('menu.retry')}
                    </button>
                  </div>
                )}
                <div className="menu-grid">
                  {filtered.map((item) => {
                    const inCart = quantityOf(lines, item.id)
                    return (
                      <DishCard
                        key={item.id}
                        item={item}
                        action={
                          <button
                            className={
                              'add-button' + (inCart ? ' has-items' : '')
                            }
                            aria-label={t('menu.add', { name: item.name })}
                            disabled={!canAdd(lines, item)}
                            onClick={() => add(item)}
                          >
                            {inCart > 0 && <span>{inCart}</span>}
                            <Icon name="plus" size={18} />
                          </button>
                        }
                      />
                    )
                  })}
                </div>
                {!menuLoading && !menuError && filtered.length === 0 && (
                  <div className="no-results">
                    <Icon name="search" size={30} />
                    <h3>{t('menu.noResults')}</h3>
                    <p>{t('menu.noResultsHint')}</p>
                    <button
                      className="text-link"
                      onClick={() => {
                        setQuery('')
                        setCategory(null)
                      }}
                    >
                      {t('menu.showAll')} <Icon name="arrow" size={16} />
                    </button>
                  </div>
                )}
                <div className="menu-footnote">
                  <Icon name="leaf" size={16} />
                  <span>{t('menu.footnote')}</span>
                </div>
              </section>
              <aside
                id="current-order"
                className="order-panel"
                aria-labelledby="order-title"
              >
                <div className="order-heading">
                  <div>
                    <p className="eyebrow">{t('order.eyebrow')}</p>
                    <h2 id="order-title">
                      {t('order.title')} <span>{quantity}</span>
                    </h2>
                  </div>
                  <span className="draft-tag">{t('order.draft')}</span>
                </div>
                <div className="service-switch" aria-label={t('order.type')}>
                  {(['Dine in', 'Takeaway'] as const).map((name) => (
                    <button
                      key={name}
                      aria-pressed={service === name}
                      onClick={() => setService(name)}
                    >
                      {name === 'Dine in' ? (
                        <Icon name="menu" size={16} />
                      ) : (
                        <Icon name="bag" size={16} />
                      )}
                      {serviceLabel(name)}
                    </button>
                  ))}
                </div>
                <div className="table-row">
                  {service === 'Dine in' ? (
                    <label>
                      {t('order.table')}{' '}
                      <input
                        aria-label={t('order.table')}
                        value={table}
                        maxLength={20}
                        onChange={(event) => setTable(event.target.value)}
                      />
                    </label>
                  ) : (
                    <span>
                      <Icon name="bag" size={16} /> {t('order.takeawayOrder')}
                    </span>
                  )}
                  <span className="small muted">{t('order.demoService')}</span>
                </div>
                {lines.length === 0 ? (
                  <div className="empty-order">
                    <div className="empty-order-art">
                      <Icon name="order" size={39} />
                      <span>+</span>
                    </div>
                    <h3>{t('order.emptyTitle')}</h3>
                    <p>
                      {t('order.emptyLine1')}
                      <br />
                      {t('order.emptyLine2')}
                    </p>
                    <span className="empty-order-arrow">â†–</span>
                  </div>
                ) : (
                  <ul className="cart-lines">
                    {shownLines.map((line) => {
                      const { item, quantity: count } = line
                      const withAllergies = (
                        base: string,
                        allergens: string[],
                      ) =>
                        t('order.lineWithAllergy', {
                          label: base,
                          allergens: formatList(allergens, language),
                        })
                      const label = lineLabel(line, withAllergies)
                      const noteName =
                        shownAllergies(line).length > 0
                          ? withAllergies(item.name, shownAllergies(line))
                          : item.name
                      return (
                        <li key={line.key}>
                          <div className={'cart-art ' + item.accent}>
                            {item.art ? (
                              <FoodArt kind={item.art} />
                            ) : (
                              <Icon name="menu" size={24} />
                            )}
                          </div>
                          <div className="cart-item-details">
                            <h3>{item.name}</h3>
                            <span className="small muted">
                              {t('order.each', {
                                price: money(item.price, language),
                              })}
                            </span>
                            <div className="quantity-control">
                              <button
                                aria-label={t('order.decrease', { label })}
                                onClick={() =>
                                  setLines((previous) =>
                                    changeQuantity(previous, line.key, -1),
                                  )
                                }
                              >
                                <Icon name="minus" size={14} />
                              </button>
                              <span aria-label={t('order.quantity', { label })}>
                                {count}
                              </span>
                              <button
                                aria-label={t('order.increase', { label })}
                                disabled={count >= MAX_QUANTITY}
                                onClick={() =>
                                  setLines((previous) =>
                                    changeQuantity(previous, line.key, 1),
                                  )
                                }
                              >
                                <Icon name="plus" size={14} />
                              </button>
                            </div>
                            <input
                              className="line-note-input"
                              aria-label={t('order.noteFor', {
                                name: noteName,
                              })}
                              placeholder={t('order.notePlaceholder')}
                              maxLength={MAX_NOTES_LENGTH}
                              value={line.notes}
                              onChange={(event) =>
                                setLines((previous) =>
                                  setLineNotes(
                                    previous,
                                    line.key,
                                    event.target.value,
                                  ),
                                )
                              }
                            />
                            <AllergyPicker
                              label={label}
                              selected={line.allergenRequirements}
                              choices={allergenChoices}
                              draft={line.allergyDraft}
                              onToggle={(allergen) =>
                                setLines((previous) =>
                                  toggleAllergenRequirement(
                                    previous,
                                    line.key,
                                    allergen,
                                  ),
                                )
                              }
                              onDraftChange={(draft) =>
                                setLines((previous) =>
                                  setAllergyDraft(previous, line.key, draft),
                                )
                              }
                              onCommitDraft={() =>
                                setLines((previous) =>
                                  commitAllergyDrafts(previous, line.key),
                                )
                              }
                            />
                            {item.modifiers.length > 0 && (
                              <div
                                className="allergy-choices line-modifiers"
                                role="group"
                                aria-label={t('order.modifiersFor', {
                                  label,
                                })}
                              >
                                {item.modifiers.map((modifier) => (
                                  <button
                                    key={modifier.id}
                                    type="button"
                                    aria-pressed={line.modifierIds.includes(
                                      modifier.id,
                                    )}
                                    onClick={() =>
                                      setLines((previous) =>
                                        toggleModifier(
                                          previous,
                                          line.key,
                                          modifier.id,
                                        ),
                                      )
                                    }
                                  >
                                    {modifier.name}
                                  </button>
                                ))}
                              </div>
                            )}
                          </div>
                          <div className="cart-item-end">
                            <strong>
                              {formatCents(
                                cents(item.price.amount) * BigInt(count),
                                currency,
                                language,
                              )}
                            </strong>
                            <button
                              className="remove-button"
                              aria-label={t('order.remove', { label })}
                              onClick={() =>
                                setLines((previous) =>
                                  removeLine(previous, line.key),
                                )
                              }
                            >
                              <Icon name="close" size={15} />
                            </button>
                          </div>
                        </li>
                      )
                    })}
                  </ul>
                )}
                <div className="order-summary">
                  <div>
                    <span>
                      {t('order.items')} <small>({quantity})</small>
                    </span>
                    <span>{draftTotal}</span>
                  </div>
                  <div className="total-row">
                    <strong>{t('order.subtotal')}</strong>
                    <strong>{draftTotal}</strong>
                  </div>
                  <p>{t('order.estimate')}</p>
                  {allergyBlocked > 0 && allergyStuck && (
                    <p
                      className="order-allergy-alert"
                      role="alert"
                      key={allergyBlocked}
                    >
                      {t('order.allergyNotAdded')}
                    </p>
                  )}
                  <button
                    className="primary-button"
                    disabled={lines.length === 0 || !menu || !!menuError}
                    onClick={() => {
                      // A typed allergy is added before review, never dropped.
                      const committed = commitAllergyDrafts(lines)
                      setLines(committed)
                      if (hasAllergyDrafts(committed)) {
                        // It cannot fit: say so here and take the waiter to it.
                        setAllergyBlocked((count) => count + 1)
                        document
                          .querySelector<HTMLInputElement>(
                            'input[data-stuck="true"]',
                          )
                          ?.focus()
                        return
                      }
                      setAllergyBlocked(0)
                      setReviewing(true)
                    }}
                  >
                    {t('order.review')} <Icon name="arrow" size={18} />
                  </button>
                  <span className="order-disclaimer">
                    <Icon name="clock" size={13} /> {t('order.savedOnConfirm')}
                  </span>
                </div>
              </aside>
            </div>
          )}
          <footer className="workspace-footer">
            <span>
              <bdi dir="ltr">
                mise<span className="brand-dot">.</span>
              </bdi>{' '}
              <span>{t('app.footerTagline')}</span>
            </span>
            <span>{t('app.footerNote')}</span>
          </footer>
        </main>
      </div>
      {!staff && !kitchen && knownRoute && quantity > 0 && (
        <button
          className="mobile-order-shortcut"
          onClick={() =>
            document.getElementById('current-order')?.scrollIntoView({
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
          <strong>{draftTotal}</strong>
          <Icon name="arrow" size={18} />
        </button>
      )}
      <p className="sr-only" role="status">
        {announcement}
      </p>
      {reviewing && (
        <ReviewDialog
          lines={shownLines}
          service={service}
          table={table}
          currency={currency}
          submitting={submitting}
          errors={submitError}
          onSubmit={submitOrder}
          onQueue={canQueue ? queueOrder : undefined}
          onClose={() => {
            setReviewing(false)
            setCanQueue(false)
          }}
        />
      )}
    </div>
  )
}
export default App
