import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { ApiFailure } from '../api/restaurant'
import { connectionFetch } from '../connectivity'
import { resetAttempts } from '../domain/attempts'
import { BillsWorkspace } from './BillsWorkspace'

const api = vi.hoisted(() => ({
  restoreSession: vi.fn(),
  staffRequest: vi.fn(),
  getBills: vi.fn(),
  getBill: vi.fn(),
  getDiscountReasons: vi.fn(),
  giveDiscount: vi.fn(),
  takePayment: vi.fn(),
}))
vi.mock('../api/staff', () => ({
  restoreSession: api.restoreSession,
  staffRequest: api.staffRequest,
  tenantPath: '/restaurants/test',
}))
vi.mock('../api/bills', () => ({
  getBills: api.getBills,
  getBill: api.getBill,
  getDiscountReasons: api.getDiscountReasons,
  giveDiscount: api.giveDiscount,
  takePayment: api.takePayment,
}))

const usd = (amount: string) => ({ amount, currency: 'USD' as const })
function bill(discounted = false) {
  return {
    order_id: 'order-7',
    display_number: '7',
    channel: 'dine_in' as const,
    table_label: 'T4',
    lines: [
      {
        id: 'line',
        menu_item_id: 'hummus',
        name: 'Hummus',
        quantity: 2,
        notes: null,
        unit_price: usd('6.50'),
        line_total: usd('13.00'),
        status: 'served' as const,
      },
    ],
    subtotal: usd('13.00'),
    discounts: discounted
      ? [
          {
            id: 'd1',
            reason_id: 'wait',
            reason: 'Long wait',
            percent: '10.00',
            amount: usd('1.30'),
            applied_by: 'test.owner',
            created_at: '2026-11-14T10:00:00Z',
          },
        ]
      : [],
    discount_total: usd(discounted ? '1.30' : '0.00'),
    total: usd(discounted ? '11.70' : '13.00'),
    payments: [],
    paid: usd('0.00'),
    balance: usd(discounted ? '11.70' : '13.00'),
    status: 'open' as const,
    exchange_rate: null,
    balance_in_other_currency: null,
    created_at: '2026-11-14T09:00:00Z',
  }
}

function signedIn(permissions: string[]) {
  api.staffRequest.mockResolvedValue({ owner: false, permissions })
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal('crypto', {
    randomUUID: vi
      .fn()
      .mockReturnValueOnce('key-1')
      .mockReturnValueOnce('key-2'),
  })
  api.restoreSession.mockResolvedValue({})
  signedIn(['orders.read', 'discounts.apply'])
  api.getBills.mockResolvedValue([
    {
      order_id: 'order-7',
      display_number: '7',
      channel: 'dine_in',
      table_label: 'T4',
      total: usd('13.00'),
      balance: usd('13.00'),
      status: 'open',
      created_at: '2026-11-14T09:00:00Z',
    },
  ])
  api.getBill.mockResolvedValue(bill())
  api.getDiscountReasons.mockResolvedValue([
    { id: 'wait', label: 'Long wait' },
    { id: 'regular', label: 'Regular guest' },
  ])
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  resetAttempts()
})

// A second bill, so tests can switch between bills.
const chickenBill = {
  ...bill(),
  order_id: 'order-8',
  display_number: '8',
  table_label: 'T9',
  lines: [{ ...bill().lines[0], id: 'line-8', name: 'Chicken', quantity: 1 }],
}
function twoBills() {
  api.getBills.mockResolvedValue([
    {
      order_id: 'order-7',
      display_number: '7',
      channel: 'dine_in',
      table_label: 'T4',
      total: usd('13.00'),
      balance: usd('13.00'),
      status: 'open',
      created_at: '2026-11-14T09:00:00Z',
    },
    {
      order_id: 'order-8',
      display_number: '8',
      channel: 'dine_in',
      table_label: 'T9',
      total: usd('13.00'),
      balance: usd('13.00'),
      status: 'open',
      created_at: '2026-11-14T09:05:00Z',
    },
  ])
  api.getBill.mockImplementation(async (order: string) =>
    order === 'order-8' ? chickenBill : bill(),
  )
}
const cell = (name: string) => screen.findByRole('cell', { name })

test('signed-out staff are sent to sign in', async () => {
  api.restoreSession.mockRejectedValue(
    new ApiFailure(401, 'authentication_required', 'Sign in to continue.'),
  )
  render(<BillsWorkspace />)
  expect(
    await screen.findByRole('link', { name: 'Go to staff sign in' }),
  ).toHaveAttribute('href', '#/staff')
})

