import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { connectionFetch, requireConnection } from '../connectivity'
import i18next from '../i18n'
import { Root } from '../Root'

// Synthetic menu: hummus has modifiers, the pistachio cloud is sold out.
const restaurantId = 'c8fc168c-b516-5055-8a32-7ab06d0332f6'
const hummusId = '2f12f8e7-2abf-5d2e-94e3-0acc4706e513'
const menu = {
  restaurant_id: restaurantId,
  currency: 'USD',
  categories: [{ id: 'mezze-id', name: 'Mezze', sort_order: 0 }],
  items: [
    {
      id: hummusId,
      category_id: 'mezze-id',
      sort_order: 0,
      name: 'Hummus & warm pita',
      description: 'Chickpeas',
      price: { amount: '6.50', currency: 'USD' },
      available: true,
      allergens: ['Sesame'],
      translations: { ar: { name: 'حمص مع خبز دافئ', description: null } },
      modifiers: [{ id: 'no-tahini', name: 'No tahini' }],
    },
    {
      id: 'pistachio-id',
      category_id: 'mezze-id',
      sort_order: 1,
      name: 'Pistachio cloud',
      description: null,
      price: { amount: '7.50', currency: 'USD' },
      available: false,
      allergens: ['Tree nuts'],
    },
  ],
}
// The server prices the order; the phone never sends a price.
const savedOrder = {
  id: 'order-42',
  restaurant_id: restaurantId,
  display_number: '42',
  channel: 'dine_in',
  table_label: 'T7',
  lines: [
    {
      id: 'line-1',
      menu_item_id: hummusId,
      name: 'Hummus & warm pita',
      quantity: 2,
      notes: null,
      allergen_requirements: ['Tree nuts'],
      modifiers: [{ id: 'no-tahini', name: 'No tahini' }],
      unit_price: { amount: '6.50', currency: 'USD' },
      line_total: { amount: '13.00', currency: 'USD' },
      status: 'queued',
    },
  ],
  total: { amount: '13.00', currency: 'USD' },
  created_at: '2026-11-21T12:00:00Z',
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
let fetchMock: ReturnType<typeof vi.fn>
let keys = 0
const posts = () =>
  fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST')

beforeEach(() => {
  window.location.hash = '/table/T7'
  fetchMock = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) =>
    init?.method === 'POST' ? json(savedOrder, 201) : json(menu),
  )
  vi.stubGlobal('fetch', fetchMock)
  keys = 0
  vi.stubGlobal('crypto', {
    randomUUID: () => `0f1e2d3c-4b5a-4978-8123-12345678900${++keys}`,
  })
  HTMLDialogElement.prototype.showModal = vi.fn(function (
    this: HTMLDialogElement,
  ) {
    this.setAttribute('open', '')
  })
  HTMLDialogElement.prototype.close = vi.fn(function (this: HTMLDialogElement) {
    this.removeAttribute('open')
  })
})
afterEach(async () => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  window.location.hash = ''
  window.localStorage.clear()
  await i18next.changeLanguage('en')
})

async function addHummus(times = 1) {
  const add = await screen.findByRole('button', {
    name: 'Add Hummus & warm pita',
  })
  for (let i = 0; i < times; i++) fireEvent.click(add)
  return within(await screen.findByRole('region', { name: /Your order/ }))
}

