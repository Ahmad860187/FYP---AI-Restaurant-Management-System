import { useState, useSyncExternalStore } from 'react'
import { FoodArt } from './components/FoodArt'
import { Icon } from './components/Icon'
import { ReviewDialog } from './components/ReviewDialog'
import { sampleMenu } from './data/sampleMenu'
import {
  addItem,
  changeQuantity,
  MAX_QUANTITY,
  money,
  subtotalCents,
} from './domain/menu'
import type { CartLine, Category, MenuItem } from './domain/menu'

const categories: ('All dishes' | Category)[] = [
  'All dishes',
  'Mezze',
  'Mains',
  'Sides',
  'Drinks',
  'Dessert',
]
const subscribeRoute = (callback: () => void) => {
  window.addEventListener('hashchange', callback)
  return () => window.removeEventListener('hashchange', callback)
}
const getRoute = () => window.location.hash.slice(1) || '/menu'

function App() {
  const route = useSyncExternalStore(subscribeRoute, getRoute)
  const [category, setCategory] =
    useState<(typeof categories)[number]>('All dishes')
  const [query, setQuery] = useState('')
  const [lines, setLines] = useState<CartLine[]>([])
  const [service, setService] = useState('Dine in')
  const [table, setTable] = useState('04')
  const [note, setNote] = useState('')
  const [reviewing, setReviewing] = useState(false)
  const [announcement, setAnnouncement] = useState('')
  const kitchen = route === '/kitchen'
  const knownRoute = ['/menu', '/orders/new', '/kitchen'].includes(route)
  const quantity = lines.reduce((total, line) => total + line.quantity, 0)
  const filtered = sampleMenu.filter(
    (item) =>
      (category === 'All dishes' || item.category === category) &&
      (item.name + ' ' + item.description)
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  )

  function add(item: MenuItem) {
    if (!item.available) return
    const current =
      lines.find((line) => line.item.id === item.id)?.quantity ?? 0
    setLines((previous) => addItem(previous, item))
    setAnnouncement(
      current >= MAX_QUANTITY
        ? 'Maximum quantity is ' + MAX_QUANTITY + '.'
        : item.name + ' added to your order.',
    )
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
            <strong>Maison & Olive</strong>
            <small>Sample restaurant</small>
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
            <span className="profile-avatar">AK</span>
            <div>
              <strong>Ahmad</strong>
              <small>Design workspace</small>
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
              {kitchen
                ? 'Kitchen'
                : route === '/orders/new'
                  ? 'New order'
                  : 'Menu'}
            </strong>
          </div>
          <div className="preview-pill">
            <span /> Design preview{' '}
            <span className="preview-pill-detail">· Sample data</span>
          </div>
        </header>
        <main id="workspace" tabIndex={-1} className="workspace">
          <div className="page-heading">
            <div>
              <p className="eyebrow">THE SERVICE WORKSPACE</p>
              <h1>
                {!knownRoute
                  ? 'A little off the menu.'
                  : kitchen
                    ? 'A calmer kitchen.'
                    : route === '/orders/new'
                      ? 'Something good starts here.'
                      : 'Good food. Great service.'}
              </h1>
              <p>
                {kitchen
                  ? 'A dedicated space for every station. Coming next.'
                  : 'A thoughtful menu, a smooth order, a little more time for your guests.'}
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
          {!knownRoute ? (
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
                <div className="section-heading">
                  <div>
                    <h2 id="menu-heading">
                      The menu <span>{sampleMenu.length}</span>
                    </h2>
                    <p>Fresh picks. Familiar favorites.</p>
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
                <div className="menu-grid">
                  {filtered.map((item) => {
                    const inCart =
                      lines.find((line) => line.item.id === item.id)
                        ?.quantity ?? 0
                    return (
                      <article
                        key={item.id}
                        className={
                          'menu-card' + (!item.available ? ' unavailable' : '')
                        }
                      >
                        <div className={'dish-art ' + item.accent}>
                          <FoodArt kind={item.art} />
                          {item.badge && (
                            <span className="dish-badge">{item.badge}</span>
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
                              : 'No allergens listed in sample'}
                          </span>
                          <div className="dish-footer">
                            <strong>{money(item.priceCents)}</strong>
                            <button
                              className={
                                'add-button' + (inCart ? ' has-items' : '')
                              }
                              aria-label={'Add ' + item.name}
                              disabled={
                                !item.available || inCart >= MAX_QUANTITY
                              }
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
                {filtered.length === 0 && (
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
                    Illustrative menu and allergen labels. Confirm ingredients
                    with the restaurant.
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
                      onClick={() => setService(name)}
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
                      <select
                        aria-label="Table"
                        value={table}
                        onChange={(event) => setTable(event.target.value)}
                      >
                        {['01', '02', '03', '04', '05', '06', '07', '08'].map(
                          (number) => (
                            <option key={number} value={number}>
                              Table {number}
                            </option>
                          ),
                        )}
                      </select>
                    </label>
                  ) : (
                    <span>
                      <Icon name="bag" size={16} /> Takeaway order
                    </span>
                  )}
                  <span className="small muted">Sample service</span>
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
                    {lines.map(({ item, quantity: count }) => (
                      <li key={item.id}>
                        <div className={'cart-art ' + item.accent}>
                          <FoodArt kind={item.art} />
                        </div>
                        <div className="cart-item-details">
                          <h3>{item.name}</h3>
                          <span className="small muted">
                            {money(item.priceCents)} each
                          </span>
                          <div className="quantity-control">
                            <button
                              aria-label={'Decrease ' + item.name}
                              onClick={() =>
                                setLines((previous) =>
                                  changeQuantity(previous, item.id, -1),
                                )
                              }
                            >
                              <Icon name="minus" size={14} />
                            </button>
                            <span aria-label={item.name + ' quantity'}>
                              {count}
                            </span>
                            <button
                              aria-label={'Increase ' + item.name}
                              disabled={count >= MAX_QUANTITY}
                              onClick={() =>
                                setLines((previous) =>
                                  changeQuantity(previous, item.id, 1),
                                )
                              }
                            >
                              <Icon name="plus" size={14} />
                            </button>
                          </div>
                        </div>
                        <div className="cart-item-end">
                          <strong>{money(item.priceCents * count)}</strong>
                          <button
                            className="remove-button"
                            aria-label={'Remove ' + item.name}
                            onClick={() =>
                              setLines((previous) =>
                                previous.filter(
                                  (line) => line.item.id !== item.id,
                                ),
                              )
                            }
                          >
                            <Icon name="close" size={15} />
                          </button>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
                <label className="order-note">
                  <span>
                    Order note <small>Optional</small>
                  </span>
                  <textarea
                    value={note}
                    onChange={(event) => setNote(event.target.value)}
                    maxLength={300}
                    placeholder="Anything the team should know?"
                    rows={2}
                  />
                </label>
                <div className="order-summary">
                  <div>
                    <span>
                      Items <small>({quantity})</small>
                    </span>
                    <span>{money(subtotalCents(lines))}</span>
                  </div>
                  <div className="total-row">
                    <strong>Subtotal</strong>
                    <strong>
                      {money(subtotalCents(lines))} <small>USD</small>
                    </strong>
                  </div>
                  <p>Sample prices · Taxes and charges not configured</p>
                  <button
                    className="primary-button"
                    disabled={lines.length === 0}
                    onClick={() => setReviewing(true)}
                  >
                    Review order <Icon name="arrow" size={18} />
                  </button>
                  <span className="order-disclaimer">
                    <Icon name="clock" size={13} /> Draft stays in this tab
                    until refresh.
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
      {!kitchen && knownRoute && quantity > 0 && (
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
          <strong>{money(subtotalCents(lines))}</strong>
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
          note={note}
          onClose={() => setReviewing(false)}
        />
      )}
    </div>
  )
}
export default App
