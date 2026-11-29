import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react'
import i18n from '../i18n'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { ApiFailure } from '../api/restaurant'
import { GiveawaysWorkspace } from './GiveawaysWorkspace'

const api = vi.hoisted(() => ({ staffRequest: vi.fn() }))
vi.mock('../api/staff', () => ({ ...api, tenantPath: '/restaurants/test' }))

const period = {
  start_date: '2026-11-13',
  end_date: '2026-11-13',
  starts_at: '2026-11-13T02:00:00Z',
  ends_at: '2026-11-14T02:00:00Z',
  description: 'the dates asked for',
}
const missing = (category: string) => ({
  category,
  status: 'not_recorded',
  amount: null,
  share_of_sales_percent: null,
})
const service = (
  name: string,
  amount: string,
  share: string,
  discounts: number,
  orders: number,
) => ({
  service: name,
  amount,
  share_of_sales_percent: share,
  discounts,
  orders,
})
const report = {
  period,
  defaults_applied: [],
  currencies: [
    {
      currency: 'USD',
      orders: 3,
      gross_sales: '33.00',
      total_given_away: '4.25',
      share_of_sales_percent: '12.88',
      categories: [
        {
          category: 'discounts',
          status: 'ok',
          amount: '4.25',
          share_of_sales_percent: '12.88',
        },
        missing('voids'),
        missing('comps'),
        missing('refunds'),
      ],
      by_reason: [
        {
          reason_id: 'wait',
          reason_label: 'Long wait',
          amount: '2.25',
          share_of_sales_percent: '6.82',
          discounts: 2,
          orders: 2,
        },
        {
          reason_id: 'regular',
          reason_label: 'Regular guest',
          amount: '2.00',
          share_of_sales_percent: '6.06',
          discounts: 1,
          orders: 1,
        },
      ],
      by_service: [
        service('morning', '0.00', '0.00', 0, 0),
        service('lunch', '1.25', '3.79', 1, 1),
        service('evening', '3.00', '9.09', 2, 2),
      ],
      by_item: [
        {
          menu_item_id: 'fattoush',
          item_label: 'Fattoush',
          amount: '4.15',
          share_of_sales_percent: '12.58',
          lines: 2,
          orders: 2,
        },
        {
          menu_item_id: null,
          item_label: 'Not allocated',
          amount: '0.10',
          share_of_sales_percent: '0.30',
          lines: 0,
          orders: 1,
        },
      ],
    },
  ],
  notes: ['Only discounts are recorded today.'],
}
const record = (
  id: string,
  number: number,
  amount: string,
  reason: string,
) => ({
  discount_id: id,
  order_id: `order-${id}`,
  business_date: '2026-11-13',
  display_number: number,
  channel: 'takeaway',
  reason_id: reason === 'Long wait' ? 'wait' : 'regular',
  reason_label: reason,
  kind: 'amount',
  percent: null,
  amount,
  currency: 'USD',
  applied_at: '2026-11-13T10:00:00Z',
})

beforeEach(async () => {
  await i18n.changeLanguage('en')
  vi.resetAllMocks()
  HTMLDialogElement.prototype.showModal = vi.fn(function (
    this: HTMLDialogElement,
  ) {
    this.setAttribute('open', '')
  })
  HTMLDialogElement.prototype.close = vi.fn(function (this: HTMLDialogElement) {
    this.removeAttribute('open')
  })
})
afterEach(cleanup)

test('shows the four categories, missing ones as not recorded, and reasons', async () => {
  api.staffRequest.mockResolvedValueOnce(report)
  render(<GiveawaysWorkspace />)

  expect(
    await screen.findByRole('heading', { name: /Given away: USD\s4\.25/ }),
  ).toHaveTextContent('12.88% of gross sales')
  const categories = screen.getByRole('table', {
    name: 'What was given away in USD',
  })
  const rows = within(categories).getAllByRole('row').slice(1)
  expect(rows.map((row) => row.textContent)).toEqual([
    expect.stringMatching(/^DiscountsUSD\s4\.2512\.88%/),
    expect.stringContaining('VoidsNot recorded yet'),
    expect.stringContaining('CompsNot recorded yet'),
    expect.stringContaining('RefundsNot recorded yet'),
  ])
  expect(categories).not.toHaveTextContent(/USD\s0\.00/)
  const reasons = screen.getByRole('table', {
    name: 'Discounts by reason in USD',
  })
  expect(reasons).toHaveTextContent(/Long waitUSD\s2\.256\.82%2 discounts on 2/)
  expect(api.staffRequest).toHaveBeenCalledWith(
    '/restaurants/test/insights/giveaways?',
    'GET',
    undefined,
    expect.any(AbortSignal),
  )
})

