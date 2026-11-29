import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { ApiFailure } from '../api/restaurant'
import type { Suggestion } from '../api/suggestions'
import i18n from '../i18n'
import { DailySuggestions } from './DailySuggestions'

const staffRequest = vi.hoisted(() => vi.fn())
vi.mock('../api/staff', () => ({
  staffRequest,
  tenantPath: '/restaurants/test',
}))

const path = '/restaurants/test/insights/suggestions'
const suggestion: Suggestion = {
  id: 'abc123',
  kind: 'cost',
  subject: 'Chicken plate',
  title: 'Review the margin on Chicken plate',
  expected_effect: { amount: '18.50', unit: 'USD' },
  evidence: {
    summary: 'Margin recovered if sales stay at the same volume.',
    details: [{ label: 'Portions sold', value: '25' }],
    source: {
      type: 'margin',
      path: '/insights/margin-losers',
      menu_item_id: 'd1',
    },
  },
  decision: null,
  execution_status: null,
}
const day = {
  business_date: '2026-11-29',
  timezone: 'Asia/Beirut',
  can_decide: true,
}

beforeEach(() => {
  staffRequest.mockReset()
  staffRequest.mockResolvedValue({ ...day, suggestions: [suggestion] })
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
  await i18n.changeLanguage('en')
})

test('shows the estimate and opens its evidence snapshot', async () => {
  render(<DailySuggestions />)
  const trigger = await screen.findByRole('button', {
    name: 'View evidence for Review the margin on Chicken plate',
  })
  expect(screen.getByText('18.50 USD')).toBeVisible()
  expect(screen.getByText(suggestion.evidence.summary)).toBeVisible()
  trigger.focus()
  fireEvent.click(trigger)
  const drawer = screen.getByRole('dialog', { name: 'Suggestion evidence' })
  expect(within(drawer).getByText('Portions sold')).toBeVisible()
  expect(within(drawer).getByText('25')).toBeVisible()
  fireEvent.click(within(drawer).getByText('Source references'))
  expect(within(drawer).getByText('d1')).toBeVisible()
  fireEvent.click(within(drawer).getByRole('button', { name: /Close/ }))
  expect(trigger).toHaveFocus()
  expect(staffRequest).toHaveBeenCalledTimes(1)
})

test('opens paginated sales orders for the exact day and hour in a suggestion', async () => {
  const sales: Suggestion = {
    ...suggestion,
    kind: 'sales',
    title: 'Review the sales shortfall at 15:00',
    evidence: {
      ...suggestion.evidence,
      source: {
        type: 'sales',
        business_date: '2026-11-28',
        hour: '15',
        path: '/unused',
      },
    },
  }
  staffRequest.mockImplementation((url: string) => {
    if (url === path) return Promise.resolve({ ...day, suggestions: [sales] })
    const next = url.includes('offset=50')
    return Promise.resolve({
      record_count: 51,
      next_offset: next ? null : 50,
      timezone: 'Asia/Beirut',
      currency: 'USD',
      status: 'normal',
      missing_dates: [],
      finding: null,
      records: [
        {
          id: next ? 'next' : 'first',
          display_number: next ? 55 : 5,
          business_date: '2026-11-28',
          placed_at: '2026-11-28T13:30:00Z',
          gross_sales: '18.50',
          discounts: '0',
          net_sales: '18.50',
        },
      ],
    })
  })
  render(<DailySuggestions />)
  fireEvent.click(
    await screen.findByRole('button', {
      name: /View evidence for Review the sales/,
    }),
  )
  expect(await screen.findByText('Order #5')).toBeVisible()
  expect(screen.getByRole('dialog')).toHaveTextContent(sales.evidence.summary)
  fireEvent.click(screen.getByRole('button', { name: /next/i }))
  expect(await screen.findByText('Order #55')).toBeVisible()
  expect(staffRequest).toHaveBeenLastCalledWith(
    '/restaurants/test/insights/brief/daily-sales-evidence?business_date=2026-11-28&hour=15&offset=50&limit=50',
    'GET',
    undefined,
    expect.any(AbortSignal),
  )
})

test('requires confirmation of the displayed price before applying it', async () => {
  const priceSuggestion: Suggestion = {
    ...suggestion,
    price_change: {
      current_price: '16.50',
      proposed_price: '17.24',
      currency: 'USD',
    },
  }
  staffRequest.mockImplementation((_path: string, method: string) =>
    Promise.resolve(
      method === 'POST'
        ? {
            decision: 'approved',
            execution_status: 'applied',
            price_approval_id: 'approval-id',
          }
        : { ...day, suggestions: [priceSuggestion] },
    ),
  )
  render(<DailySuggestions />)
  const button = await screen.findByRole('button', { name: /^Approve/ })
  expect(staffRequest).not.toHaveBeenCalledWith(
    expect.any(String),
    'POST',
    expect.anything(),
    expect.anything(),
  )
  expect(screen.getByText('16.50 → 17.24 USD')).toBeVisible()
  fireEvent.click(button)
  expect(staffRequest).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  expect(staffRequest).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByRole('button', { name: /^Approve/ }))
  fireEvent.click(screen.getByRole('button', { name: 'Confirm price change' }))
  expect(await screen.findByText('Price updated on all menus.')).toBeVisible()
  expect(staffRequest).toHaveBeenLastCalledWith(
    path + '/abc123/decision',
    'POST',
    { decision: 'approved', confirmed_price: '17.24' },
    expect.any(AbortSignal),
  )
  expect(
    screen.queryByRole('button', { name: /^Approve/ }),
  ).not.toBeInTheDocument()
})

