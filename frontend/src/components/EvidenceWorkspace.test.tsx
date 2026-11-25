import i18n from '../i18n'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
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
    record_count: 1,
    record_ids: ['synthetic-order'],
    ids_truncated: false,
    recompute: {
      metric: 'sales_summary',
      period: { start_date: '2026-11-13', end_date: '2026-11-13' },
    },
  },
}
beforeEach(async () => {
  await i18n.changeLanguage('en')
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
  expect(await screen.findByText(/USD\s*22.25/)).toBeInTheDocument()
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
  expect(await screen.findByText('Order · synthetic-order')).toBeInTheDocument()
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
  expect(screen.queryByText(/USD\s*22.25/)).not.toBeInTheDocument()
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
  await screen.findByText(/USD\s*22.25/)
  api.staffRequest.mockRejectedValue(new Error('Permission revoked'))
  fireEvent.click(screen.getByText('View evidence'))
  expect(await screen.findByText(/Permission revoked/)).toBeInTheDocument()
  expect(screen.queryByText(/USD\s*22.25/)).not.toBeInTheDocument()
})

test('Arabic labels and RTL apply to the rendered evidence page', async () => {
  await i18n.changeLanguage('ar')
  const { container } = render(<EvidenceWorkspace />)
  expect(await screen.findByText('عرض الأرقام')).toBeInTheDocument()
  expect(screen.getByLabelText('تاريخ يوم العمل')).toBeInTheDocument()
  expect(screen.getByText('مدة نفاد الأطباق')).toBeInTheDocument()
  expect(container.firstElementChild).toHaveAttribute('dir', 'rtl')
})

test('elapsed sold-out time alone does not report changed records; paging keeps focus', async () => {
  await showFigures()
  await screen.findByText(/USD\s*22.25/)
  const page = {
    rows: [
      {
        label: 'USD',
        measures: [{ name: 'net_sales', value: '22.26', unit: 'USD' }],
      },
    ],
    record_count: 1,
    offset: 0,
    next_offset: 50,
    record_kind: 'order',
    records: [{ id: 'synthetic-order', values: { net_sales: '22.25' } }],
  }
  api.staffRequest.mockResolvedValue(page)
  fireEvent.click(screen.getByText('View evidence'))
  const next = await screen.findByText('Next records')
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  let finish: (value: unknown) => void = () => {}
  api.staffRequest.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve
      }),
  )
  next.focus()
  fireEvent.click(next)
  expect(next).toBeInTheDocument()
  await act(async () => {
    finish({ ...page, offset: 50, next_offset: 100 })
    await Promise.resolve()
  })
  expect(screen.getByText('Next records')).toHaveFocus()
})