describe('guest ordering from the table QR menu (SCRUM-55)', () => {
  it('refreshes the reviewed total when the server rejects an outdated price', async () => {
    let changed = false
    const raisedMenu = {
      ...menu,
      items: menu.items.map((item) =>
        item.id === hummusId
          ? { ...item, price: { amount: '8.25', currency: 'USD' } }
          : item,
      ),
    }
    fetchMock.mockImplementation(
      async (_input: RequestInfo | URL, init?: RequestInit) => {
        if (init?.method !== 'POST') return json(changed ? raisedMenu : menu)
        if (!changed) {
          changed = true
          return json(
            { code: 'order_price_changed', message: 'Prices changed.' },
            409,
          )
        }
        return json(
          { ...savedOrder, total: { amount: '16.50', currency: 'USD' } },
          201,
        )
      },
    )
    render(<Root />)
    const order = await addHummus(2)
    fireEvent.click(order.getByRole('button', { name: 'Review order' }))
    const dialog = within(screen.getByRole('dialog'))
    fireEvent.click(dialog.getByRole('button', { name: 'Send order' }))
    expect(await dialog.findByText(/Review the updated total/)).toBeVisible()
    await waitFor(() =>
      expect(screen.getByRole('dialog')).toHaveTextContent('USD 16.50'),
    )
    fireEvent.click(dialog.getByRole('button', { name: 'Send order' }))
    expect(
      await screen.findByText('Order #42 sent to the kitchen'),
    ).toBeVisible()
    const [[, first], [, second]] = posts()
    expect(JSON.parse(first.body).expected_total.amount).toBe('13.00')
    expect(JSON.parse(second.body).expected_total.amount).toBe('16.50')
    expect(second.headers['Idempotency-Key']).not.toBe(
      first.headers['Idempotency-Key'],
    )
  })

  it('sends a dine-in order for the table with modifiers and an allergy, priced by the server', async () => {
    render(<Root />)
    expect(
      await screen.findByText(/send it to the kitchen/),
    ).toBeInTheDocument()
    // Sold-out dishes cannot be added.
    expect(screen.queryByRole('button', { name: 'Add Pistachio cloud' })).toBe(
      null,
    )
    const order = await addHummus(2)
    expect(
      order.getByLabelText('Hummus & warm pita quantity'),
    ).toHaveTextContent('2')
    // Guests choose modifiers; free-text kitchen notes stay with staff.
    expect(order.queryByPlaceholderText(/Kitchen note/)).toBeNull()
    fireEvent.click(order.getByRole('button', { name: 'No tahini' }))
    fireEvent.click(order.getByRole('button', { name: 'Guest allergy' }))
    fireEvent.click(order.getByRole('button', { name: 'Tree nuts' }))
    expect(
      screen.getByRole('button', { name: /View order · 2 items/ }),
    ).toHaveTextContent('USD 13.00')

    fireEvent.click(order.getByRole('button', { name: 'Review order' }))
    const dialog = within(screen.getByRole('dialog'))
    expect(dialog.getByText('Dine in · Table T7')).toBeInTheDocument()
    expect(dialog.getByText('Changes: No tahini')).toBeInTheDocument()
    expect(dialog.getByText('Allergy: Tree nuts')).toBeInTheDocument()
    fireEvent.click(dialog.getByRole('button', { name: 'Send order' }))

    const confirmation = (
      await screen.findByText('Order #42 sent to the kitchen')
    ).closest('[role="status"]')
    expect(confirmation).toHaveTextContent('Order #42 sent to the kitchen')
    expect(confirmation).toHaveTextContent('2 items · USD 13.00')
    expect(confirmation).toHaveTextContent('served at table T7')
    await waitFor(() => expect(confirmation).toHaveFocus())
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(order.getByText('Tap + on a dish to add it here.')).toBeVisible()
    const [[url, request]] = posts()
    expect(String(url)).toBe(`/api/v1/restaurants/${restaurantId}/orders`)
    expect(request.headers['Idempotency-Key']).toBe(
      '0f1e2d3c-4b5a-4978-8123-123456789001',
    )
    // The quote records what the guest reviewed. The server sets every actual price.
    expect(JSON.parse(request.body)).toEqual({
      channel: 'dine_in',
      table_label: 'T7',
      expected_total: { amount: '13.00', currency: 'USD' },
      lines: [
        {
          menu_item_id: hummusId,
          quantity: 2,
          allergen_requirements: ['Tree nuts'],
          modifier_ids: ['no-tahini'],
        },
      ],
    })
  })

  it('sends a retry after a lost answer with the same key, so the kitchen gets it once', async () => {
    let attempts = 0
    fetchMock.mockImplementation(
      async (_input: RequestInfo | URL, init?: RequestInit) => {
        if (init?.method !== 'POST') return json(menu)
        if (++attempts === 1) throw new TypeError('Connection lost')
        return json(savedOrder, 200)
      },
    )
    render(<Root />)
    const order = await addHummus()
    fireEvent.click(order.getByRole('button', { name: 'Review order' }))
    fireEvent.click(screen.getByRole('button', { name: 'Send order' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Tap Send order again: the kitchen will not get it twice.',
    )
    // The connection comes back; the guest taps Send order again.
    await act(async () => {
      await connectionFetch('/api/test')
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send order' }))
    expect(
      await screen.findByText('Order #42 sent to the kitchen'),
    ).toBeInTheDocument()
    const [first, second] = posts()
    expect(first[1].headers['Idempotency-Key']).toBe(
      second[1].headers['Idempotency-Key'],
    )
    expect(first[1].body).toBe(second[1].body)
    expect(keys).toBe(1)
  })

  it('after a lost answer, an offline tap warns against reordering and the retry keeps the key', async () => {
    let attempts = 0
    fetchMock.mockImplementation(
      async (_input: RequestInfo | URL, init?: RequestInit) => {
        if (init?.method !== 'POST') return json(menu)
        if (++attempts === 1) throw new TypeError('Connection lost')
        return json(savedOrder, 200)
      },
    )
    render(<Root />)
    const order = await addHummus()
    fireEvent.click(order.getByRole('button', { name: 'Review order' }))
    fireEvent.click(screen.getByRole('button', { name: 'Send order' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'We could not confirm your order.',
    )
    // Still offline: nothing is sent, and the guest must not order it via a waiter.
    fireEvent.click(screen.getByRole('button', { name: 'Send order' }))
    await vi.waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent(
        'It may already be in the kitchen, so please do not order it again with your server.',
      ),
    )
    expect(screen.getByRole('alert')).not.toHaveTextContent(
      'To order now, ask your server.',
    )
    expect(posts()).toHaveLength(1)
    await act(async () => {
      await connectionFetch('/api/test')
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send order' }))
    expect(
      await screen.findByText('Order #42 sent to the kitchen'),
    ).toBeInTheDocument()
    const [first, second] = posts()
    expect(second[1].headers['Idempotency-Key']).toBe(
      first[1].headers['Idempotency-Key'],
    )
    expect(keys).toBe(1)
  })

  it('freezes the order after a lost answer and sends exactly that order again', async () => {
    let attempts = 0
    fetchMock.mockImplementation(
      async (_input: RequestInfo | URL, init?: RequestInit) => {
        if (init?.method !== 'POST') return json(menu)
        if (++attempts === 1) throw new TypeError('Connection lost')
        return json(savedOrder, 200)
      },
    )
    render(<Root />)
    const order = await addHummus(2)
    fireEvent.click(order.getByRole('button', { name: 'Review order' }))
    fireEvent.click(screen.getByRole('button', { name: 'Send order' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'We could not confirm your order.',
    )
    // Both banners (in the review and on the page) say not to reorder via staff.
    const banners = screen.getAllByRole('complementary', {
      name: 'Connection status',
    })
    expect(banners).toHaveLength(2)
    for (const banner of banners) {
      expect(banner).toHaveTextContent('It may already be in the kitchen')
      expect(banner).not.toHaveTextContent('To order, ask your server.')
    }
    // No "Continue editing": the order can only be sent again as it was.
    expect(
      screen.queryByRole('button', { name: 'Continue editing' }),
    ).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Close order review' }))
    expect(order.getByText(/editing is paused/)).toBeVisible()
    const increase = order.getByRole('button', {
      name: 'Increase Hummus & warm pita',
    })
    expect(increase).toBeDisabled()
    expect(order.getByRole('button', { name: 'No tahini' })).toBeDisabled()
    expect(order.getByRole('button', { name: 'Guest allergy' })).toBeDisabled()
    expect(
      order.getByRole('button', { name: 'Remove Hummus & warm pita' }),
    ).toBeDisabled()
    expect(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    ).toBeDisabled()
    fireEvent.click(increase)
    expect(
      order.getByLabelText('Hummus & warm pita quantity'),
    ).toHaveTextContent('2')
    const banner = screen.getByRole('complementary', {
      name: 'Connection status',
    })
    expect(banner).toHaveTextContent('It may already be in the kitchen')
    // Back online, the guest sends the same order again: same body, same key.
    await act(async () => {
      await connectionFetch('/api/test')
    })
    fireEvent.click(order.getByRole('button', { name: 'Send order again' }))
    fireEvent.click(screen.getByRole('button', { name: 'Send order' }))
    expect(
      await screen.findByText('Order #42 sent to the kitchen'),
    ).toBeInTheDocument()
    const [first, second] = posts()
    expect(second[1].body).toBe(first[1].body)
    expect(second[1].headers['Idempotency-Key']).toBe(
      first[1].headers['Idempotency-Key'],
    )
    expect(order.getByText('Tap + on a dish to add it here.')).toBeVisible()
    expect(order.queryByText(/editing is paused/)).toBeNull()
    expect(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    ).toBeEnabled()
  })

  it('unfreezes the order when the server refuses the unconfirmed one', async () => {
    let attempts = 0
    fetchMock.mockImplementation(
      async (_input: RequestInfo | URL, init?: RequestInit) => {
        if (init?.method !== 'POST') return json(menu)
        if (++attempts === 1) throw new TypeError('Connection lost')
        return json(
          { code: 'validation_error', message: 'Invalid.', details: [] },
          422,
        )
      },
    )
    render(<Root />)
    const order = await addHummus()
    fireEvent.click(order.getByRole('button', { name: 'Review order' }))
    fireEvent.click(screen.getByRole('button', { name: 'Send order' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'We could not confirm your order.',
    )
    await act(async () => {
      await connectionFetch('/api/test')
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send order' }))
    // A refusal proves nothing was applied, so the guest may edit again.
    await vi.waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent(
        'The restaurant could not accept this order.',
      ),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Continue editing' }))
    expect(order.queryByText(/editing is paused/)).toBeNull()
    expect(
      order.getByRole('button', { name: 'Increase Hummus & warm pita' }),
    ).toBeEnabled()
    expect(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    ).toBeEnabled()
  })

  it('says an order cannot be sent offline, sends nothing and keeps the dishes', async () => {
    render(<Root />)
    const order = await addHummus()
    fireEvent.click(order.getByRole('button', { name: 'Review order' }))
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
    act(() => {
      expect(requireConnection).toThrow()
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send order' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Your order was not sent: there is no connection.',
    )
    expect(screen.getByRole('alert')).toHaveTextContent(
      'To order now, ask your server.',
    )
    // Guest wording in the dialog's banner; no offer to queue on this phone.
    expect(screen.getByRole('dialog')).toHaveTextContent(
      'To order, ask your server.',
    )
    expect(
      screen.queryByRole('button', { name: /Save on this device/ }),
    ).toBeNull()
    expect(posts()).toHaveLength(0)
    fireEvent.click(screen.getByRole('button', { name: 'Continue editing' }))
    expect(
      order.getByLabelText('Hummus & warm pita quantity'),
    ).toHaveTextContent('1')
    // Back online for the next test: a fresh API response clears the outage.
    vi.restoreAllMocks()
    await act(async () => {
      await connectionFetch('/api/test')
    })
  })

  it('names a dish the kitchen can no longer make and drops it after reloading the menu', async () => {
    let menus = 0
    fetchMock.mockImplementation(
      async (_input: RequestInfo | URL, init?: RequestInit) => {
        if (init?.method === 'POST') {
          return json(
            {
              code: 'menu_item_unavailable',
              message: 'One or more menu items are unavailable.',
              details: [
                {
                  location: ['body', 'lines', 0, 'menu_item_id'],
                  code: 'menu_item_unavailable',
                  message: 'Unavailable',
                },
              ],
            },
            422,
          )
        }
        const soldOut = ++menus > 1
        return json({
          ...menu,
          items: menu.items.map((item) =>
            item.id === hummusId && soldOut
              ? { ...item, available: false }
              : item,
          ),
        })
      },
    )
    render(<Root />)
    const order = await addHummus()
    fireEvent.click(order.getByRole('button', { name: 'Review order' }))
    fireEvent.click(screen.getByRole('button', { name: 'Send order' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Hummus & warm pita is no longer available.',
    )
    await vi.waitFor(() => expect(menus).toBe(2))
    await vi.waitFor(() =>
      expect(order.getByText('Tap + on a dish to add it here.')).toBeVisible(),
    )
    // Nothing is left to send: the review closes and the reason stays in view.
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(order.getByRole('alert')).toHaveTextContent(
      'Hummus & warm pita is no longer available.',
    )
  })

  it('starts afresh when the link changes to another table', async () => {
    render(<Root />)
    const order = await addHummus(2)
    expect(
      order.getByLabelText('Hummus & warm pita quantity'),
    ).toHaveTextContent('2')
    await act(async () => {
      window.location.hash = '/table/T8'
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
    expect(await screen.findByText('Table T8')).toBeInTheDocument()
    const fresh = within(
      await screen.findByRole('region', { name: /Your order/ }),
    )
    expect(fresh.getByText('Tap + on a dish to add it here.')).toBeVisible()
    expect(screen.queryByRole('button', { name: /View order/ })).toBeNull()
  })

  it('orders in Arabic, right to left, with dish names in Arabic', async () => {
    await i18next.changeLanguage('ar')
    render(<Root />)
    expect(document.documentElement).toHaveAttribute('dir', 'rtl')
    fireEvent.click(
      await screen.findByRole('button', { name: 'أضف حمص مع خبز دافئ' }),
    )
    const order = within(await screen.findByRole('region', { name: /طلبك/ }))
    expect(
      order.getByRole('heading', { name: 'حمص مع خبز دافئ' }),
    ).toBeVisible()
    fireEvent.click(order.getByRole('button', { name: 'مراجعة الطلب' }))
    fireEvent.click(screen.getByRole('button', { name: 'أرسل الطلب' }))
    expect(
      await screen.findByText('تم إرسال الطلب #42 إلى المطبخ'),
    ).toBeInTheDocument()
    expect(JSON.parse(posts()[0][1].body).lines).toEqual([
      { menu_item_id: hummusId, quantity: 1 },
    ])
  })

  it.each([
    [2, 'صنفان'],
    [3, '3 أصناف'],
    [11, '11 صنفاً'],
  ])(
    'confirms %i portions in Arabic with the item count only',
    async (portions, count) => {
      fetchMock.mockImplementation(
        async (_input: RequestInfo | URL, init?: RequestInit) =>
          init?.method === 'POST'
            ? json(
                {
                  ...savedOrder,
                  lines: [{ ...savedOrder.lines[0], quantity: portions }],
                },
                201,
              )
            : json(menu),
      )
      await i18next.changeLanguage('ar')
      render(<Root />)
      fireEvent.click(
        await screen.findByRole('button', { name: 'أضف حمص مع خبز دافئ' }),
      )
      const order = within(await screen.findByRole('region', { name: /طلبك/ }))
      fireEvent.click(order.getByRole('button', { name: 'مراجعة الطلب' }))
      fireEvent.click(screen.getByRole('button', { name: 'أرسل الطلب' }))
      const confirmation = (
        await screen.findByText('تم إرسال الطلب #42 إلى المطبخ')
      ).closest('[role="status"]')
      expect(confirmation).toHaveTextContent(count)
      expect(confirmation).not.toHaveTextContent('قاعدة')
      expect(confirmation).not.toHaveTextContent('أسطر')
    },
  )

  it('offers no ordering when the link names no table', async () => {
    window.location.hash = '/table/'
    render(<Root />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    expect(
      screen.getByText('Browse today’s dishes. To order, ask your server.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Add / })).toBeNull()
    expect(screen.queryByRole('region', { name: /Your order/ })).toBeNull()
  })
})
