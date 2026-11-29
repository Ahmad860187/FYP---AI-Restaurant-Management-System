import {
  cleanup,
  act,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { readOutbox } from './offline/outbox'
import i18next from './i18n'
import { connectionFetch, requireConnection } from './connectivity'

// Ordering tests mock only menu/order HTTP; session behavior has its own suite.
vi.mock('./components/SidebarAccount', () => ({ SidebarAccount: () => null }))

const restaurantId = 'c8fc168c-b516-5055-8a32-7ab06d0332f6'
const hummusId = '2f12f8e7-2abf-5d2e-94e3-0acc4706e513'
const mezzeId = '962ccc88-39cb-52ff-957f-983fefa5fc35'
const drinksId = 'd5839fbc-c8e6-5f6c-bf01-91a386302149'
const dessertId = '83f6adf4-a554-58dd-a627-18642b6459f0'
const menu = {
  restaurant_id: restaurantId,
  currency: 'USD',
  categories: [
    {
      id: mezzeId,
      name: 'Mezze',
      sort_order: 1,
      translations: { ar: { name: 'مازة' }, fr: { name: 'Mezzés' } },
    },
    { id: drinksId, name: 'Drinks', sort_order: 2 },
    { id: dessertId, name: 'Dessert', sort_order: 3 },
  ],
  items: [
    {
      id: hummusId,
      category_id: mezzeId,
      sort_order: 1,
      name: 'Hummus & warm pita',
      description: 'Chickpeas',
      price: { amount: '6.50', currency: 'USD' },
      available: true,
      allergens: ['Sesame'],
      modifiers: [
        { id: 'no-tahini', name: 'No tahini' },
        { id: 'extra-pita', name: 'Extra pita' },
      ],
    },
    {
      id: 'da68c33b-b435-5b0b-a393-dc8886450da6',
      category_id: mezzeId,
      sort_order: 2,
      name: 'Grilled halloumi',
      description: 'Cheese',
      price: { amount: '9.50', currency: 'USD' },
      available: true,
      allergens: ['Milk'],
      // Arabic name only: the original description stays (US-049 AC2).
      translations: { ar: { name: 'حلوم مشوي', description: null } },
    },
    {
      id: '34066293-2d49-5d84-b120-e82d856fe41c',
      category_id: drinksId,
      sort_order: 1,
      name: 'Mint lemonade',
      description: 'Fresh mint',
      price: { amount: '4.50', currency: 'USD' },
      available: true,
      allergens: [],
    },
    {
      id: '2a153128-935a-5dea-aba1-8f86bd20107e',
      category_id: dessertId,
      sort_order: 3,
      name: 'Pistachio cloud',
      description: null,
      price: { amount: '7.50', currency: 'USD' },
      available: false,
      allergens: ['Tree nuts'],
    },
  ],
}
const savedOrder = {
  id: 'order-1',
  restaurant_id: restaurantId,
  display_number: '1',
  channel: 'dine_in',
  table_label: 'T12',
  lines: [
    {
      id: 'line-1',
      menu_item_id: hummusId,
      name: 'Hummus & warm pita',
      quantity: 2,
      notes: null,
      unit_price: { amount: '6.50', currency: 'USD' },
      line_total: { amount: '13.00', currency: 'USD' },
      status: 'queued',
    },
  ],
  total: { amount: '13.00', currency: 'USD' },
  created_at: '2026-10-19T12:00:00Z',
}

let fetchMock: ReturnType<typeof vi.fn>
beforeEach(() => {
  window.location.hash = '/menu'
  fetchMock = vi.fn(
    async (_input: RequestInfo | URL, init?: RequestInit) =>
      new Response(
        JSON.stringify(init?.method === 'POST' ? savedOrder : menu),
        {
          status: init?.method === 'POST' ? 201 : 200,
          headers: { 'Content-Type': 'application/json' },
        },
      ),
  )
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('crypto', {
    randomUUID: () => '0f1e2d3c-4b5a-4978-8123-123456789abc',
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
  vi.unstubAllGlobals()
  window.localStorage.clear()
  await i18next.changeLanguage('en')
})

describe('menu and order workspace', () => {
  it('keeps the draft and explains an offline confirmation without sending an order', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    fireEvent.click(screen.getByRole('button', { name: /review order/i }))
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
    act(() => {
      expect(requireConnection).toThrow()
    })
    fireEvent.click(screen.getByRole('button', { name: 'Place order' }))
    expect(await screen.findByText(/No request was sent/)).toBeVisible()
    expect(screen.getByRole('dialog')).toHaveTextContent('Disconnected for 0 s')
    expect(
      fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST'),
    ).toHaveLength(0)
    expect(screen.getByRole('dialog')).toHaveTextContent('Hummus & warm pita')
    vi.restoreAllMocks()
    // Recovery must not submit automatically; only an explicit second confirmation sends it.
    await act(async () => {
      await connectionFetch('/api/test')
    })
    expect(
      fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST'),
    ).toHaveLength(0)
    fireEvent.click(screen.getByRole('button', { name: 'Place order' }))
    expect(await screen.findByText(/Order #1 saved/)).toBeInTheDocument()
  })

  it('loads the API menu, filters by category and search, and recovers from no results', async () => {
    render(<App />)
    expect(
      await screen.findByRole('heading', { name: 'Mint lemonade' }),
    ).toBeInTheDocument()
    expect(fetchMock.mock.calls[0][0]).toContain(
      `/restaurants/${restaurantId}/menu`,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Drinks' }))
    expect(
      screen.queryByRole('heading', { name: 'Grilled halloumi' }),
    ).not.toBeInTheDocument()
    fireEvent.change(screen.getByRole('searchbox'), {
      target: { value: 'no such dish' },
    })
    expect(screen.getByText('No dishes found')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /show all dishes/i }))
    expect(
      screen.getByRole('heading', { name: 'Grilled halloumi' }),
    ).toBeInTheDocument()
  })

  it('refreshes draft prices when the menu regains focus', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    const [first, ...rest] = menu.items
    fetchMock.mockImplementation(async () =>
      new Response(
        JSON.stringify({
          ...menu,
          items: [
            { ...first, price: { ...first.price, amount: '8.25' } },
            ...rest,
          ],
        }),
      ),
    )
    fireEvent(window, new Event('focus'))
    const order = within(
      screen.getByRole('complementary', { name: /current order/i }),
    )
    expect(
      (await order.findAllByText('USD 8.25', { exact: false })).length,
    ).toBeGreaterThan(0)
  })

  it('shows a failed menu request and reloads it on retry', async () => {
    let calls = 0
    fetchMock.mockImplementation(async () => {
      calls++
      return new Response(
        JSON.stringify(
          calls === 1 ? { code: 'unavailable', message: 'Menu offline' } : menu,
        ),
        { status: calls === 1 ? 503 : 200 },
      )
    })
    render(<App />)
    expect(await screen.findByText('Menu offline')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /review order/i })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Retry menu' }))
    expect(
      await screen.findByRole('heading', { name: 'Hummus & warm pita' }),
    ).toBeInTheDocument()
    expect(calls).toBe(2)
  })

  it('places a dine-in order using the real API contract and shows its receipt', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    const order = within(
      screen.getByRole('complementary', { name: /current order/i }),
    )
    expect(order.getByRole('button', { name: /review order/i })).toBeDisabled()
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    expect(
      order.getByLabelText('Hummus & warm pita quantity'),
    ).toHaveTextContent('2')
    expect(order.getAllByText('USD 13.00').length).toBeGreaterThan(0)
    fireEvent.click(order.getByRole('button', { name: /review order/i }))
    fireEvent.click(screen.getByRole('button', { name: 'Place order' }))
    expect(await screen.findByText(/Order #1 saved/)).toBeInTheDocument()
    const [, request] = fetchMock.mock.calls.find(
      ([, init]) => init?.method === 'POST',
    )!
    expect(request.headers['Idempotency-Key']).toBe(
      '0f1e2d3c-4b5a-4978-8123-123456789abc',
    )
    expect(JSON.parse(request.body)).toEqual({
      channel: 'dine_in',
      table_label: 'T12',
      lines: [{ menu_item_id: hummusId, quantity: 2 }],
    })
    expect(order.getByText('No items yet')).toBeInTheDocument()
  })

  it('reuses the idempotency key after an uncertain failed request', async () => {
    let posts = 0
    fetchMock.mockImplementation(
      async (_input: RequestInfo | URL, init?: RequestInit) => {
        if (init?.method !== 'POST')
          return new Response(JSON.stringify(menu), { status: 200 })
        posts++
        if (posts === 1) throw new Error('Connection lost')
        return new Response(JSON.stringify(savedOrder), { status: 201 })
      },
    )
    render(<App />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    fireEvent.click(screen.getByRole('button', { name: /review order/i }))
    fireEvent.click(screen.getByRole('button', { name: 'Place order' }))
    expect(await screen.findByText('Order not confirmed')).toBeInTheDocument()
    await act(async () => {
      await connectionFetch('/api/test')
    })
    fireEvent.click(screen.getByRole('button', { name: 'Place order' }))
    expect(await screen.findByText(/Order #1 saved/)).toBeInTheDocument()
    const requests = fetchMock.mock.calls.filter(
      ([, init]) => init?.method === 'POST',
    )
    expect(requests[0][1].headers['Idempotency-Key']).toBe(
      requests[1][1].headers['Idempotency-Key'],
    )
  })

  it('queues an unconfirmed order with its key and sends it once when back online', async () => {
    let reachable = false
    fetchMock.mockImplementation(
      async (_input: RequestInfo | URL, init?: RequestInit) => {
        if (init?.method !== 'POST')
          return new Response(JSON.stringify(menu), { status: 200 })
        if (!reachable) throw new TypeError('Failed to fetch')
        return new Response(JSON.stringify(savedOrder), { status: 200 })
      },
    )
    render(<App />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    fireEvent.click(screen.getByRole('button', { name: /review order/i }))
    fireEvent.click(screen.getByRole('button', { name: 'Place order' }))
    fireEvent.click(
      await screen.findByRole('button', {
        name: 'Save on this device and send automatically',
      }),
    )
    expect(
      await screen.findByText(
        '1 order is saved on this device and waiting to send.',
      ),
    ).toBeInTheDocument()

    reachable = true
    fireEvent(window, new Event('online'))
    expect(await screen.findByText('Saved order sent: #1')).toBeInTheDocument()
    const keys = fetchMock.mock.calls
      .filter(([, init]) => init?.method === 'POST')
      .map(([, init]) => init.headers['Idempotency-Key'])
    // The failed attempt and the queued retry are one order to the server.
    expect(keys).toEqual([
      '0f1e2d3c-4b5a-4978-8123-123456789abc',
      '0f1e2d3c-4b5a-4978-8123-123456789abc',
    ])
    expect(readOutbox()).toEqual([])
  })

  it('blocks sold-out dishes and supports takeaway without a table', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Pistachio cloud' })
    expect(
      screen.getByRole('button', { name: 'Add Pistachio cloud' }),
    ).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Takeaway' }))
    expect(
      screen.queryByRole('textbox', { name: 'Table' }),
    ).not.toBeInTheDocument()
    expect(screen.getByText('Takeaway order')).toBeInTheDocument()
  })

  it('sends separate lines when the same dish has its own kitchen note', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    const order = within(
      screen.getByRole('complementary', { name: /current order/i }),
    )
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    fireEvent.change(
      order.getByLabelText('Kitchen note for Hummus & warm pita'),
      { target: { value: 'no garlic' } },
    )
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    expect(order.getAllByRole('listitem')).toHaveLength(2)
    expect(
      order.getByLabelText('Hummus & warm pita (no garlic) quantity'),
    ).toHaveTextContent('1')

    fireEvent.click(order.getByRole('button', { name: /review order/i }))
    expect(
      within(screen.getByRole('dialog')).getByText('no garlic'),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Place order' }))
    expect(await screen.findByText(/Order #1 saved/)).toBeInTheDocument()
    const [, request] = fetchMock.mock.calls.find(
      ([, init]) => init?.method === 'POST',
    )!
    expect(JSON.parse(request.body).lines).toEqual([
      { menu_item_id: hummusId, quantity: 1, notes: 'no garlic' },
      { menu_item_id: hummusId, quantity: 1 },
    ])
  })

  it('sends the modifiers chosen on a line and shows them before confirming', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    const order = within(
      screen.getByRole('complementary', { name: /current order/i }),
    )
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    const changes = order.getByRole('group', { name: /^Changes for/ })
    fireEvent.click(within(changes).getByRole('button', { name: 'Extra pita' }))
    fireEvent.click(within(changes).getByRole('button', { name: 'No tahini' }))
    expect(
      within(changes).getByRole('button', { name: 'No tahini' }),
    ).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(order.getByRole('button', { name: /review order/i }))
    expect(
      within(screen.getByRole('dialog')).getByText(
        'Changes: Extra pita, No tahini',
      ),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Place order' }))
    expect(await screen.findByText(/Order #1 saved/)).toBeInTheDocument()
    const [, request] = fetchMock.mock.calls.find(
      ([, init]) => init?.method === 'POST',
    )!
    expect(JSON.parse(request.body).lines).toEqual([
      {
        menu_item_id: hummusId,
        quantity: 1,
        modifier_ids: ['extra-pita', 'no-tahini'],
      },
    ])
  })

  it('sends the guest allergies chosen on a line and shows them before confirming', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    const order = within(
      screen.getByRole('complementary', { name: /current order/i }),
    )
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    const allergies = within(
      order.getByRole('group', {
        name: 'Guest allergies for Hummus & warm pita',
      }),
    )
    const toggle = allergies.getByRole('button', { name: 'Guest allergy' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(toggle)
    // Every allergen on the menu is one tap away, sorted.
    const choices = within(
      allergies.getByRole('group', { name: 'Allergens on the menu' }),
    )
    expect(
      choices.getAllByRole('button').map((button) => button.textContent),
    ).toEqual(['Milk', 'Sesame', 'Tree nuts'])
    fireEvent.click(choices.getByRole('button', { name: 'Milk' }))
    expect(choices.getByRole('button', { name: 'Milk' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(
      allergies.getByRole('button', { name: 'Add allergy' }),
    ).toBeDisabled()
    fireEvent.change(allergies.getByLabelText('Other allergy'), {
      target: { value: ' Peanuts ' },
    })
    fireEvent.click(allergies.getByRole('button', { name: 'Add allergy' }))
    expect(allergies.getByLabelText('Other allergy')).toHaveValue('')
    expect(
      allergies.getByRole('button', { name: 'Remove Milk allergy' }),
    ).toBeVisible()
    // A plain portion of the same dish stays a separate line without the allergy.
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )

    fireEvent.click(order.getByRole('button', { name: /review order/i }))
    expect(
      within(screen.getByRole('dialog')).getByText('Allergy: Milk, Peanuts'),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Place order' }))
    expect(await screen.findByText(/Order #1 saved/)).toBeInTheDocument()
    const [, request] = fetchMock.mock.calls.find(
      ([, init]) => init?.method === 'POST',
    )!
    expect(JSON.parse(request.body).lines).toEqual([
      {
        menu_item_id: hummusId,
        quantity: 1,
        allergen_requirements: ['Milk', 'Peanuts'],
      },
      { menu_item_id: hummusId, quantity: 1 },
    ])
  })

  it('never drops an allergy that was typed but not added', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    const order = within(
      screen.getByRole('complementary', { name: /current order/i }),
    )
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    fireEvent.click(order.getByRole('button', { name: 'Guest allergy' }))
    fireEvent.change(order.getByLabelText('Other allergy'), {
      target: { value: 'Peanuts' },
    })
    // The waiter goes straight to review without tapping "Add allergy".
    fireEvent.click(order.getByRole('button', { name: /review order/i }))
    expect(
      within(screen.getByRole('dialog')).getByText('Allergy: Peanuts'),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Place order' }))
    expect(await screen.findByText(/Order #1 saved/)).toBeInTheDocument()
    const [, request] = fetchMock.mock.calls.find(
      ([, init]) => init?.method === 'POST',
    )!
    expect(JSON.parse(request.body).lines).toEqual([
      {
        menu_item_id: hummusId,
        quantity: 1,
        allergen_requirements: ['Peanuts'],
      },
    ])
  })

  it('keeps a typed allergy through other taps and adds it when the panel closes', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    const order = within(
      screen.getByRole('complementary', { name: /current order/i }),
    )
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    fireEvent.click(order.getByRole('button', { name: 'Guest allergy' }))
    fireEvent.change(order.getByLabelText('Other allergy'), {
      target: { value: 'Mustard' },
    })
    // Leaving the field changes nothing on screen, so no tap lands elsewhere.
    fireEvent.blur(order.getByLabelText('Other allergy'))
    expect(
      order.queryByRole('button', { name: 'Remove Mustard allergy' }),
    ).toBeNull()
    expect(order.getByLabelText('Other allergy')).toHaveValue('Mustard')
    fireEvent.click(order.getByRole('button', { name: 'Guest allergy' }))
    expect(order.queryByLabelText('Other allergy')).not.toBeInTheDocument()
    expect(
      order.getByRole('button', { name: 'Remove Mustard allergy' }),
    ).toBeVisible()
  })

  it('does not undo an allergy typed and then tapped as a menu chip', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    const order = within(
      screen.getByRole('complementary', { name: /current order/i }),
    )
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    fireEvent.click(order.getByRole('button', { name: 'Guest allergy' }))
    fireEvent.change(order.getByLabelText('Other allergy'), {
      target: { value: 'sesame' },
    })
    fireEvent.blur(order.getByLabelText('Other allergy'))
    fireEvent.click(order.getByRole('button', { name: 'Sesame' }))
    expect(order.getByRole('button', { name: 'Sesame' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    fireEvent.click(order.getByRole('button', { name: /review order/i }))
    expect(
      within(screen.getByRole('dialog')).getByText('Allergy: Sesame'),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Place order' }))
    expect(await screen.findByText(/Order #1 saved/)).toBeInTheDocument()
    const [, request] = fetchMock.mock.calls.find(
      ([, init]) => init?.method === 'POST',
    )!
    expect(JSON.parse(request.body).lines[0].allergen_requirements).toEqual([
      'Sesame',
    ])
  })

  it('names a plain portion and an allergy portion of the same dish differently', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    const order = within(
      screen.getByRole('complementary', { name: /current order/i }),
    )
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    fireEvent.click(order.getByRole('button', { name: 'Guest allergy' }))
    fireEvent.click(order.getByRole('button', { name: 'Sesame' }))
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    expect(
      order.getByRole('button', {
        name: 'Remove Hummus & warm pita, allergy: Sesame',
      }),
    ).toBeInTheDocument()
    expect(
      order.getByRole('button', { name: 'Remove Hummus & warm pita' }),
    ).toBeInTheDocument()
    expect(
      order.getByRole('group', {
        name: 'Guest allergies for Hummus & warm pita, allergy: Sesame',
      }),
    ).toBeInTheDocument()
    expect(
      order.getByLabelText(
        'Kitchen note for Hummus & warm pita, allergy: Sesame',
      ),
    ).toBeInTheDocument()
    expect(
      order.getByLabelText('Kitchen note for Hummus & warm pita'),
    ).toBeInTheDocument()
  })

  it('stops the review when a typed allergy cannot fit on a full line', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    const order = within(
      screen.getByRole('complementary', { name: /current order/i }),
    )
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    fireEvent.click(order.getByRole('button', { name: 'Guest allergy' }))
    for (let i = 0; i < 14; i++) {
      fireEvent.change(order.getByLabelText('Other allergy'), {
        target: { value: 'Allergen ' + i },
      })
      fireEvent.click(order.getByRole('button', { name: 'Add allergy' }))
    }
    fireEvent.change(order.getByLabelText('Other allergy'), {
      target: { value: 'Mustard' },
    })
    expect(order.getByRole('button', { name: 'Add allergy' })).toBeDisabled()
    fireEvent.click(order.getByRole('button', { name: /review order/i }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(order.getByLabelText('Other allergy')).toHaveValue('Mustard')
    // Visible next to the button and on the line, and focus moves to the text.
    expect(
      order.getAllByRole('alert').map((alert) => alert.textContent),
    ).toEqual([
      'A line can have at most 14 allergies.',
      expect.stringContaining('An allergy you typed is not on the order yet'),
    ])
    expect(order.getByLabelText('Other allergy')).toHaveFocus()
    // Clearing the text hides the message; typing again does not bring it back
    // until review is tapped again.
    fireEvent.change(order.getByLabelText('Other allergy'), {
      target: { value: '' },
    })
    expect(order.queryByText(/not on the order yet/)).toBeNull()
    fireEvent.change(order.getByLabelText('Other allergy'), {
      target: { value: 'Kiwi' },
    })
    expect(order.queryByText(/not on the order yet/)).toBeNull()
    fireEvent.click(order.getByRole('button', { name: /review order/i }))
    expect(order.getByText(/not on the order yet/)).toBeVisible()
    fireEvent.change(order.getByLabelText('Other allergy'), {
      target: { value: '' },
    })
    fireEvent.click(order.getByRole('button', { name: /review order/i }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  it('names a dish the server reports unavailable and refreshes the menu', async () => {
    let menuCalls = 0
    fetchMock.mockImplementation(
      async (_input: RequestInfo | URL, init?: RequestInit) => {
        if (init?.method === 'POST') {
          return new Response(
            JSON.stringify({
              code: 'menu_item_unavailable',
              message: 'One or more menu items are unavailable.',
              details: [
                {
                  location: ['body', 'lines', 0, 'menu_item_id'],
                  code: 'menu_item_unavailable',
                  message: 'Unavailable',
                },
              ],
            }),
            { status: 422 },
          )
        }
        menuCalls++
        const items = menu.items.map((item) =>
          menuCalls > 1 && item.id === hummusId
            ? { ...item, available: false }
            : item,
        )
        return new Response(JSON.stringify({ ...menu, items }), {
          status: 200,
        })
      },
    )
    render(<App />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Hummus & warm pita' }),
    )
    fireEvent.click(screen.getByRole('button', { name: /review order/i }))
    fireEvent.click(screen.getByRole('button', { name: 'Place order' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Hummus & warm pita is no longer available.',
    )
    await vi.waitFor(() => expect(menuCalls).toBe(2))
    const order = within(
      screen.getByRole('complementary', { name: /current order/i }),
    )
    await vi.waitFor(() =>
      expect(order.getByText('No items yet')).toBeInTheDocument(),
    )
  })

  it('switches to Arabic right to left and to French, keeping dish names and exact prices', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Hummus & warm pita' })
    const language = screen.getByRole('combobox', { name: 'Language' })

    fireEvent.change(language, { target: { value: 'ar' } })
    expect(
      await screen.findByRole('heading', { name: 'طلب جديد' }),
    ).toBeInTheDocument()
    expect(document.documentElement).toHaveAttribute('dir', 'rtl')
    // Dish names have no translation yet, so the original text is shown (US-049 AC2).
    const hummus = screen.getByRole('button', {
      name: 'أضف Hummus & warm pita',
    })
    fireEvent.click(hummus)
    expect(
      screen.getAllByText(`${String.fromCharCode(0x200f)}6.50 USD`).length,
    ).toBeGreaterThan(0)
    expect(screen.getByRole('button', { name: 'مراجعة الطلب' })).toBeEnabled()

    fireEvent.change(language, { target: { value: 'fr' } })
    expect(
      await screen.findByRole('button', { name: 'Ajouter Hummus & warm pita' }),
    ).toBeInTheDocument()
    expect(document.documentElement).toHaveAttribute('dir', 'ltr')
    expect(screen.getAllByText('6,50 USD').length).toBeGreaterThan(0)
    expect(screen.getByText('Contient : Sesame')).toBeInTheDocument()
  })

  it('shows translated dish and category names, falling back to the original text', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Grilled halloumi' })
    fireEvent.click(screen.getByRole('button', { name: 'Mezze' }))
    fireEvent.click(
      screen.getByRole('button', { name: 'Add Grilled halloumi' }),
    )

    fireEvent.change(screen.getByRole('combobox', { name: 'Language' }), {
      target: { value: 'ar' },
    })
    // Translated name, original description; the same category stays selected.
    expect(
      await screen.findAllByRole('heading', { name: 'حلوم مشوي' }),
    ).toHaveLength(2)
    expect(screen.getByText('Cheese')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'مازة' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(
      screen.getByRole('heading', { name: 'Hummus & warm pita' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('heading', { name: 'Mint lemonade' }),
    ).not.toBeInTheDocument()
    // The cart line shows the dish in the current language too.
    const order = within(
      screen.getByRole('complementary', { name: /الطلب الحالي/ }),
    )
    expect(
      order.getByRole('heading', { name: 'حلوم مشوي' }),
    ).toBeInTheDocument()

    // Searching by the restaurant's original name still finds the dish.
    fireEvent.change(screen.getByRole('searchbox'), {
      target: { value: 'halloumi' },
    })
    expect(
      screen.getAllByRole('heading', { name: 'حلوم مشوي' }).length,
    ).toBeGreaterThan(0)
  })

  it('renders the kitchen workspace and recovers from unknown routes', async () => {
    window.location.hash = '/kitchen'
    const { unmount } = render(<App />)
    // The kitchen screen is loaded on first visit (SCRUM-54 keeps it out of the guest download).
    expect(
      await screen.findByText('Connecting to your kitchen…'),
    ).toBeInTheDocument()
    unmount()
    window.location.hash = '/missing'
    render(<App />)
    expect(
      screen.getByRole('link', { name: /back to the menu/i }),
    ).toHaveAttribute('href', '#/menu')
  })
})
