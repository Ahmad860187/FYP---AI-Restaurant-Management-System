import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { EvidenceWorkspace } from './EvidenceWorkspace'

const api = vi.hoisted(() => ({
  restoreSession: vi.fn(),
  staffRequest: vi.fn(),
}))
vi.mock('../api/staff', () => ({ ...api, tenantPath: '/restaurants/test' }))
const rows = [
  {
    label: 'USD',
    measures: [{ name: 'net_sales', value: '22.25', unit: 'USD' }],
  },
]
const result = {
  status: 'ok',
  rows,
  interpretation: {
    restaurant_name: 'Synthetic restaurant',
    period: { description: 'Friday, business day 04:00 to 04:00' },
    defaults_applied: [],
    notes: ['Tips are not sales.'],
    filters: { channel: 'all' },
  },
  evidence: {
    recompute: {
      metric: 'sales_summary',
      period: { start_date: '2026-11-13', end_date: '2026-11-13' },
    },
  },
}
beforeEach(() => {
  vi.resetAllMocks()
  api.restoreSession.mockResolvedValue({})
  api.staffRequest.mockImplementation((path: string) =>
    Promise.resolve(
      path.endsWith('/staff/access')
        ? { permissions: ['reports.read'] }
        : result,
    ),
  )
})
afterEach(cleanup)

async function showFigures() {
  render(<EvidenceWorkspace />)
  await screen.findByText('Show figures')
  fireEvent.change(screen.getByLabelText('Business date'), {
    target: { value: '2026-11-13' },
  })
  fireEvent.click(screen.getByText('Show figures'))
}

test('one action opens evidence with explicit dates and preserves exact figures', async () => {
  await showFigures()
  expect(await screen.findByText('22.25 USD')).toBeInTheDocument()
  expect(screen.getByText('Tips are not sales.')).toBeInTheDocument()
  api.staffRequest.mockResolvedValue({
    rows,
    record_count: 1,
    offset: 0,
    next_offset: null,
    record_kind: 'order',
    records: [{ id: 'synthetic-order', values: { net_sales: '22.25' } }],
  })
  fireEvent.click(screen.getByText('View evidence'))
  expect(await screen.findByText('order · synthetic-order')).toBeInTheDocument()
  expect(api.staffRequest).toHaveBeenLastCalledWith(
    '/restaurants/test/insights/evidence?offset=0&limit=50',
    'POST',
    result.evidence.recompute,
    expect.any(AbortSignal),
  )
})

test('missing data states the reason and shows no figure or evidence button', async () => {
  api.staffRequest.mockImplementation((path: string) =>
    Promise.resolve(
      path.endsWith('/staff/access')
        ? { permissions: ['reports.read'] }
        : {
            ...result,
            rows: [],
            status: 'unavailable',
            unavailable: { message: 'No matching orders.' },
          },
    ),
  )
  await showFigures()
  expect(await screen.findByText('No matching orders.')).toBeInTheDocument()
  expect(screen.queryByText('22.25 USD')).not.toBeInTheDocument()
  expect(screen.queryByText('View evidence')).not.toBeInTheDocument()
})

test('staff without reports permission cannot request figures', async () => {
  api.staffRequest.mockResolvedValue({ permissions: [] })
  render(<EvidenceWorkspace />)
  expect(
    await screen.findByText(/Report access is required/),
  ).toBeInTheDocument()
  expect(screen.queryByText('Show figures')).not.toBeInTheDocument()
})

test('source errors clear previously shown figures', async () => {
  await showFigures()
  await screen.findByText('22.25 USD')
  api.staffRequest.mockRejectedValue(new Error('Permission revoked'))
  fireEvent.click(screen.getByText('View evidence'))
  expect(await screen.findByText(/Permission revoked/)).toBeInTheDocument()
  expect(screen.queryByText('22.25 USD')).not.toBeInTheDocument()
})
