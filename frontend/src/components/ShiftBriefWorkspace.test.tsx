import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import i18n from '../i18n'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { ShiftBriefWorkspace } from './ShiftBriefWorkspace'
import { ApiFailure } from '../api/restaurant'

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
    evidence: {
      recompute: {
        metric: 'sales_summary',
        period: { start_date: '2026-11-24', end_date: '2026-11-24' },
      },
      record_count: 2,
    },
    status: 'ok',
    rows: [
      {
        label: 'USD',
        measures: [
          { name: 'net_sales', value: '22.25', unit: 'USD' },
          { name: 'orders', value: '2', unit: 'orders' },
          { name: 'discounts', value: '1.75', unit: 'USD' },
        ],
      },
    ],
    interpretation: {
      notes: ['Tips excluded.'],
      filters: { channel: 'all' },
      period: { description: 'Yesterday 04:00 to 04:00' },
    },
  },
  sold_out: {
    evidence: {
      recompute: {
        metric: 'sold_out_time',
        period: { start_date: '2026-11-24', end_date: '2026-11-24' },
      },
      record_count: 1,
    },
    rows: [
      {
        label: 'Synthetic hummus',
        measures: [{ name: 'hours_sold_out', value: '3.50', unit: 'hours' }],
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
      rise_percent: '90.00',
      dishes: [{ menu_item_id: 'dish-1', name: 'Hummus plate' }],
    },
  ],
}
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
  api.restoreSession.mockResolvedValue({})
  api.staffRequest.mockResolvedValue(fixture)
})
afterEach(cleanup)