test('a reason opens its own records for the same period and they reconcile', async () => {
  api.staffRequest.mockResolvedValueOnce(report).mockResolvedValueOnce({
    period,
    reason_id: 'wait',
    record_count: 2,
    totals: [{ currency: 'USD', amount: '2.25' }],
    offset: 0,
    next_offset: null,
    records: [
      record('a', 1, '1.25', 'Long wait'),
      record('b', 2, '1.00', 'Long wait'),
    ],
  })
  render(<GiveawaysWorkspace />)
  const reasons = await screen.findByRole('table', {
    name: 'Discounts by reason in USD',
  })
  fireEvent.click(
    within(within(reasons).getAllByRole('row')[1]).getByRole('button', {
      name: 'View records',
    }),
  )

  const drawer = await screen.findByRole('dialog')
  expect(
    await within(drawer).findByText(
      'These records sum to USD 2.25, the figure shown (USD 2.25).',
    ),
  ).toBeVisible()
  expect(drawer).toHaveTextContent(
    'Order #1 · 2026-11-13 · USD 1.25 · Long wait',
  )
  expect(api.staffRequest).toHaveBeenLastCalledWith(
    '/restaurants/test/insights/giveaways/discounts?start_date=2026-11-13&end_date=2026-11-13&offset=0&limit=50&reason_id=wait',
    'GET',
    undefined,
    expect.any(AbortSignal),
  )
})

test('a long period explains the 31-day evidence limit', async () => {
  api.staffRequest.mockRejectedValueOnce(
    new ApiFailure(422, 'period_too_long', 'At most 31 business days.'),
  )
  render(<GiveawaysWorkspace />)

  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Choose at most 31 business days',
  )
})

test('chosen dates are sent only when applied', async () => {
  api.staffRequest.mockResolvedValue(report)
  render(<GiveawaysWorkspace />)
  await screen.findByRole('heading', { name: /Given away/ })
  fireEvent.change(screen.getByLabelText('From'), {
    target: { value: '2026-11-01' },
  })
  fireEvent.change(screen.getByLabelText('To'), {
    target: { value: '2026-11-13' },
  })
  expect(api.staffRequest).toHaveBeenCalledTimes(1)

  fireEvent.click(screen.getByRole('button', { name: 'Show' }))

  await screen.findByRole('heading', { name: /Given away/ })
  expect(api.staffRequest).toHaveBeenLastCalledWith(
    '/restaurants/test/insights/giveaways?start_date=2026-11-01&end_date=2026-11-13',
    'GET',
    undefined,
    expect.any(AbortSignal),
  )
})

test('records that no longer match the figure are flagged, not claimed to match', async () => {
  api.staffRequest.mockResolvedValueOnce(report).mockResolvedValueOnce({
    period,
    reason_id: 'wait',
    record_count: 3,
    totals: [{ currency: 'USD', amount: '3.25' }],
    offset: 0,
    next_offset: null,
    records: [record('a', 1, '1.25', 'Long wait')],
  })
  render(<GiveawaysWorkspace />)
  const reasons = await screen.findByRole('table', {
    name: 'Discounts by reason in USD',
  })
  fireEvent.click(
    within(within(reasons).getAllByRole('row')[1]).getByRole('button', {
      name: 'View records',
    }),
  )

  const drawer = await screen.findByRole('dialog')
  expect(await within(drawer).findByRole('alert')).toHaveTextContent(
    /now sum to USD\s3\.25, the report showed USD\s2\.25/,
  )
  expect(drawer).not.toHaveTextContent('the figure shown')
})

