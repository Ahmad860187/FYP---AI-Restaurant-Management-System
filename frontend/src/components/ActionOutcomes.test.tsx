import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { ActionOutcomes } from './ActionOutcomes'

const request = vi.hoisted(() => vi.fn())
vi.mock('../api/staff', () => ({
  staffRequest: request,
  tenantPath: '/restaurants/test',
}))

const report = {
  month: '2026-11',
  totals: [{ currency: 'USD', margin_difference: '-113.54', action_count: 1 }],
  actions: [
    {
      suggestion: {
        id: 'price',
        title: 'Review the margin on hummus',
        expected_effect: { amount: '42.00', unit: 'USD' },
        price_approval_id: 'approval',
      },
      approved_on: '2026-11-05',
      status: 'measured',
      currency: 'USD',
      reason: null,
      margin_difference: '-113.54',
    },
    {
      suggestion: {
        id: 'manual',
        title: 'Check service timing',
        expected_effect: { amount: '8', unit: 'minutes' },
      },
      approved_on: '2026-11-07',
      status: 'unavailable',
      reason: 'manual_followup',
    },
  ],
}

beforeEach(() => {
  request.mockReset()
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

function openReport() {
  render(<ActionOutcomes />)
  const section = screen.getByText('Action outcomes').closest('details')!
  section.open = true
  fireEvent(section, new Event('toggle'))
}

test('shows measured losses separately from original estimates and manual actions', async () => {
  request.mockResolvedValue(report)
  openReport()
  expect(await screen.findByText(/1 measured action/)).toBeVisible()
  expect(
    screen.getByRole('heading', { name: 'Net estimated margin impact' }),
  ).toBeVisible()
  expect(screen.getByText(/Measured loss/)).toBeVisible()
  expect(screen.getAllByText(/−USD\s+113\.54/)).toHaveLength(2)
  expect(screen.getByText(/no recorded execution to measure/)).toBeVisible()
  expect(screen.getByText(/8 min/)).toBeVisible()
})

test('opens the effect and pages the source orders for the chosen window', async () => {
  const effect = {
    approval: { old_price: '6.50', new_price: '7.00', currency: 'USD' },
    cost_per_dish: '0.445000',
    outcome: { expected_margin: '847.70', observed_margin: '734.16' },
    before: {
      start_date: '2026-10-22',
      end_date: '2026-11-04',
      dishes_sold: 140,
    },
    after: {
      start_date: '2026-11-06',
      end_date: '2026-11-19',
      dishes_sold: 112,
    },
  }
  request
    .mockResolvedValueOnce(report)
    .mockResolvedValueOnce(effect)
    .mockResolvedValueOnce({
      dishes_sold: 140,
      next_offset: 50,
      rows: [
        {
          order_id: 'a',
          business_date: '2026-10-22',
          display_number: 4,
          dishes_sold: 9,
        },
      ],
    })
    .mockResolvedValueOnce({
      dishes_sold: 140,
      next_offset: null,
      rows: [
        {
          order_id: 'b',
          business_date: '2026-11-04',
          display_number: 52,
          dishes_sold: 11,
        },
      ],
    })
  openReport()
  fireEvent.click(
    await screen.findByRole('button', { name: 'View outcome evidence' }),
  )
  const drawer = screen.getByRole('dialog', { name: 'View outcome evidence' })
  expect(await within(drawer).findByText(/Order #4/)).toBeVisible()
  fireEvent.click(within(drawer).getByRole('button', { name: 'Next orders' }))
  expect(await within(drawer).findByText(/Order #52/)).toBeVisible()
  expect(request).toHaveBeenLastCalledWith(
    '/restaurants/test/insights/price-changes/approval/effect/orders?window=before&offset=50&limit=50',
    'GET',
    undefined,
    expect.any(AbortSignal),
  )
})