test('shows estimated demand, prep, and recorded handoff in the scheduled brief', async () => {
  const forecast = {
    expected_orders: 1,
    orders_by_date: { '2026-11-18': 1, '2026-11-11': 1, '2026-11-04': 0 },
  }
  const basis = {
    dates: ['2026-11-11'],
    sold_out_dates: ['2026-11-04'],
    typical_quantity: 6,
    bookings_raised_quantity: false,
    bookings_ignored: false,
  }
  const order = {
    id: 'order-1',
    business_date: '2026-11-11',
    display_number: 29,
    placed_at: '2026-11-11T06:30:00Z',
    channel: 'takeaway',
  }
  api.staffRequest.mockResolvedValueOnce({
    ...fixture,
    missing_inputs: [],
    next_shift: { starts_at: '2026-11-25T07:30:00Z' },
    prep: {
      today: '2026-11-24',
      business_date: '2026-11-25',
      demand: { morning: forecast },
      rows: [
        {
          item_id: 'dish-1',
          item: 'Prep test hummus',
          morning: 6,
          lunch: null,
          evening: null,
          basis: { morning: basis },
        },
      ],
    },
    previous_shift: {
      shift: {
        id: 'shift-1',
        starts_at: '2026-11-24T10:00:00Z',
        ends_at: '2026-11-24T21:00:00Z',
      },
      service_notes: [
        {
          id: 'note-1',
          detected_at: '2026-11-24T19:00:00Z',
          slow_tables: 3,
          open_tables: 4,
        },
      ],
      warnings: [
        {
          id: 'warning-1',
          table_label: 'T9',
          item_name: 'Hummus',
          station_name: 'Cold',
          waited_minutes: 30,
          usual_minutes: 15,
          action: 'other',
          acted_at: '2026-11-24T19:15:00Z',
          detected_at: '2026-11-24T19:10:00Z',
          order_item_id: 'order-line-1',
          order: { ...order, display_number: 11, business_date: '2026-11-24' },
        },
      ],
    },
  })
  render(<ShiftBriefWorkspace />)
  expect(await screen.findByText(/Next shift/)).toBeVisible()
  const demand = screen.getByRole('region', { name: 'Demand forecast' })
  expect(within(demand).getByText(/Morning.*1 order/)).toBeVisible()
  const forecastTrigger = within(demand).getByRole('button', {
    name: /View evidence.*Morning/,
  })
  api.staffRequest.mockResolvedValueOnce({
    timezone: 'Asia/Beirut',
    record_count: 2,
    next_offset: null,
    estimate: forecast,
    records: [order, { ...order, id: 'order-2', business_date: '2026-11-18' }],
  })
  fireEvent.click(forecastTrigger)
  let drawer = screen.getByRole('dialog')
  expect(await within(drawer).findByText('0 orders')).toBeVisible()
  expect(api.staffRequest).toHaveBeenLastCalledWith(
    '/restaurants/test/insights/brief/demand-evidence?business_date=2026-11-25&part=morning&as_of=2026-11-24&offset=0&limit=50',
    'GET',
    undefined,
    expect.any(AbortSignal),
  )
  fireEvent.click(
    within(drawer).getByRole('button', { name: 'Close evidence' }),
  )
  expect(forecastTrigger).toHaveFocus()

  fireEvent.click(screen.getByText('Preparation quantities'))
  expect(screen.getByText('Prep test hummus')).toBeVisible()
  const prep = screen.getByRole('region', { name: 'Preparation quantities' })
  fireEvent.click(within(prep).getByText(i18n.t('prep.basis')))
  expect(within(prep).getByText('Nov 11, 2026')).toBeVisible()
  expect(
    within(prep).getByText('Excluded sold-out dates Nov 4, 2026'),
  ).toBeVisible()
  api.staffRequest.mockResolvedValueOnce({
    timezone: 'Asia/Beirut',
    record_count: 1,
    next_offset: null,
    bookings: 0,
    quantity: 6,
    basis,
    stockouts: [],
    records: [{ ...order, dish_quantity: 6 }],
  })
  const prepTrigger = within(prep).getByRole('button', {
    name: /View evidence.*Prep test hummus.*Morning/,
  })
  fireEvent.click(prepTrigger)
  drawer = screen.getByRole('dialog')
  expect(
    await within(drawer).findByText('Suggested portions: 6.'),
  ).toBeVisible()
  expect(within(drawer).getByText(/6 portions of this dish/)).toBeVisible()
  expect(api.staffRequest).toHaveBeenLastCalledWith(
    '/restaurants/test/insights/brief/prep-evidence?business_date=2026-11-25&item_id=dish-1&part=morning&as_of=2026-11-24&offset=0&limit=50',
    'GET',
    undefined,
    expect.any(AbortSignal),
  )
  fireEvent.click(
    within(drawer).getByRole('button', { name: 'Close evidence' }),
  )
  expect(prepTrigger).toHaveFocus()

  fireEvent.click(screen.getByText('Previous shift problems and actions'))
  expect(screen.getByText(/Handled another way/)).toBeVisible()
  const alertTrigger = screen.getByRole('button', { name: /View evidence.*T9/ })
  fireEvent.click(alertTrigger)
  drawer = screen.getByRole('dialog')
  expect(within(drawer).getByText('Order #11')).toBeVisible()
  expect(within(drawer).getByText('Order line order-line-1')).toBeVisible()
  expect(within(drawer).getByText(/Alert warning-1/)).toBeVisible()
  expect(within(drawer).getByText(/Handled another way/)).toBeVisible()
  fireEvent.click(within(drawer).getByRole('button', { name: 'Back to brief' }))
  expect(alertTrigger).toHaveFocus()
  fireEvent.click(
    screen.getByRole('button', { name: /View evidence.*whole restaurant/ }),
  )
  drawer = screen.getByRole('dialog')
  expect(within(drawer).getByText(/Alert note-1/)).toBeVisible()
  expect(within(drawer).getByText(/3 of 4 tables/)).toBeVisible()
  expect(api.staffRequest).toHaveBeenCalledTimes(3)
  expect(screen.queryByText(/^Unavailable:/)).not.toBeInTheDocument()
})

test('labels a shift that started before the brief was generated', async () => {
  api.staffRequest.mockResolvedValue({
    ...fixture,
    next_shift: { starts_at: '2026-11-25T06:50:00Z' },
  })
  render(<ShiftBriefWorkspace />)
  expect(await screen.findByText(/Current shift/)).toBeVisible()
})

