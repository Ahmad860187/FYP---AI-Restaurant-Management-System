import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { ApiFailure } from '../api/restaurant'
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
})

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
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'The discount was not confirmed',
  )
  fireEvent.click(screen.getByRole('button', { name: 'Confirm discount' }))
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
