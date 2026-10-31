import { StaffWorkspace } from './components/StaffWorkspace'
import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { ApiFailure, getMenu, postOrder } from './api/restaurant'
import type { ApiMenu, ApiOrder } from './api/restaurant'
import { FoodArt } from './components/FoodArt'
import { Icon } from './components/Icon'
import { ReviewDialog } from './components/ReviewDialog'
import {
  addItem,
  canAdd,
  cents,
  changeQuantity,
  formatCents,
  MAX_NOTES_LENGTH,
  MAX_ORDER_LINES,
  MAX_QUANTITY,
  menuItems,
  money,
  orderBody,
  quantityOf,
  removeLine,
  setLineNotes,
  subtotalCents,
} from './domain/menu'
import type { CartLine, MenuItem } from './domain/menu'

const subscribeRoute = (callback: () => void) => {
  window.addEventListener('hashchange', callback)
  return () => window.removeEventListener('hashchange', callback)
}
const getRoute = () => window.location.hash.slice(1) || '/menu'
const UNAVAILABLE_CODES = ['menu_item_unavailable', 'menu_item_not_found']

function lineLabel(line: CartLine): string {
  const notes = line.notes.trim()
  return line.item.name + (notes ? ' (' + notes + ')' : '')
}

function App() {
  const route = useSyncExternalStore(subscribeRoute, getRoute)
  const [menu, setMenu] = useState<ApiMenu | null>(null)
  const [menuError, setMenuError] = useState('')
  const [menuLoading, setMenuLoading] = useState(true)
  const [reloadToken, setReloadToken] = useState(0)
  const [category, setCategory] = useState('All dishes')
  const [query, setQuery] = useState('')
  const [lines, setLines] = useState<CartLine[]>([])
  const [service, setService] = useState<'Dine in' | 'Takeaway'>('Dine in')
  const [table, setTable] = useState('T12')
  const [reviewing, setReviewing] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState<string[]>([])
  const [confirmed, setConfirmed] = useState<ApiOrder | null>(null)
  const attempt = useRef<{ body: string; key: string } | null>(null)
  const [announcement, setAnnouncement] = useState('')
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
            error instanceof Error ? error.message : 'Could not load the menu.',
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
  const knownRoute = ['/menu', '/orders/new', '/kitchen', '/staff'].includes(
    route,
  )
  const quantity = lines.reduce((total, line) => total + line.quantity, 0)
  const items = menu ? menuItems(menu) : []
  const categories = [
    'All dishes',
    ...(menu?.categories.map((c) => c.name) || []),
  ]
  const currency = menu?.currency || 'USD'
  const draftTotal = formatCents(subtotalCents(lines), currency)
  const filtered = items.filter(
    (item) =>
      (category === 'All dishes' || item.category === category) &&
      (item.name + ' ' + item.description)
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  )

  function add(item: MenuItem) {
    if (!canAdd(lines, item)) {
      setAnnouncement(
        !item.available
          ? item.name + ' is not available right now.'
          : lines.length >= MAX_ORDER_LINES
            ? 'An order can have at most ' + MAX_ORDER_LINES + ' lines.'
            : 'Maximum quantity per line is ' + MAX_QUANTITY + '.',
      )
      return
    }
    setConfirmed(null)
    setLines((previous) => addItem(previous, item))
    setAnnouncement(item.name + ' added to your order.')
  }

  async function submitOrder() {
    if (!menu || submitting || lines.length === 0) return
    if (service === 'Dine in' && !table.trim()) {
      setSubmitError(['Enter a table label before placing this dine-in order.'])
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
    try {
      const saved = await postOrder(body, key)
      setConfirmed(saved)
      setReviewing(false)
      setLines([])
      attempt.current = null
      setAnnouncement(`Order ${saved.display_number} saved successfully.`)
    } catch (error) {
      if (
        error instanceof ApiFailure &&
        UNAVAILABLE_CODES.includes(error.code)
      ) {
        // Name each dish the server refused, then refresh the menu; the reload
        // drops dishes that are no longer available from this draft.
        setSubmitError([
          'Part of this order can’t be made right now.',
          ...error.details.map(
            (detail) =>
              (lines[Number(detail.location[2])]?.item.name ?? 'An item') +
              ' is no longer available.',
          ),
          'It has been removed from your order. Review the order and place it again.',
        ])
        setReloadToken((value) => value + 1)
      } else if (error instanceof ApiFailure) {
        setSubmitError([
          error.message,
          ...error.details.map((detail) => detail.message),
        ])
      } else {
        setSubmitError([
          'Could not confirm the order. Check your connection and retry without changing it.',
        ])
      }
    } finally {
      setSubmitting(false)
    }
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
        Skip to workspace
      </a>
      <aside className="sidebar">
        <a href="#/menu" className="brand" aria-label="Mise home">
          <span className="brand-mark">
            <i />
            <i />
            <i />
            <i />
          </span>
          mise<span className="brand-dot">.</span>
        </a>
        <p className="sidebar-caption">A LITTLE MORE IN SYNC.</p>
        <div className="workspace-selector">
          <span className="restaurant-avatar">M</span>
          <div>
            <strong>Demo Restaurant</strong>
            <small>Synthetic development data</small>
          </div>
          <Icon name="chevron" size={15} />
        </div>
        <p className="nav-label">WORKSPACE</p>
        <nav aria-label="Main navigation">
          <a
            href="#/menu"
            aria-label="Menu"
            aria-current={route === '/menu' ? 'page' : undefined}
          >
            <Icon name="menu" />
            <span>Menu</span>
          </a>
          <a
            href="#/orders/new"
            aria-label="New order"
            aria-current={route === '/orders/new' ? 'page' : undefined}
          >
            <Icon name="order" />
            <span>New order</span>
            {quantity > 0 && <span className="nav-count">{quantity}</span>}
          </a>
          <a
            href="#/kitchen"
            aria-label="Kitchen"
            aria-current={kitchen ? 'page' : undefined}
          >
            <Icon name="kitchen" />
            <span>Kitchen</span>
            <span className="soon-dot" />
          </a>
          <a href="#/staff" aria-current={staff ? 'page' : undefined}>
            <Icon name="order" />
            <span>Staff access</span>
          </a>
        </nav>
        <div className="sidebar-bottom">
          <div className="slow-note">
            <Icon name="leaf" size={27} />
            <p>
              Less friction.
              <br />
              <em>More hospitality.</em>
            </p>
            <span>Thoughtfully made for your team.</span>
          </div>
          <div className="profile">
            <span className="profile-avatar">DS</span>
            <div>
              <strong>Demo staff</strong>
              <small>Development workspace</small>
            </div>
            <span className="profile-status" />
          </div>
        </div>
      </aside>
      <div className="main-shell">
        <header className="topbar">
          <div className="breadcrumb">
            Workspace <Icon name="chevron" size={13} />
            <strong>
              {staff
                ? 'Staff access'
                : kitchen
                  ? 'Kitchen'
                  : route === '/orders/new'
                    ? 'New order'
                    : 'Menu'}
            </strong>
          </div>
          <div className="preview-pill">
            <span />{' '}
            {menuError
              ? 'Menu unavailable'
              : menuLoading
                ? 'Connecting…'
                : 'Connected demo'}{' '}
            <span className="preview-pill-detail">· Synthetic data</span>
          </div>
        </header>
        <main id="workspace" tabIndex={-1} className="workspace">
          <div className="page-heading">
            <div>
              <p className="eyebrow">THE SERVICE WORKSPACE</p>
              <h1>
                {staff
                  ? 'Staff access.'
                  : !knownRoute
                    ? 'A little off the menu.'
                    : kitchen
                      ? 'A calmer kitchen.'
                      : route === '/orders/new'
                        ? 'Something good starts here.'
                        : 'Good food. Great service.'}
              </h1>
              <p>
                {staff
                  ? 'Manage who can do what in your restaurant.'
                  : kitchen
                    ? 'A dedicated space for every station. Coming next.'
                    : 'Choose from the seeded menu and place an order in the development database.'}
              </p>
            </div>
            <div className="heading-stamp">
              <Icon name="leaf" size={25} />
              <span>
                Made for
                <br />
                <strong>hospitality.</strong>
              </span>
            </div>
          </div>
          {staff ? (
            <StaffWorkspace />
          ) : !knownRoute ? (
            <section className="empty-route">
              <h2>We couldn’t find that page.</h2>
              <a href="#/menu" className="primary-button">
                Back to the menu <Icon name="arrow" />
              </a>
            </section>
          ) : kitchen ? (
            <section className="kitchen-placeholder">
              <div className="kitchen-icon">
                <Icon name="kitchen" size={52} />
              </div>
              <p className="eyebrow">THE NEXT COURSE</p>
              <h2>Your kitchen, in sync.</h2>
              <p>
                Clear tickets. The right station. One focused view.
                <br />
                This space is reserved for the kitchen workflow.
              </p>
              <div
                className="station-preview"
                aria-label="Planned kitchen stations"
              >
                <span>Cold kitchen</span>
                <span>Hot kitchen</span>
                <span>Bar</span>
              </div>
              <p className="small muted">
                Kitchen tickets and live dispatch are not connected in this
                preview.
              </p>
              <a href="#/menu" className="text-link">
                Explore the menu <Icon name="arrow" size={17} />
              </a>
            </section>
          ) : (
            <div className="service-layout">
              <section className="menu-section" aria-labelledby="menu-heading">
                {confirmed && (
                  <div className="order-confirmation" role="status">
                    <strong>Order #{confirmed.display_number} saved</strong>
                    <span>
                      {confirmed.lines.length} line(s) ·{' '}
                      {money(confirmed.total)} · stored in the demo database
                    </span>
                    <button onClick={() => setConfirmed(null)}>Dismiss</button>
                  </div>
                )}
                <div className="section-heading">
                  <div>
                    <h2 id="menu-heading">
                      The menu <span>{items.length}</span>
                    </h2>
                    <p>Fresh picks from the seeded restaurant.</p>
                  </div>
                  <label className="search-field">
                    <Icon name="search" size={18} />
                    <input
                      type="search"
                      aria-label="Search menu"
                      placeholder="Find a dish…"
                      value={query}
                      onChange={(event) => setQuery(event.target.value)}
                    />
                    <span className="search-hint">⌕</span>
                  </label>
                </div>
                <div className="categories" aria-label="Menu categories">
                  {categories.map((name) => (
                    <button
                      key={name}
                      aria-pressed={category === name}
                      onClick={() => setCategory(name)}
                    >
                      {name === 'All dishes' && <Icon name="menu" size={15} />}
                      {name}
                    </button>
                  ))}
                </div>
                {menuLoading && <p role="status">Loading the seeded menu…</p>}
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
                      Retry menu
                    </button>
                  </div>
                )}
                <div className="menu-grid">
                  {filtered.map((item) => {
                    const inCart = quantityOf(lines, item.id)
                    return (
                      <article
                        key={item.id}
                        className={
                          'menu-card' + (!item.available ? ' unavailable' : '')
                        }
                      >
                        <div className={'dish-art ' + item.accent}>
                          {item.art ? (
                            <FoodArt kind={item.art} />
                          ) : (
                            <Icon name="menu" size={38} />
                          )}
                          {!item.available && (
                            <span className="sold-out">Sold out</span>
                          )}
                        </div>
                        <div className="dish-content">
                          <span className="dish-category">{item.category}</span>
                          <h3>{item.name}</h3>
                          <p>{item.description}</p>
                          <span className="allergen-line">
                            {item.allergens.length
                              ? 'Contains: ' + item.allergens.join(', ')
                              : 'No allergens listed in demo'}
                          </span>
                          <div className="dish-footer">
                            <strong>{money(item.price)}</strong>
                            <button
                              className={
                                'add-button' + (inCart ? ' has-items' : '')
                              }
                              aria-label={'Add ' + item.name}
                              disabled={!canAdd(lines, item)}
                              onClick={() => add(item)}
                            >
                              {inCart > 0 && <span>{inCart}</span>}
                              <Icon name="plus" size={18} />
                            </button>
                          </div>
                        </div>
                      </article>
                    )
                  })}
                </div>
                {!menuLoading && !menuError && filtered.length === 0 && (
                  <div className="no-results">
                    <Icon name="search" size={30} />
                    <h3>No dishes found</h3>
                    <p>Try a different name or category.</p>
                    <button
                      className="text-link"
                      onClick={() => {
                        setQuery('')
                        setCategory('All dishes')
                      }}
                    >
                      Show all dishes <Icon name="arrow" size={16} />
                    </button>
                  </div>
                )}
                <div className="menu-footnote">
                  <Icon name="leaf" size={16} />
                  <span>
                    Synthetic menu and illustrative allergen labels. Confirm
                    ingredients with the restaurant before serving.
                  </span>
                </div>
              </section>
              <aside
                id="current-order"
                className="order-panel"
                aria-labelledby="order-title"
              >
                <div className="order-heading">
                  <div>
                    <p className="eyebrow">LET’S MAKE IT A GOOD ONE</p>
                    <h2 id="order-title">
                      Current order <span>{quantity}</span>
                    </h2>
                  </div>
                  <span className="draft-tag">Draft</span>
                </div>
                <div className="service-switch" aria-label="Order type">
                  {['Dine in', 'Takeaway'].map((name) => (
                    <button
                      key={name}
                      aria-pressed={service === name}
                      onClick={() => setService(name as 'Dine in' | 'Takeaway')}
                    >
                      {name === 'Dine in' ? (
                        <Icon name="menu" size={16} />
                      ) : (
                        <Icon name="bag" size={16} />
                      )}
                      {name}
                    </button>
                  ))}
                </div>
                <div className="table-row">
                  {service === 'Dine in' ? (
                    <label>
                      Table{' '}
                      <input
                        aria-label="Table"
                        value={table}
                        maxLength={20}
                        onChange={(event) => setTable(event.target.value)}
                      />
                    </label>
                  ) : (
                    <span>
                      <Icon name="bag" size={16} /> Takeaway order
                    </span>
                  )}
                  <span className="small muted">Demo service</span>
                </div>
                {lines.length === 0 ? (
                  <div className="empty-order">
                    <div className="empty-order-art">
                      <Icon name="order" size={39} />
                      <span>+</span>
                    </div>
                    <h3>A good meal starts here.</h3>
                    <p>
                      Choose something from the menu.
                      <br />
                      We’ll keep the details together.
                    </p>
                    <span className="empty-order-arrow">↖</span>
                  </div>
                ) : (
                  <ul className="cart-lines">
                    {lines.map((line) => {
                      const { item, quantity: count } = line
                      const label = lineLabel(line)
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
                              {money(item.price)} each
                            </span>
                            <div className="quantity-control">
                              <button
                                aria-label={'Decrease ' + label}
                                onClick={() =>
                                  setLines((previous) =>
                                    changeQuantity(previous, line.key, -1),
                                  )
                                }
                              >
                                <Icon name="minus" size={14} />
                              </button>
                              <span aria-label={label + ' quantity'}>
                                {count}
                              </span>
                              <button
                                aria-label={'Increase ' + label}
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
                              aria-label={'Kitchen note for ' + item.name}
                              placeholder="Kitchen note for this line (optional)"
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
                          </div>
                          <div className="cart-item-end">
                            <strong>
                              {formatCents(
                                cents(item.price.amount) * BigInt(count),
                                currency,
                              )}
                            </strong>
                            <button
                              className="remove-button"
                              aria-label={'Remove ' + label}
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
                      Items <small>({quantity})</small>
                    </span>
                    <span>{draftTotal}</span>
                  </div>
                  <div className="total-row">
                    <strong>Subtotal</strong>
                    <strong>{draftTotal}</strong>
                  </div>
                  <p>
                    Estimated from current menu · Server confirms final total
                  </p>
                  <button
                    className="primary-button"
                    disabled={lines.length === 0 || !menu || !!menuError}
                    onClick={() => setReviewing(true)}
                  >
                    Review order <Icon name="arrow" size={18} />
                  </button>
                  <span className="order-disclaimer">
                    <Icon name="clock" size={13} /> Orders are saved only when
                    you confirm in the next step.
                  </span>
                </div>
              </aside>
            </div>
          )}
          <footer className="workspace-footer">
            <span>
              mise<span className="brand-dot">.</span>{' '}
              <span>SPACE TO SERVE BETTER.</span>
            </span>
            <span>Crafted with care. Built for your rhythm.</span>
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
          <span>View order · {quantity} items</span>
          <strong>{draftTotal}</strong>
          <Icon name="arrow" size={18} />
        </button>
      )}
      <p className="sr-only" role="status">
        {announcement}
      </p>
      {reviewing && (
        <ReviewDialog
          lines={lines}
          service={service}
          table={table}
          currency={currency}
          submitting={submitting}
          errors={submitError}
          onSubmit={submitOrder}
          onClose={() => setReviewing(false)}
        />
      )}
    </div>
  )
}
export default App