test('shows exact server figures and explicitly missing forecast inputs', async () => {
  render(<ShiftBriefWorkspace />)
  expect(await screen.findByText(/USD\s*22.25/)).toBeInTheDocument()
  expect(screen.getByText(/Unavailable: Demand forecast/)).toBeInTheDocument()
  expect(
    screen.getByRole('region', { name: 'Ingredient price rises' }),
  ).toHaveTextContent(
    '0.123456 → 0.234567 USD/g · +90.00% · Affects: Hummus plate',
  )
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

test('a daily sales finding opens the matching-hour order evidence in one action', async () => {
  const finding = {
    hour: 1,
    cause: {
      comparison_date: '2026-11-17',
      contributor_key: 'discounts:USD',
      label: 'Discounts',
      change: '-75.00',
    },
    observed: '25.00',
    expected: '100.00',
    difference: '-75.00',
    lower: '75.00',
    upper: '125.00',
    history: [{ business_date: '2026-11-17', net_sales: '100.00' }],
  }
  const daily = {
    business_date: fixture.business_date,
    timezone: 'Asia/Beirut',
    currency: 'USD',
    status: 'unusual',
    missing_dates: [],
  }
  api.staffRequest
    .mockReset()
    .mockResolvedValueOnce({
      ...fixture,
      daily_findings: { ...daily, findings: [finding] },
    })
    .mockResolvedValueOnce({
      ...daily,
      hour: 1,
      finding,
      record_count: 1,
      next_offset: null,
      records: [
        {
          id: 'order-hour-one',
          business_date: fixture.business_date,
          display_number: 7,
          placed_at: '2026-11-24T23:30:00Z',
          gross_sales: '30.00',
          discounts: '5.00',
          net_sales: '25.00',
          cause_amount: '-5.00',
        },
      ],
    })
  render(<ShiftBriefWorkspace />)
  const region = await screen.findByRole('region', {
    name: 'Unusual hourly sales',
  })
  expect(region).toHaveTextContent('-75.00 USD')
  expect(region).toHaveTextContent(
    'Compared with the same hour on 2026-11-17, Discounts contributed -75.00 USD',
  )
  const button = within(region).getByRole('button', { name: 'View evidence' })
  fireEvent.click(button)
  expect(await screen.findByText('Order #7')).toBeVisible()
  expect(
    screen.getByText(/amount for that contributor is -5.00 USD/),
  ).toBeVisible()
  expect(screen.getByText(/discounts 5.00 USD · net 25.00 USD/)).toBeVisible()
  expect(api.staffRequest).toHaveBeenNthCalledWith(
    2,
    '/restaurants/test/insights/brief/daily-sales-evidence?business_date=2026-11-24&hour=1&offset=0&limit=50',
    'GET',
    undefined,
    expect.any(AbortSignal),
  )
})

test('a session change clears the previous brief when access is refused', async () => {
  render(<ShiftBriefWorkspace />)
  await screen.findByText(/USD\s*22.25/)
  api.staffRequest.mockRejectedValue(
    new ApiFailure(403, 'forbidden', 'Report access required'),
  )
  fireEvent(window, new Event('staff-session-changed'))
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Report access is required.',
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
  api.staffRequest.mockRejectedValue(
    new ApiFailure(403, 'forbidden', 'Report access required'),
  )
  await act(async () => {
    window.dispatchEvent(new Event('staff-session-changed'))
    finish(fixture)
    await Promise.resolve()
  })
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Report access is required.',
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

test.each(['sales', 'sold_out'] as const)(
  'one tap opens %s records with the original dates and paging',
  async (source) => {
    const result = fixture[source]
    const page = {
      rows: result.rows,
      record_count: result.evidence.record_count,
      records: [{ id: 'source-one', values: { net_sales: '22.25' } }],
      next_offset: 50,
    }
    api.staffRequest
      .mockResolvedValueOnce(fixture)
      .mockResolvedValueOnce(page)
      .mockResolvedValueOnce({
        ...page,
        records: [{ id: 'source-two', values: {} }],
        next_offset: null,
      })
    render(<ShiftBriefWorkspace />)
    const buttons = await screen.findAllByRole('button', {
      name: 'View evidence',
    })
    fireEvent.click(buttons[source === 'sales' ? 0 : 2])
    expect(await screen.findByText(/source-one/)).toBeInTheDocument()
    expect(api.staffRequest).toHaveBeenLastCalledWith(
      '/restaurants/test/insights/evidence?offset=0&limit=50',
      'POST',
      result.evidence.recompute,
      expect.any(AbortSignal),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Next records' }))
    expect(await screen.findByText(/source-two/)).toBeInTheDocument()
    expect(api.staffRequest).toHaveBeenLastCalledWith(
      '/restaurants/test/insights/evidence?offset=50&limit=50',
      'POST',
      result.evidence.recompute,
      expect.any(AbortSignal),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Back to brief' }))
    expect(buttons[source === 'sales' ? 0 : 2]).toHaveFocus()
  },
)

test('price evidence pins the brief day, keeps cost precision and warns if the count changed', async () => {
  api.staffRequest.mockResolvedValueOnce(fixture).mockResolvedValueOnce({
    record_count: 4,
    records: fixture.price_rises,
    next_offset: null,
  })
  render(<ShiftBriefWorkspace />)
  const buttons = await screen.findAllByRole('button', {
    name: 'View evidence',
  })
  fireEvent.click(buttons[1])
  expect(await screen.findByRole('alert')).toBeInTheDocument()
  expect(api.staffRequest).toHaveBeenLastCalledWith(
    '/restaurants/test/insights/brief/price-evidence?business_date=2026-11-24&offset=0&limit=50',
    'GET',
    undefined,
    expect.any(AbortSignal),
  )
  expect(
    screen.getByRole('dialog', { name: 'Source records' }),
  ).toHaveTextContent(
    '0.123456 → 0.234567 USD/g · +90.00% · Affects: Hummus plate',
  )
  expect(
    screen.getByText('No supplier invoice was recorded for this cost change.'),
  ).toBeVisible()
})

test('one tap on a price rise opens its confirmed invoice line', async () => {
  const rise = {
    ...fixture.price_rises[0],
    invoice: {
      invoice_id: 'invoice-1',
      line_id: 'line-1',
      supplier: 'Synthetic invoice supplier',
      supplier_reference: 'TEST-103',
      invoice_date: '2026-11-24',
      quantity: '2.500',
      unit: 'kg',
      unit_cost: '234.567000',
      base_unit: 'g',
      exact_base_unit_cost: '0.234567',
      currency: 'USD',
    },
  }
  api.staffRequest
    .mockResolvedValueOnce({ ...fixture, price_rises: [rise] })
    .mockResolvedValueOnce({
      record_count: 1,
      records: [rise],
      next_offset: null,
    })
  render(<ShiftBriefWorkspace />)
  fireEvent.click(
    (await screen.findAllByRole('button', { name: 'View evidence' }))[1],
  )
  expect(
    await screen.findByText(/Synthetic invoice supplier/),
  ).toHaveTextContent('2.500 kg · 234.567000 USD/kg')
  expect(screen.getByText(/Invoice line line-1/)).toBeVisible()
  expect(
    screen.getByText(/Exact invoice rate per g · 0.234567 USD/),
  ).toBeVisible()
})

test('late evidence cannot reappear after session access is refused', async () => {
  let finish: (value: unknown) => void = () => {}
  api.staffRequest.mockResolvedValueOnce(fixture).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve
      }),
  )
  render(<ShiftBriefWorkspace />)
  fireEvent.click(
    (await screen.findAllByRole('button', { name: 'View evidence' }))[0],
  )
  await waitFor(() => expect(api.staffRequest).toHaveBeenCalledTimes(2))
  api.staffRequest.mockRejectedValue(
    new ApiFailure(403, 'forbidden', 'Report access required'),
  )
  await act(async () => {
    window.dispatchEvent(new Event('staff-session-changed'))
    finish({
      rows: fixture.sales.rows,
      records: [{ id: 'private-old-record', values: {} }],
    })
  })
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Report access is required.',
  )
  expect(screen.queryByText(/private-old-record/)).not.toBeInTheDocument()
  expect(
    screen.queryByRole('dialog', { name: 'Source records' }),
  ).not.toBeInTheDocument()
})

const firstPage = {
  timezone: fixture.timezone,
  metric: 'sales_summary',
  status: 'ok',
  unavailable_reason: null,
  record_kind: 'order',
  record_count: 51,
  offset: 0,
  rows: fixture.sales.rows,
  notes: [],
  records: [{ id: 'first-source', values: { channel: 'dine_in' } }],
  next_offset: 50,
}

test('paging keeps its controls mounted and restores usable focus on the last page', async () => {
  let finish: (value: unknown) => void = () => {}
  api.staffRequest
    .mockResolvedValueOnce(fixture)
    .mockResolvedValueOnce(firstPage)
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve
        }),
    )
  render(<ShiftBriefWorkspace />)
  fireEvent.click(
    (await screen.findAllByRole('button', { name: 'View evidence' }))[0],
  )
  await screen.findByText(/first-source/)
  const next = screen.getByRole('button', { name: 'Next records' })
  next.focus()
  fireEvent.click(next)
  await waitFor(() => expect(api.staffRequest).toHaveBeenCalledTimes(3))
  expect(next).toBeInTheDocument()
  await act(async () =>
    finish({
      ...firstPage,
      offset: 50,
      records: [{ id: 'last-source', values: {} }],
      next_offset: null,
    }),
  )
  await screen.findByText(/last-source/)
  expect(screen.getByRole('button', { name: 'Previous records' })).toHaveFocus()
})

