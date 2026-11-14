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
      created_at: '2026-11-14T09:00:00Z',
    },
    {
      order_id: 'order-8',
      display_number: '8',
      channel: 'dine_in',
      table_label: 'T9',
      total: usd('13.00'),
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
  await screen.findByText('2 × Hummus')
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
  await screen.findByText('2 × Hummus')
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
  await screen.findByText('2 × Hummus')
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
