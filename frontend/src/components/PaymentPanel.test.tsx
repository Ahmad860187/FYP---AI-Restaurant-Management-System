import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Bill } from '../api/bills'
import { ApiFailure } from '../api/restaurant'
import { resetAttempts } from '../domain/attempts'
import { PaymentPanel } from './PaymentPanel'
import { Receipt } from './Receipt'

const api = vi.hoisted(() => ({ takePayment: vi.fn() }))
vi.mock('../api/bills', () => ({ takePayment: api.takePayment }))

// Intl puts a no-break space between the currency code and the amount.
const plain = (text: string) => text.replace(/\u00a0/g, ' ')
const usd = (amount: string) => ({ amount, currency: 'USD' as const })
const lbp = (amount: string) => ({ amount, currency: 'LBP' as const })
const rate = { lbp_per_usd: '89500', valid_from: '2026-11-14T08:00:00Z' }
const cardPayment: Bill['payments'][number] = {
  id: 'p1',
  method: 'card',
  tendered: usd('20.00'),
  exchange_rate: null,
  applied: usd('20.00'),
  change: usd('0.00'),
  recorded_by: 'test.owner',
  created_at: '2026-11-14T10:00:00Z',
}
const cashPayment: Bill['payments'][number] = {
  id: 'p2',
  method: 'cash',
  tendered: lbp('1200000.00'),
  exchange_rate: '89500',
  applied: usd('13.00'),
  change: lbp('36500.00'),
  recorded_by: 'test.owner',
  created_at: '2026-11-14T10:01:00Z',
}

// Server-computed figures for 33.00 USD at 89,500 LBP per USD, after each payment.
const AFTER = {
  0: { paid: '0.00', balance: '33.00', other: '2953500.00' },
  1: { paid: '20.00', balance: '13.00', other: '1163500.00' },
  2: { paid: '33.00', balance: '0.00', other: '0.00' },
} as const

function bill(payments: Bill['payments'] = []): Bill {
  const figures = AFTER[payments.length as 0 | 1 | 2]
  return {
    order_id: 'order-9',
    display_number: '9',
    channel: 'dine_in',
    table_label: 'T2',
    lines: [
      {
        id: 'line',
        menu_item_id: 'chicken',
        name: 'Lemon herb chicken',
        quantity: 2,
        notes: null,
        unit_price: usd('16.50'),
        line_total: usd('33.00'),
        status: 'served',
      },
    ],
    subtotal: usd('33.00'),
    discounts: [],
    discount_total: usd('0.00'),
    total: usd('33.00'),
    payments,
    paid: usd(figures.paid),
    balance: usd(figures.balance),
    status: figures.balance === '0.00' ? 'closed' : 'open',
    exchange_rate: rate,
    balance_in_other_currency: lbp(figures.other),
    created_at: '2026-11-14T09:00:00Z',
  }
}

beforeEach(() => {
  api.takePayment.mockReset()
  vi.stubGlobal('crypto', {
    randomUUID: vi
      .fn()
      .mockReturnValueOnce('key-1')
      .mockReturnValueOnce('key-2'),
  })
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  resetAttempts()
})