test('a language switch keeps the pending evidence request and original date', async () => {
  let finish: (value: unknown) => void = () => {}
  api.staffRequest.mockResolvedValueOnce(fixture).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve
      }),
  )
  render(<ShiftBriefWorkspace />)
  fireEvent.click(
    (await screen.findAllByRole('button', { name: 'View evidence' }))[0],
  )
  await waitFor(() => expect(api.staffRequest).toHaveBeenCalledTimes(2))
  const signal = api.staffRequest.mock.calls[1][3] as AbortSignal
  await act(async () => {
    await i18n.changeLanguage('fr')
  })
  expect(api.staffRequest).toHaveBeenCalledTimes(2)
  expect(signal.aborted).toBe(false)
  await act(async () =>
    finish({
      ...firstPage,
      notes: [
        "Filters: {'channel': 'all'}.",
        'Business dates 2026-11-24 through 2026-11-24; Asia/Beirut.',
        'Current records, not a saved snapshot. Keep the same explicit dates when paging.',
      ],
    }),
  )
  const records = await screen.findByRole('dialog', {
    name: i18n.t('evidence.records'),
  })
  expect(records).toHaveTextContent('2026-11-24')
  expect(records).toHaveTextContent(i18n.t('evidence.filters.dine_in'))
  expect(records).not.toHaveTextContent('dine_in')
  expect(records).toHaveTextContent(i18n.t('evidence.filters.all'))
  expect(records).not.toHaveTextContent('Filters:')
  expect(records).not.toHaveTextContent('Business dates')
  expect(records).not.toHaveTextContent('Keep the same explicit dates')
})