test('a discount is reason, size and confirm, and the reason is mandatory', async () => {
  api.giveDiscount.mockResolvedValue(bill(true))
  render(<BillsWorkspace />)
  await screen.findByRole('cell', { name: '2 × Hummus' })
  const confirm = screen.getByRole('button', { name: 'Confirm discount' })
  fireEvent.click(screen.getByRole('button', { name: '10%' }))
  expect(confirm).toBeDisabled()
  expect(screen.getByText('Pick a reason to give a discount.')).toBeVisible()

  fireEvent.click(screen.getByRole('button', { name: 'Long wait' }))
  expect(confirm).toBeEnabled()
  fireEvent.click(confirm)

  expect(
    await screen.findByText('Discount saved. Now owed: USD 11.70'),
  ).toBeVisible()
  expect(api.giveDiscount).toHaveBeenCalledExactlyOnceWith(
    'order-7',
    { reason_id: 'wait', percent: '10' },
    'key-1',
  )
  expect(
    screen.getByText('Discount · Long wait · by test.owner (10%)'),
  ).toBeVisible()
})

test('a retry after a lost response reuses the same key, so it applies once', async () => {
  api.giveDiscount
    .mockRejectedValueOnce(new TypeError('Failed to fetch'))
    .mockResolvedValueOnce(bill(true))
  render(<BillsWorkspace />)
  await screen.findByRole('cell', { name: '2 × Hummus' })
  fireEvent.click(screen.getByRole('button', { name: 'Long wait' }))
  fireEvent.change(screen.getByLabelText('Amount off (USD)'), {
    target: { value: '1.30' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Confirm discount' }))
  expect(
    await screen.findByText(/The discount was not confirmed/),
  ).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Retry discount' }))
  await screen.findByText('Discount saved. Now owed: USD 11.70')
  expect(api.giveDiscount.mock.calls.map((call) => call[2])).toEqual([
    'key-1',
    'key-1',
  ])
})

test('staff without the discount grant see the bill but cannot discount', async () => {
  signedIn(['orders.read'])
  render(<BillsWorkspace />)
  await screen.findByRole('cell', { name: '2 × Hummus' })
  expect(
    screen.queryByRole('button', { name: 'Confirm discount' }),
  ).not.toBeInTheDocument()
  expect(api.getDiscountReasons).not.toHaveBeenCalled()
})

test('a late discount response never replaces the bill now on screen', async () => {
  twoBills()
  let finish: (value: unknown) => void = () => undefined
  api.giveDiscount.mockImplementation(
    () => new Promise((resolve) => (finish = resolve)),
  )
  render(<BillsWorkspace />)
  await cell('2 × Hummus')
  fireEvent.click(screen.getByRole('button', { name: 'Long wait' }))
  fireEvent.click(screen.getByRole('button', { name: '10%' }))
  fireEvent.click(screen.getByRole('button', { name: 'Confirm discount' }))
  fireEvent.click(screen.getByRole('button', { name: /Order 8/ }))
  await cell('1 × Chicken')

  finish(bill(true))
  await vi.waitFor(() =>
    expect(screen.getByRole('button', { name: /Order 7/ })).toHaveTextContent(
      '11.70',
    ),
  )
  expect(screen.getByRole('cell', { name: '1 × Chicken' })).toBeVisible()
  expect(screen.queryByText(/Long wait · by/)).not.toBeInTheDocument()
  expect(screen.queryByText(/Discount saved/)).not.toBeInTheDocument()
})

test('Refresh reloads the selected bill as well as the list', async () => {
  render(<BillsWorkspace />)
  await cell('2 × Hummus')
  // Another till gives a discount on this bill.
  api.getBill.mockResolvedValue(bill(true))
  api.getBills.mockResolvedValue([
    {
      order_id: 'order-7',
      display_number: '7',
      channel: 'dine_in',
      table_label: 'T4',
      total: usd('11.70'),
      balance: usd('11.70'),
      status: 'open',
      created_at: '2026-11-14T09:00:00Z',
    },
  ])
  fireEvent.click(screen.getByRole('button', { name: 'Refresh' }))
  expect(
    await screen.findByText('Discount · Long wait · by test.owner (10%)'),
  ).toBeVisible()
  expect(screen.getByRole('button', { name: /Order 7/ })).toHaveTextContent(
    '11.70',
  )
})

test('an unconfirmed discount comes back with its key after switching bills', async () => {
  twoBills()
  api.giveDiscount
    .mockRejectedValueOnce(new TypeError('Failed to fetch'))
    .mockResolvedValueOnce(bill(true))
  render(<BillsWorkspace />)
  await cell('2 × Hummus')
  fireEvent.click(screen.getByRole('button', { name: 'Long wait' }))
  fireEvent.click(screen.getByRole('button', { name: '10%' }))
  fireEvent.click(screen.getByRole('button', { name: 'Confirm discount' }))
  await screen.findByText(/The discount was not confirmed/)

  fireEvent.click(screen.getByRole('button', { name: /Order 8/ }))
  await cell('1 × Chicken')
  // The other bill is unaffected.
  expect(screen.getByRole('button', { name: 'Confirm discount' })).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: /Order 7/ }))
  await cell('2 × Hummus')

  expect(
    screen.getByText(/A discount on this bill was sent but not confirmed/),
  ).toBeVisible()
  // Only the retry is possible; its choices are locked as they were sent.
  expect(screen.getByRole('button', { name: 'Regular guest' })).toBeDisabled()
  expect(screen.getByRole('button', { name: 'Long wait' })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  fireEvent.click(screen.getByRole('button', { name: 'Retry discount' }))
  await screen.findByText('Discount saved. Now owed: USD 11.70')
  expect(api.giveDiscount.mock.calls).toEqual([
    ['order-7', { reason_id: 'wait', percent: '10' }, 'key-1'],
    ['order-7', { reason_id: 'wait', percent: '10' }, 'key-1'],
  ])
  expect(
    screen.queryByText(/A discount on this bill was sent but not confirmed/),
  ).not.toBeInTheDocument()
})

test('a refused discount is settled, so a corrected one can be given', async () => {
  api.giveDiscount
    .mockRejectedValueOnce(
      new ApiFailure(409, 'discount_exceeds_total', 'Too much.'),
    )
    .mockResolvedValueOnce(bill(true))
  render(<BillsWorkspace />)
  await cell('2 × Hummus')
  fireEvent.click(screen.getByRole('button', { name: 'Long wait' }))
  fireEvent.click(screen.getByRole('button', { name: '50%' }))
  fireEvent.click(screen.getByRole('button', { name: 'Confirm discount' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Too much.')
  fireEvent.click(screen.getByRole('button', { name: '10%' }))
  fireEvent.click(screen.getByRole('button', { name: 'Confirm discount' }))
  await screen.findByText('Discount saved. Now owed: USD 11.70')
  expect(api.giveDiscount.mock.calls.map((call) => call[2])).toEqual([
    'key-1',
    'key-2',
  ])
})

// Order 7 after a 5.00 USD cash payment, as the server returns it.
const paidBill = () => ({
  ...bill(),
  payments: [
    {
      id: 'p1',
      method: 'cash' as const,
      tendered: usd('5.00'),
      exchange_rate: null,
      applied: usd('5.00'),
      change: usd('0.00'),
      recorded_by: 'test.cashier',
      created_at: '2026-11-14T10:00:00Z',
    },
  ],
  paid: usd('5.00'),
  balance: usd('8.00'),
})

/** Send a payment on order 7, then visit order 8 and come back while it is sending. */
async function payThenLeaveAndReturn(method: 'Cash' | 'Card', amount: string) {
  render(<BillsWorkspace />)
  await cell('2 × Hummus')
  fireEvent.click(screen.getByRole('button', { name: method }))
  fireEvent.change(screen.getByLabelText('Amount handed over (USD)'), {
    target: { value: amount },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Record payment' }))
  fireEvent.click(screen.getByRole('button', { name: /Order 8/ }))
  await cell('1 × Chicken')
  fireEvent.click(screen.getByRole('button', { name: /Order 7/ }))
  await cell('2 × Hummus')
}

test('a payment still sending when the cashier comes back is waited for, never sent twice', async () => {
  twoBills()
  signedIn(['orders.read', 'orders.create'])
  let finish: (value: unknown) => void = () => undefined
  api.takePayment.mockImplementationOnce(
    () => new Promise((resolve) => (finish = resolve)),
  )
  await payThenLeaveAndReturn('Cash', '5.00')
  // The first request has not answered: nothing can be sent until it does.
  expect(screen.getByRole('button', { name: 'Saving…' })).toBeDisabled()
  expect(
    screen.queryByRole('button', { name: 'Retry payment' }),
  ).not.toBeInTheDocument()

  finish(paidBill())
  await screen.findByText(/Payment recorded/)
  // The draft it restored is cleared, so its amount cannot be sent again as new work.
  expect(screen.getByLabelText('Amount handed over (USD)')).toHaveValue('')
  expect(screen.getByRole('button', { name: 'Record payment' })).toBeDisabled()
  expect(screen.getByRole('button', { name: /Order 7/ })).toHaveTextContent(
    '8.00',
  )
  expect(api.takePayment).toHaveBeenCalledExactlyOnceWith(
    'order-7',
    { method: 'cash', currency: 'USD', amount: '5.00' },
    'key-1',
  )
})

test('a payment refused after the cashier came back is shown, and a corrected one gets a new key', async () => {
  twoBills()
  signedIn(['orders.read', 'orders.create'])
  let refuse: (reason: unknown) => void = () => undefined
  api.takePayment
    .mockImplementationOnce(() => new Promise((_, reject) => (refuse = reject)))
    .mockResolvedValueOnce(paidBill())
  await payThenLeaveAndReturn('Card', '20.00')

  refuse(new ApiFailure(409, 'payment_exceeds_balance', 'More than is owed.'))
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'More than is owed.',
  )
  fireEvent.change(screen.getByLabelText('Amount handed over (USD)'), {
    target: { value: '5.00' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Record payment' }))
  await screen.findByText(/Payment recorded/)
  expect(api.takePayment.mock.calls).toEqual([
    ['order-7', { method: 'card', currency: 'USD', amount: '20.00' }, 'key-1'],
    ['order-7', { method: 'card', currency: 'USD', amount: '5.00' }, 'key-2'],
  ])
})

test('offline discount sends nothing and leaves the panel editable for recovery', async () => {
  api.giveDiscount.mockResolvedValue(bill(true))
  render(<BillsWorkspace />)
  await screen.findByRole('cell', { name: /Hummus/ })
  fireEvent.click(screen.getByRole('button', { name: 'Long wait' }))
  fireEvent.click(screen.getByRole('button', { name: '10%' }))
  const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
  try {
    fireEvent.click(screen.getByRole('button', { name: 'Confirm discount' }))
    expect(await screen.findByText(/No request was sent/)).toBeVisible()
    expect(api.giveDiscount).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: 'Retry discount' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Long wait' })).toBeEnabled()
    online.mockReturnValue(true)
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response('{}')),
    )
    await connectionFetch('/api/test')
    fireEvent.click(screen.getByRole('button', { name: 'Confirm discount' }))
    await screen.findByText('Discount saved. Now owed: USD 11.70')
    expect(api.giveDiscount).toHaveBeenCalledTimes(1)
  } finally {
    online.mockRestore()
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response('{}')),
    )
    await connectionFetch('/api/test')
  }
})

test('a payment answered before the returning panel subscribes still unlocks it', async () => {
  twoBills()
  signedIn(['orders.read', 'orders.create'])
  let finish: (value: unknown) => void = () => undefined
  api.takePayment.mockImplementationOnce(
    () => new Promise((resolve) => (finish = resolve)),
  )
  render(<BillsWorkspace />)
  await cell('2 × Hummus')
  fireEvent.change(screen.getByLabelText('Amount handed over (USD)'), {
    target: { value: '5.00' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Record payment' }))
  fireEvent.click(screen.getByRole('button', { name: /Order 8/ }))
  await cell('1 × Chicken')

  // The answer lands as soon as order 7's panel is back in the page: after React's
  // commit, before the panel's effects run.
  const observer = new MutationObserver(() => {
    if (
      document.querySelector('.bills-payment-panel') &&
      screen.queryByRole('cell', { name: '2 × Hummus' })
    ) {
      observer.disconnect()
      finish(paidBill())
    }
  })
  observer.observe(document.body, { childList: true, subtree: true })
  fireEvent.click(screen.getByRole('button', { name: /Order 7/ }))
  await cell('2 × Hummus')

  expect(
    await screen.findByRole('button', { name: 'Record payment' }),
  ).toBeDisabled()
  expect(screen.getByLabelText('Amount handed over (USD)')).toHaveValue('')
  expect(screen.getByLabelText('Amount handed over (USD)')).toBeEnabled()
  expect(api.takePayment).toHaveBeenCalledTimes(1)
})

test('a payment that lands after the cashier left Bills and came back shows on the new screen', async () => {
  signedIn(['orders.read', 'orders.create'])
  let finish: (value: unknown) => void = () => undefined
  api.takePayment.mockImplementationOnce(
    () => new Promise((resolve) => (finish = resolve)),
  )
  const first = render(<BillsWorkspace />)
  await cell('2 × Hummus')
  fireEvent.change(screen.getByLabelText('Amount handed over (USD)'), {
    target: { value: '5.00' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Record payment' }))

  // The cashier opens Kitchen or New order: the whole Bills screen goes away. They come
  // back before the server commits, so the bill still loads as 13.00 owed.
  first.unmount()
  render(<BillsWorkspace />)
  await cell('2 × Hummus')
  expect(screen.getByRole('button', { name: 'Saving…' })).toBeDisabled()

  finish(paidBill())
  expect(
    await screen.findByText('Payment recorded. Still owed: USD 8.00'),
  ).toBeVisible()
  expect(screen.getByRole('button', { name: /Order 7/ })).toHaveTextContent(
    '8.00',
  )
  // The payment row is on the bill and on its receipt.
  expect(screen.getAllByText('Cash · USD 5.00')).toHaveLength(2)
  expect(screen.getByLabelText('Amount handed over (USD)')).toHaveValue('')
  expect(api.takePayment).toHaveBeenCalledExactlyOnceWith(
    'order-7',
    { method: 'cash', currency: 'USD', amount: '5.00' },
    'key-1',
  )
})

test('an offline payment sends and stores nothing, and the panel stays editable', async () => {
  signedIn(['orders.read', 'orders.create'])
  api.takePayment.mockResolvedValue(paidBill())
  render(<BillsWorkspace />)
  await cell('2 × Hummus')
  fireEvent.change(screen.getByLabelText('Amount handed over (USD)'), {
    target: { value: '5.00' },
  })
  const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
  try {
    fireEvent.click(screen.getByRole('button', { name: 'Record payment' }))
    expect(await screen.findByText(/No request was sent/)).toBeVisible()
    expect(api.takePayment).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: 'Retry payment' })).toBeNull()
    expect(screen.getByLabelText('Amount handed over (USD)')).toBeEnabled()
    expect(screen.getByLabelText('Amount handed over (USD)')).toHaveValue(
      '5.00',
    )
    online.mockReturnValue(true)
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response('{}')),
    )
    await connectionFetch('/api/test')
    fireEvent.click(screen.getByRole('button', { name: 'Record payment' }))
    await screen.findByText('Payment recorded. Still owed: USD 8.00')
    expect(api.takePayment).toHaveBeenCalledExactlyOnceWith(
      'order-7',
      { method: 'cash', currency: 'USD', amount: '5.00' },
      'key-1',
    )
  } finally {
    online.mockRestore()
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response('{}')),
    )
    await connectionFetch('/api/test')
  }
})

test('with no rate set, the rate field shows no made-up rate', async () => {
  signedIn(['orders.read', 'menu.prices.update'])
  render(<BillsWorkspace />)
  await cell('2 × Hummus')
  expect(screen.getByLabelText('LBP for 1 USD')).not.toHaveAttribute(
    'placeholder',
  )
})

test('an unconfirmed table incident can be retried with the same key', async () => {
  signedIn(['orders.read', 'orders.create'])
  api.staffRequest
    .mockImplementationOnce(async () => ({
      owner: false,
      permissions: ['orders.read', 'orders.create'],
    }))
    .mockRejectedValueOnce(new Error('Lost response'))
    .mockResolvedValueOnce(undefined)
  render(<BillsWorkspace />)
  fireEvent.click(await screen.findByRole('button', { name: /7.*T4/ }))
  fireEvent.click(
    await screen.findByRole('button', { name: 'Log dish remake' }),
  )
  const retry = await screen.findByRole('button', { name: 'Retry dish remake' })
  expect(
    screen.getByRole('button', { name: 'Log service request' }),
  ).toBeDisabled()
  fireEvent.click(retry)
  expect(await screen.findByText('Dish remake logged.')).toBeVisible()
  expect(api.staffRequest.mock.calls.slice(1)).toEqual(
    Array(2).fill([
      '/restaurants/test/orders/order-7/table-incidents',
      'POST',
      { kind: 'remake' },
      undefined,
      { 'Idempotency-Key': 'key-1' },
    ]),
  )
})