test('a period with no discounts opens an empty, reconciled list', async () => {
  const none = {
    ...report,
    currencies: [
      {
        ...report.currencies[0],
        total_given_away: '0.00',
        share_of_sales_percent: '0.00',
        categories: [
          {
            category: 'discounts',
            status: 'ok',
            amount: '0.00',
            share_of_sales_percent: '0.00',
          },
          ...report.currencies[0].categories.slice(1),
        ],
        by_reason: [],
        by_service: ['morning', 'lunch', 'evening'].map((name) =>
          service(name, '0.00', '0.00', 0, 0),
        ),
        by_item: [],
      },
    ],
  }
  api.staffRequest.mockResolvedValueOnce(none).mockResolvedValueOnce({
    period,
    reason_id: null,
    record_count: 0,
    totals: [],
    offset: 0,
    next_offset: null,
    records: [],
  })
  render(<GiveawaysWorkspace />)
  const [total] = await screen.findAllByRole('button', {
    name: 'View records',
  })
  fireEvent.click(total)

  const drawer = await screen.findByRole('dialog')
  expect(
    await within(drawer).findByText(
      'No discounts were recorded in this period.',
    ),
  ).toBeVisible()
  expect(drawer).toHaveTextContent(
    /These records sum to USD\s0\.00, the figure shown \(USD\s0\.00\)\./,
  )
})

test('records that change between pages are not shown as reconciled', async () => {
  const many = (count: number, start: number) =>
    Array.from({ length: count }, (_, i) =>
      record(`r${start + i}`, start + i, '0.04', 'Long wait'),
    )
  api.staffRequest
    .mockResolvedValueOnce(report)
    .mockResolvedValueOnce({
      period,
      reason_id: 'wait',
      record_count: 51,
      totals: [{ currency: 'USD', amount: '2.25' }],
      offset: 0,
      next_offset: 50,
      records: many(50, 1),
    })
    .mockResolvedValueOnce({
      period,
      reason_id: 'wait',
      record_count: 52,
      totals: [{ currency: 'USD', amount: '4.75' }],
      offset: 50,
      next_offset: null,
      records: many(2, 51),
    })
  render(<GiveawaysWorkspace />)
  const reasons = await screen.findByRole('table', {
    name: 'Discounts by reason in USD',
  })
  fireEvent.click(
    within(within(reasons).getAllByRole('row')[1]).getByRole('button', {
      name: 'View records',
    }),
  )
  const drawer = await screen.findByRole('dialog')
  expect(
    await within(drawer).findByText(/These records sum to USD\s2\.25/),
  ).toBeVisible()

  fireEvent.click(
    within(drawer).getByRole('button', { name: 'Load more records' }),
  )

  expect(
    await within(drawer).findByText(/changed while their pages were loading/),
  ).toBeVisible()
  expect(drawer).not.toHaveTextContent('the figure shown')
  expect(
    within(drawer).queryByRole('button', { name: 'Load more records' }),
  ).toBeNull()
})

test('shows discounts by service and by item, each adding up to the total', async () => {
  api.staffRequest.mockResolvedValueOnce(report)
  render(<GiveawaysWorkspace />)

  const services = await screen.findByRole('table', {
    name: 'Discounts by service in USD',
  })
  expect(
    within(services)
      .getAllByRole('row')
      .slice(1)
      .map((row) => row.textContent),
  ).toEqual([
    expect.stringMatching(
      /^Morning \(04:00–12:00\)USD\s0\.000\.00%0 discounts/,
    ),
    expect.stringMatching(
      /^Lunch \(12:00–17:00\)USD\s1\.253\.79%1 discount on 1/,
    ),
    expect.stringMatching(
      /^Evening \(17:00–04:00\)USD\s3\.009\.09%2 discounts/,
    ),
  ])
  const items = screen.getByRole('table', { name: 'Discounts by item in USD' })
  expect(items).toHaveTextContent(/FattoushUSD\s4\.1512\.58%2 lines on 2/)
  expect(items).toHaveTextContent(
    /Not allocated \(order lines worth nothing\)USD\s0\.100\.30%0 lines on 1/,
  )
})