test('a failed later page can be retried at the same pinned query', async () => {
  api.staffRequest
    .mockResolvedValueOnce(fixture)
    .mockResolvedValueOnce(firstPage)
    .mockRejectedValueOnce(new Error('Network unavailable'))
    .mockResolvedValueOnce({
      ...firstPage,
      offset: 50,
      records: [{ id: 'recovered-source', values: {} }],
      next_offset: null,
    })
  render(<ShiftBriefWorkspace />)
  fireEvent.click(
    (await screen.findAllByRole('button', { name: 'View evidence' }))[0],
  )
  await screen.findByText(/first-source/)
  fireEvent.click(screen.getByRole('button', { name: 'Next records' }))
  await screen.findByRole('alert')
  expect(screen.queryByText('51 total')).not.toBeInTheDocument()
  expect(
    screen.queryByText(i18n.t('brief.evidenceChanged')),
  ).not.toBeInTheDocument()
  const retry = screen.getByRole('button', { name: 'Try again' })
  retry.focus()
  fireEvent.click(retry)
  await screen.findByText(/recovered-source/)
  await waitFor(() =>
    expect(
      screen.getByRole('button', { name: 'Previous records' }),
    ).toHaveFocus(),
  )
  expect(api.staffRequest).toHaveBeenLastCalledWith(
    '/restaurants/test/insights/evidence?offset=50&limit=50',
    'POST',
    fixture.sales.evidence.recompute,
    expect.any(AbortSignal),
  )
})