test('records a decline reason and refreshes the suggestions', async () => {
  let declined = false
  staffRequest.mockImplementation((_path: string, method: string) => {
    if (method === 'POST') {
      declined = true
      return Promise.resolve({
        decision: 'declined',
        execution_status: 'not_requested',
      })
    }
    return Promise.resolve({
      ...day,
      suggestions: declined ? [] : [suggestion],
    })
  })
  render(<DailySuggestions />)
  fireEvent.click(await screen.findByText('Decline reason (optional)'))
  fireEvent.change(
    screen.getByRole('textbox', { name: 'Decline reason (optional)' }),
    {
      target: { value: '  Review next week  ' },
    },
  )
  fireEvent.click(screen.getByRole('button', { name: /^Decline/ }))
  expect(await screen.findByText('Decline recorded.')).toBeVisible()
  expect(screen.queryByText(suggestion.title)).not.toBeInTheDocument()
  expect(staffRequest).toHaveBeenCalledWith(
    path + '/abc123/decision',
    'POST',
    { decision: 'declined', reason: 'Review next week' },
    expect.any(AbortSignal),
  )
  await waitFor(() =>
    expect(staffRequest).toHaveBeenLastCalledWith(
      path,
      'GET',
      undefined,
      expect.any(AbortSignal),
    ),
  )
})

test('keeps approval and decline controls hidden for report-only staff', async () => {
  staffRequest.mockResolvedValue({
    ...day,
    can_decide: false,
    suggestions: [suggestion],
  })
  render(<DailySuggestions />)
  expect(
    await screen.findByRole('heading', { name: suggestion.title }),
  ).toBeVisible()
  expect(
    screen.queryByRole('button', { name: /^(Approve|Decline)/ }),
  ).not.toBeInTheDocument()
})

test.each([
  [
    'fr',
    'Examiner la marge de Chicken plate',
    'Portions vendues',
    'Marge potentiellement récupérée au prix proposé, à volume de ventes constant.',
  ],
  [
    'ar',
    'راجع هامش ربح Chicken plate',
    'الحصص المباعة',
    'هامش الربح الممكن استعادته بالسعر المقترح مع ثبات حجم المبيعات.',
  ],
])(
  'localizes the suggestion and its evidence in %s',
  async (lang, title, label, summary) => {
    await i18n.changeLanguage(lang)
    staffRequest.mockResolvedValue({
      ...day,
      suggestions: [
        {
          ...suggestion,
          title_key: 'margin',
          title_params: { dish: 'Chicken plate' },
          evidence: {
            ...suggestion.evidence,
            summary_key: 'price',
            details: [
              {
                label: 'Portions sold',
                label_key: 'portionsSold',
                value: '25',
              },
            ],
          },
        },
      ],
    })
    render(<DailySuggestions />)
    expect(await screen.findByRole('heading', { name: title })).toBeVisible()
    expect(screen.getByText(summary)).toBeVisible()
    const card = screen.getByRole('listitem')
    fireEvent.click(within(card).getAllByRole('button')[0])
    expect(within(screen.getByRole('dialog')).getByText(label)).toBeVisible()
  },
)

test('refreshes a stale proposal and requires fresh confirmation', async () => {
  const first: Suggestion = {
    ...suggestion,
    price_change: {
      current_price: '16.50',
      proposed_price: '17.24',
      currency: 'USD',
    },
  }
  const replacement: Suggestion = {
    ...first,
    id: 'updated',
    price_change: {
      current_price: '16.50',
      proposed_price: '17.29',
      currency: 'USD',
    },
  }
  staffRequest
    .mockResolvedValueOnce({ ...day, suggestions: [first] })
    .mockRejectedValueOnce(
      new ApiFailure(409, 'suggestion_unavailable', 'Stale'),
    )
    .mockResolvedValueOnce({ ...day, suggestions: [replacement] })

  render(<DailySuggestions />)
  fireEvent.click(await screen.findByRole('button', { name: /^Approve/ }))
  fireEvent.click(screen.getByRole('button', { name: 'Confirm price change' }))

  expect(await screen.findByText('16.50 → 17.29 USD')).toBeVisible()
  expect(screen.getByRole('alert')).toHaveTextContent('The suggestion changed.')
  expect(
    screen.queryByRole('button', { name: 'Confirm price change' }),
  ).not.toBeInTheDocument()
  expect(staffRequest).toHaveBeenCalledTimes(3)
})