test('a service opens its discounts for the same period and they reconcile', async () => {
  api.staffRequest.mockResolvedValueOnce(report).mockResolvedValueOnce({
    period,
    reason_id: null,
    service: 'lunch',
    record_count: 1,
    totals: [{ currency: 'USD', amount: '1.25' }],
    offset: 0,
    next_offset: null,
    records: [{ ...record('a', 1, '1.25', 'Long wait'), service: 'lunch' }],
  })
  render(<GiveawaysWorkspace />)
  const services = await screen.findByRole('table', {
    name: 'Discounts by service in USD',
  })
  fireEvent.click(
    within(within(services).getAllByRole('row')[2]).getByRole('button', {
      name: 'View records',
    }),
  )

  const drawer = await screen.findByRole('dialog')
  expect(
    await within(drawer).findByText(
      'These records sum to USD 1.25, the figure shown (USD 1.25).',
    ),
  ).toBeVisible()
  expect(api.staffRequest).toHaveBeenLastCalledWith(
    '/restaurants/test/insights/giveaways/discounts?start_date=2026-11-13&end_date=2026-11-13&offset=0&limit=50&service=lunch',
    'GET',
    undefined,
    expect.any(AbortSignal),
  )
})

const share = (id: string, number: number, value: string, of: string) => ({
  discount_id: id,
  order_id: `order-${id}`,
  business_date: '2026-11-13',
  display_number: number,
  order_item_id: `line-${id}`,
  menu_item_id: 'fattoush',
  item_label: 'Fattoush',
  quantity: 2,
  line_value: '16.00',
  order_value: '20.00',
  discount_amount: of,
  share: value,
  currency: 'USD',
  reason_label: 'Long wait',
})

test('an item opens the line shares behind it and they reconcile', async () => {
  api.staffRequest.mockResolvedValueOnce(report).mockResolvedValueOnce({
    period,
    menu_item_id: 'fattoush',
    unallocated: false,
    record_count: 2,
    totals: [{ currency: 'USD', amount: '4.15' }],
    offset: 0,
    next_offset: null,
    records: [share('a', 12, '0.34', '1.00'), share('b', 13, '3.81', '4.25')],
  })
  render(<GiveawaysWorkspace />)
  const items = await screen.findByRole('table', {
    name: 'Discounts by item in USD',
  })
  fireEvent.click(
    within(within(items).getAllByRole('row')[1]).getByRole('button', {
      name: 'View records',
    }),
  )

  const drawer = await screen.findByRole('dialog')
  expect(
    await within(drawer).findByText(
      'These records sum to USD 4.15, the figure shown (USD 4.15).',
    ),
  ).toBeVisible()
  expect(drawer).toHaveTextContent(
    /Order #12 · 2026-11-13 · Fattoush × 2 · USD\s0\.34 of USD\s1\.00/,
  )
  expect(api.staffRequest).toHaveBeenLastCalledWith(
    '/restaurants/test/insights/giveaways/item-shares?start_date=2026-11-13&end_date=2026-11-13&offset=0&limit=50&menu_item_id=fattoush',
    'GET',
    undefined,
    expect.any(AbortSignal),
  )
})

test('the not allocated item opens its discounts and flags a changed sum', async () => {
  api.staffRequest.mockResolvedValueOnce(report).mockResolvedValueOnce({
    period,
    menu_item_id: null,
    unallocated: true,
    record_count: 2,
    totals: [{ currency: 'USD', amount: '0.30' }],
    offset: 0,
    next_offset: null,
    records: [
      { ...share('a', 4, '0.10', '0.10'), order_item_id: null, quantity: null },
      { ...share('b', 5, '0.20', '0.20'), order_item_id: null, quantity: null },
    ],
  })
  render(<GiveawaysWorkspace />)
  const items = await screen.findByRole('table', {
    name: 'Discounts by item in USD',
  })
  fireEvent.click(
    within(within(items).getAllByRole('row')[2]).getByRole('button', {
      name: 'View records',
    }),
  )

  const drawer = await screen.findByRole('dialog')
  expect(await within(drawer).findByRole('alert')).toHaveTextContent(
    /now sum to USD\s0\.30, the report showed USD\s0\.10/,
  )
  expect(drawer).toHaveTextContent(
    /Order #4 · 2026-11-13 · Not allocated \(order lines worth nothing\) · USD\s0\.10 of USD\s0\.10/,
  )
  expect(api.staffRequest).toHaveBeenLastCalledWith(
    '/restaurants/test/insights/giveaways/item-shares?start_date=2026-11-13&end_date=2026-11-13&offset=0&limit=50&unallocated=true',
    'GET',
    undefined,
    expect.any(AbortSignal),
  )
})