test('the remaining balance is reported after each payment of a mixed bill', async () => {
  const onRecorded = vi.fn()
  api.takePayment
    .mockResolvedValueOnce(bill([cardPayment]))
    .mockResolvedValueOnce(bill([cardPayment, cashPayment]))
  const { rerender } = render(
    <PaymentPanel bill={bill()} onRecorded={onRecorded} />,
  )
  fireEvent.click(screen.getByRole('button', { name: 'Card' }))
  fireEvent.change(screen.getByLabelText('Amount handed over (USD)'), {
    target: { value: '20.00' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Record payment' }))
  await vi.waitFor(() => expect(onRecorded).toHaveBeenCalledTimes(1))
  expect(onRecorded.mock.lastCall?.[0]).toEqual(bill([cardPayment]))
  expect(plain(onRecorded.mock.lastCall?.[1])).toBe(
    'Payment recorded. Still owed: USD 13.00',
  )

  rerender(<PaymentPanel bill={bill([cardPayment])} onRecorded={onRecorded} />)
  fireEvent.click(screen.getByRole('button', { name: 'Cash' }))
  fireEvent.click(screen.getByRole('button', { name: 'LBP' }))
  // The exact amount in LBP comes from the server, not from client arithmetic.
  expect(
    screen.getByRole('button', { name: /^Exact: LBP\s1,163,500\.00$/ }),
  ).toBeVisible()
  fireEvent.change(screen.getByLabelText('Amount handed over (LBP)'), {
    target: { value: '1200000.00' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Record payment' }))
  await vi.waitFor(() => expect(onRecorded).toHaveBeenCalledTimes(2))
  expect(plain(onRecorded.mock.lastCall?.[1])).toBe(
    'Paid in full. Give back LBP 36,500.00.',
  )
  expect(api.takePayment.mock.calls).toEqual([
    ['order-9', { method: 'card', currency: 'USD', amount: '20.00' }, 'key-1'],
    [
      'order-9',
      { method: 'cash', currency: 'LBP', amount: '1200000.00' },
      'key-2',
    ],
  ])
})

test('a retried payment reuses its key so it is charged once', async () => {
  api.takePayment
    .mockRejectedValueOnce(new TypeError('Failed to fetch'))
    .mockResolvedValueOnce(bill([cardPayment]))
  render(<PaymentPanel bill={bill()} onRecorded={vi.fn()} />)
  fireEvent.change(screen.getByLabelText('Amount handed over (USD)'), {
    target: { value: '20.00' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Record payment' }))
  expect(await screen.findByText(/The payment was not confirmed/)).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Retry payment' }))
  await vi.waitFor(() => expect(api.takePayment).toHaveBeenCalledTimes(2))
  expect(api.takePayment.mock.calls.map((call) => call[2])).toEqual([
    'key-1',
    'key-1',
  ])
})

test('the receipt prints the rate used by each other-currency payment', () => {
  const { container } = render(
    <Receipt bill={bill([cardPayment, cashPayment])} />,
  )
  // Hidden on screen, shown by the print stylesheet.
  const receipt = container.querySelector('section.bills-receipt')!
  expect(receipt).toHaveAttribute('hidden')
  expect(receipt).toHaveTextContent('Rate: 1 USD = 89,500 LBP')
  expect(plain(receipt.textContent ?? '')).toContain('Change: LBP 36,500.00')
  expect(receipt).toHaveTextContent('Paid in full')
  // The USD card payment needs no rate line.
  expect(receipt.textContent?.match(/Rate:/g)).toHaveLength(1)
})

test('an unconfirmed payment keeps its key when the cashier leaves the bill and comes back', async () => {
  // The first payment reached the server but its answer was lost.
  api.takePayment
    .mockRejectedValueOnce(new TypeError('Failed to fetch'))
    .mockResolvedValueOnce(bill([cardPayment]))
  const first = render(<PaymentPanel bill={bill()} onRecorded={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Card' }))
  fireEvent.change(screen.getByLabelText('Amount handed over (USD)'), {
    target: { value: '20.00' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Record payment' }))
  await screen.findByText(/The payment was not confirmed/)
  // Switching bills unmounts this panel; another bill's panel is unaffected.
  first.unmount()
  const other = render(
    <PaymentPanel
      bill={{ ...bill(), order_id: 'order-10' }}
      onRecorded={vi.fn()}
    />,
  )
  expect(
    screen.getByRole('button', { name: 'Record payment' }),
  ).toBeInTheDocument()
  other.unmount()

  const onRecorded = vi.fn()
  render(<PaymentPanel bill={bill()} onRecorded={onRecorded} />)
  expect(
    screen.getByText(/A payment on this bill was sent but not confirmed/),
  ).toBeVisible()
  // Nothing new can be taken until that payment is retried.
  expect(screen.getByLabelText('Amount handed over (USD)')).toHaveValue('20.00')
  expect(screen.getByLabelText('Amount handed over (USD)')).toBeDisabled()
  expect(screen.getByRole('button', { name: 'Card' })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  fireEvent.click(screen.getByRole('button', { name: 'Retry payment' }))
  await vi.waitFor(() => expect(onRecorded).toHaveBeenCalledTimes(1))
  expect(api.takePayment.mock.calls).toEqual([
    ['order-9', { method: 'card', currency: 'USD', amount: '20.00' }, 'key-1'],
    ['order-9', { method: 'card', currency: 'USD', amount: '20.00' }, 'key-1'],
  ])
  expect(
    screen.queryByText(/A payment on this bill was sent but not confirmed/),
  ).not.toBeInTheDocument()
})

test('a refused payment is settled, so a corrected one gets a new key', async () => {
  api.takePayment
    .mockRejectedValueOnce(
      new ApiFailure(409, 'payment_exceeds_balance', 'Too much on card.'),
    )
    .mockResolvedValueOnce(bill([cardPayment]))
  render(<PaymentPanel bill={bill()} onRecorded={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Card' }))
  fireEvent.change(screen.getByLabelText('Amount handed over (USD)'), {
    target: { value: '40.00' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Record payment' }))
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Too much on card.',
  )
  fireEvent.change(screen.getByLabelText('Amount handed over (USD)'), {
    target: { value: '20.00' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Record payment' }))
  await vi.waitFor(() => expect(api.takePayment).toHaveBeenCalledTimes(2))
  expect(api.takePayment.mock.calls.map((call) => call[2])).toEqual([
    'key-1',
    'key-2',
  ])
})

test('explicit tip survives an uncertain retry with the original total and key', async () => {
  const updated = { ...bill([cardPayment]), tip_total: usd('5.00') }
  api.takePayment
    .mockRejectedValueOnce(new TypeError('Network failed'))
    .mockResolvedValueOnce(updated)
  render(<PaymentPanel bill={bill()} onRecorded={vi.fn()} />)
  fireEvent.change(screen.getByLabelText('Tip included (USD)'), {
    target: { value: '5.00' },
  })
  fireEvent.change(screen.getByLabelText('Amount handed over (USD)'), {
    target: { value: '25.00' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Record payment' }))
  await screen.findByRole('button', { name: 'Retry payment' })
  fireEvent.click(screen.getByRole('button', { name: 'Retry payment' }))
  await vi.waitFor(() => expect(api.takePayment).toHaveBeenCalledTimes(2))
  expect(api.takePayment.mock.calls[0]).toEqual([
    'order-9',
    { method: 'cash', currency: 'USD', amount: '25.00', tip: '5.00' },
    'key-1',
  ])
  expect(api.takePayment.mock.calls[1]).toEqual(api.takePayment.mock.calls[0])
})

test('a settled bill accepts an explicit tip without requiring a new bill payment', async () => {
  const settled = bill([cardPayment, cashPayment])
  api.takePayment.mockResolvedValue({ ...settled, tip_total: usd('3.00') })
  const onRecorded = vi.fn()
  render(<PaymentPanel bill={settled} onRecorded={onRecorded} />)
  expect(screen.getByRole('button', { name: 'Record tip' })).toBeDisabled()
  fireEvent.change(screen.getByLabelText('Tip included (USD)'), {
    target: { value: '3.00' },
  })
  expect(screen.getByLabelText('Amount handed over (USD)')).toHaveValue('3.00')
  fireEvent.click(screen.getByRole('button', { name: 'Record tip' }))
  await vi.waitFor(() => expect(onRecorded).toHaveBeenCalledTimes(1))
  expect(api.takePayment.mock.calls[0][1]).toEqual({
    method: 'cash',
    currency: 'USD',
    amount: '3.00',
    tip: '3.00',
  })
})

test('exact payment includes the explicit tip using decimal-safe arithmetic', () => {
  render(<PaymentPanel bill={bill()} onRecorded={vi.fn()} />)
  fireEvent.change(screen.getByLabelText('Tip included (USD)'), {
    target: { value: '2.35' },
  })
  fireEvent.click(screen.getByRole('button', { name: /Exact/ }))
  expect(screen.getByLabelText('Amount handed over (USD)')).toHaveValue('35.35')
})

test('receipt displays tips separately from the bill balance', () => {
  const tipped = { ...cardPayment, tip: usd('2.00') }
  render(<Receipt bill={{ ...bill([tipped]), tip_total: usd('2.00') }} />)
  expect(screen.getByText('Tips (separate from bill)')).toBeInTheDocument()
  expect(screen.getByText(/Includes tip:/)).toBeInTheDocument()
})