test('a rise from a zero cost on an unused ingredient says so', async () => {
  const rise = { ...fixture.price_rises[0], rise_percent: null, dishes: [] }
  api.staffRequest.mockResolvedValueOnce({ ...fixture, price_rises: [rise] })
  render(<ShiftBriefWorkspace />)
  expect(
    await screen.findByRole('region', { name: 'Ingredient price rises' }),
  ).toHaveTextContent('from a zero cost · No dish uses it now')
})

test('the highlight names one dish and counts the rest of a shared ingredient', async () => {
  const dishes = ['Hummus plate', 'Chicken plate', 'Fattoush'].map(
    (name, i) => ({
      menu_item_id: `dish-${i}`,
      name,
    }),
  )
  const rise = { ...fixture.price_rises[0], dishes }
  api.staffRequest.mockResolvedValueOnce({ ...fixture, price_rises: [rise] })
  render(<ShiftBriefWorkspace />)
  const region = await screen.findByRole('region', {
    name: 'Ingredient price rises',
  })
  expect(region).toHaveTextContent('Affects: Hummus plate and 2 more dishes')
  expect(region).not.toHaveTextContent('Fattoush')
})

test('a brief.read-only member sees price evidence but not the sales and sold-out records', async () => {
  api.staffRequest.mockResolvedValueOnce({
    ...fixture,
    can_open_sales_records: false,
  })
  render(<ShiftBriefWorkspace />)
  // Only the price rises keep their evidence button (sales and sold-out need reports.read).
  const buttons = await screen.findAllByRole('button', {
    name: 'View evidence',
  })
  expect(buttons).toHaveLength(1)
  expect(
    within(
      screen.getByRole('region', { name: 'Ingredient price rises' }),
    ).getByRole('button', { name: 'View evidence' }),
  ).toBe(buttons[0])
})

test('price evidence asks for the brief window and labels it, including a rise after the rollover', async () => {
  const rise = {
    ...fixture.price_rises[0],
    changed_at: '2026-11-25T05:30:00Z', // 07:30 Beirut, after the 04:00 rollover
  }
  api.staffRequest
    .mockResolvedValueOnce({
      ...fixture,
      price_rises: [rise],
      price_rises_since: '2026-11-24T02:00:00Z',
      price_rises_until: '2026-11-25T06:00:00Z',
      price_evidence_brief_id: 'ab189203-3c78-4703-9916-6cae26e36bdd',
      can_open_sales_records: true,
    })
    .mockResolvedValueOnce({
      record_count: 1,
      records: [rise],
      next_offset: null,
    })
  render(<ShiftBriefWorkspace />)
  fireEvent.click(
    within(
      await screen.findByRole('region', { name: 'Ingredient price rises' }),
    ).getByRole('button', { name: 'View evidence' }),
  )

  await waitFor(() =>
    expect(api.staffRequest).toHaveBeenLastCalledWith(
      '/restaurants/test/insights/brief/price-evidence?business_date=2026-11-24&offset=0&limit=50&since=2026-11-24T02%3A00%3A00Z&until=2026-11-25T06%3A00%3A00Z&brief_id=ab189203-3c78-4703-9916-6cae26e36bdd',
      'GET',
      undefined,
      expect.any(AbortSignal),
    ),
  )
  const drawer = await screen.findByRole('dialog', { name: 'Source records' })
  const start = new Date('2026-11-24T02:00:00Z').toLocaleString('en', {
    timeZone: 'Asia/Beirut',
  })
  const end = new Date('2026-11-25T06:00:00Z').toLocaleString('en', {
    timeZone: 'Asia/Beirut',
  })
  expect(drawer).toHaveTextContent(`Price rises from ${start} to ${end}`)
  expect(drawer).not.toHaveTextContent('04:00–04:00')
})
