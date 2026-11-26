import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import i18n from '../i18n'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { ShiftBriefWorkspace } from './ShiftBriefWorkspace'

const api = vi.hoisted(() => ({
  restoreSession: vi.fn(),
  staffRequest: vi.fn(),
}))
vi.mock('../api/staff', () => ({ ...api, tenantPath: '/restaurants/test' }))
const fixture = {
  restaurant_name: 'Synthetic restaurant',
  business_date: '2026-11-24',
  timezone: 'Asia/Beirut',
  generated_at: '2026-11-25T07:00:00Z',
  missing_inputs: ['Demand forecast', 'Prep quantities'],
  notes: ['On-demand only.'],
  sales: {
    status: 'ok',
    rows: [
      {
        label: 'USD',
        measures: [
          { name: 'net_sales', value: '22.25' },
          { name: 'orders', value: '2' },
          { name: 'discounts', value: '1.75' },
        ],
      },
    ],
    interpretation: {
      notes: ['Tips excluded.'],
      period: { description: 'Yesterday 04:00 to 04:00' },
    },
  },
  sold_out: {
    rows: [
      {
        label: 'Synthetic hummus',
        measures: [{ name: 'hours_sold_out', value: '3.50' }],
      },
    ],
    interpretation: { notes: [] },
  },
  price_rise_count: 1,
  price_rises: [
    {
      source_id: 7,
      name: 'Tahini',
      old_unit_cost: '0.123456',
      new_unit_cost: '0.234567',
      currency: 'USD',
      base_unit: 'g',
    },
  ],
}
beforeEach(async () => {
  await i18n.changeLanguage('en')
  vi.resetAllMocks()
  api.restoreSession.mockResolvedValue({})
  api.staffRequest.mockResolvedValue(fixture)
})
afterEach(cleanup)

test('shows exact server figures and explicitly missing forecast inputs', async () => {
  render(<ShiftBriefWorkspace />)
  expect(await screen.findByText(/USD\s*22.25/)).toBeInTheDocument()
  expect(screen.getByText(/Unavailable: Demand forecast/)).toBeInTheDocument()
  expect(
    screen.getByRole('region', { name: 'Ingredient price rises' }),
  ).toHaveTextContent('0.123456 → 0.234567 USD/g')
  expect(
    screen.getByRole('region', { name: 'Sold out yesterday' }),
  ).toHaveTextContent('3.5 hours')
  expect(api.staffRequest).toHaveBeenCalledWith(
    '/restaurants/test/insights/brief',
    'GET',
    undefined,
    expect.any(AbortSignal),
  )
})

test('omits empty event sections without inventing zero sales', async () => {
  api.staffRequest.mockResolvedValue({
    ...fixture,
    sales: { ...fixture.sales, status: 'unavailable', rows: [] },
    price_rises: [],
    sold_out: { ...fixture.sold_out, rows: [] },
  })
  render(<ShiftBriefWorkspace />)
  expect(
    await screen.findByText('No orders were placed in this period.'),
  ).toBeInTheDocument()
  expect(
    screen.queryByRole('region', { name: 'Ingredient price rises' }),
  ).not.toBeInTheDocument()
  expect(
    screen.queryByRole('region', { name: 'Sold out yesterday' }),
  ).not.toBeInTheDocument()
})

test('a session change clears the previous brief when access is refused', async () => {
  render(<ShiftBriefWorkspace />)
  await screen.findByText(/USD\s*22.25/)
  api.staffRequest.mockRejectedValue(new Error('Report access required'))
  fireEvent(window, new Event('staff-session-changed'))
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Report access required',
  )
  expect(screen.queryByText(/USD\s*22.25/)).not.toBeInTheDocument()
})

test('a late response from the previous session cannot restore its brief', async () => {
  let finish: (value: unknown) => void = () => {}
  api.staffRequest.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve
      }),
  )
  render(<ShiftBriefWorkspace />)
  await waitFor(() => expect(api.staffRequest).toHaveBeenCalledTimes(1))
  api.staffRequest.mockRejectedValue(new Error('Report access required'))
  await act(async () => {
    window.dispatchEvent(new Event('staff-session-changed'))
    finish(fixture)
    await Promise.resolve()
  })
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Report access required',
  )
  expect(screen.queryByText(/USD\s*22.25/)).not.toBeInTheDocument()
})

test('Arabic brief labels and RTL, French labels, and plural forms render', async () => {
  await i18n.changeLanguage('ar')
  const { container } = render(<ShiftBriefWorkspace />)
  expect(await screen.findByText('أمس')).toBeInTheDocument()
  expect(screen.getByText('تحديث الموجز')).toBeInTheDocument()
  expect(container.firstElementChild).toHaveAttribute('dir', 'rtl')
  expect(screen.getByRole('region', { name: 'أرقام الأمس' })).toHaveTextContent(
    'طلبان',
  )
  await act(async () => {
    await i18n.changeLanguage('fr')
  })
  expect(screen.getByText('Hier')).toBeInTheDocument()
})

test('collapsed brief chooses the longest sold-out dish and shows current outages', async () => {
  api.staffRequest.mockResolvedValue({
    ...fixture,
    still_sold_out: ['Zaatar'],
    sold_out: {
      ...fixture.sold_out,
      rows: [
        {
          label: 'Alphabetical first',
          measures: [{ name: 'hours_sold_out', value: '1.00' }],
        },
        {
          label: 'Zaatar',
          measures: [{ name: 'hours_sold_out', value: '9.00' }],
        },
      ],
    },
  })
  render(<ShiftBriefWorkspace />)
  const region = await screen.findByRole('region', {
    name: 'Sold out yesterday',
  })
  expect(region).toHaveTextContent('Zaatar · 9 hours')
  expect(region).toHaveTextContent('Still sold out now: Zaatar')
  expect(region).not.toHaveTextContent('Alphabetical first')
})
