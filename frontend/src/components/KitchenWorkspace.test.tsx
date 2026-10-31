import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import i18n from '../i18n'
import {
  KitchenWorkspace,
  QUEUE_FRESHNESS_MS,
  QUEUE_TIMEOUT_MS,
} from './KitchenWorkspace'

const api = vi.hoisted(() => ({
  restoreSession: vi.fn(),
  staffRequest: vi.fn(),
  getStations: vi.fn(),
  getQueue: vi.fn(),
  advanceLine: vi.fn(),
  stationSocket: vi.fn(),
}))
vi.mock('../api/staff', () => ({
  restoreSession: api.restoreSession,
  staffRequest: api.staffRequest,
  tenantPath: '/restaurants/test',
}))
vi.mock('../api/kitchen', () => ({
  getStations: api.getStations,
  getQueue: api.getQueue,
  advanceLine: api.advanceLine,
  stationSocket: api.stationSocket,
}))
let status: 'queued' | 'preparing' = 'queued'
function queue(station: string) {
  return {
    station_id: station,
    generated_at: '2026-10-31T10:00:00Z',
    tickets: [
      {
        order_id: 'order',
        display_number: '1',
        table_label: 'T12',
        channel: 'dine_in',
        placed_at: '2026-10-31T09:59:00Z',
        lines: [
          {
            order_line_id: station,
            name: station === 'cold' ? 'Hummus' : 'Chicken',
            quantity: 1,
            status,
            notes: 'No onions',
            allergens: ['Sesame'],
          },
        ],
      },
    ],
  }
}
beforeEach(() => {
  vi.clearAllMocks()
  status = 'queued'
  api.restoreSession.mockResolvedValue({})
  api.staffRequest.mockResolvedValue({
    owner: false,
    permissions: ['kitchen.read', 'kitchen.update'],
  })
  api.getStations.mockResolvedValue([
    { id: 'cold', name: 'Cold mezze' },
    { id: 'grill', name: 'Grill' },
  ])
  api.getQueue.mockImplementation(async (station) => queue(station))
  api.stationSocket.mockImplementation(() => ({ close: vi.fn() }))
})
afterEach(async () => {
  cleanup()
  vi.useRealTimers()
  vi.restoreAllMocks()
  await i18n.changeLanguage('en')
})
test('station switching hides the previous station and retains notes and allergens', async () => {
  render(<KitchenWorkspace />)
  await screen.findByRole('heading', { name: '1 × Hummus' })
  expect(screen.getByText('Allergens: Sesame')).toBeVisible()
  expect(screen.getByText('Note: No onions')).toBeVisible()
  fireEvent.change(screen.getByLabelText('Station'), {
    target: { value: 'grill' },
  })
  expect(
    screen.queryByRole('heading', { name: '1 × Hummus' }),
  ).not.toBeInTheDocument()
  await screen.findByRole('heading', { name: '1 × Chicken' })
})

test('a hanging queue expires while online, times out, and recovers without accepting a late result', async () => {
  vi.useFakeTimers()
  let late: ((value: ReturnType<typeof queue>) => void) | undefined
  let pendingSignal: AbortSignal | undefined
  api.getQueue
    .mockResolvedValueOnce(queue('cold'))
    .mockImplementationOnce((_station, signal) => {
      pendingSignal = signal
      return new Promise((resolve) => {
        late = resolve
      })
    })
  render(<KitchenWorkspace />)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0)
  })
  expect(screen.getByRole('heading', { name: '1 × Hummus' })).toBeVisible()
  expect(screen.getByText('Connected · Refreshing every second')).toBeVisible()
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1000)
  })
  expect(api.getQueue).toHaveBeenCalledTimes(2)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(QUEUE_FRESHNESS_MS - 1000)
  })
  expect(navigator.onLine).toBe(true)
  expect(
    screen.getByText('Not synchronized · Display may be stale'),
  ).toBeVisible()
  expect(pendingSignal?.aborted).toBe(false)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(
      QUEUE_TIMEOUT_MS - QUEUE_FRESHNESS_MS + 1000,
    )
  })
  expect(pendingSignal?.aborted).toBe(true)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1000)
  })
  expect(screen.getByText('Connected · Refreshing every second')).toBeVisible()
  await act(async () => {
    late?.({ ...queue('cold'), tickets: [] })
  })
  expect(screen.getByRole('heading', { name: '1 × Hummus' })).toBeVisible()
})

test('kitchen labels and ticket times follow the selected Arabic or French interface', async () => {
  const formatTime = vi.spyOn(Date.prototype, 'toLocaleTimeString')
  await i18n.changeLanguage('ar')
  render(<KitchenWorkspace />)
  await screen.findByRole('heading', { name: '1 × Hummus' })
  expect(screen.getByLabelText('المحطة')).toBeVisible()
  expect(screen.getByText('مسببات الحساسية: Sesame')).toBeVisible()
  expect(document.documentElement.dir).toBe('rtl')
  expect(formatTime).toHaveBeenCalledWith('ar')
  expect(formatTime).toHaveBeenCalledWith('ar', {
    hour: '2-digit',
    minute: '2-digit',
  })
  await act(async () => {
    await i18n.changeLanguage('fr')
  })
  expect(await screen.findByLabelText('Poste')).toBeVisible()
  expect(screen.getByText('Allergènes : Sesame')).toBeVisible()
  expect(document.documentElement.dir).toBe('ltr')
  expect(formatTime).toHaveBeenCalledWith('fr')
})

test('Arabic ticket counts, takeaway and allergen lists use consistent localized wording', async () => {
  await i18n.changeLanguage('ar')
  const labels = [
    [0, 'الأقدم أولًا · لا طلبات مفتوحة'],
    [1, 'الأقدم أولًا · طلب مفتوح واحد'],
    [2, 'الأقدم أولًا · طلبان مفتوحان'],
    [3, 'الأقدم أولًا · 3 طلبات مفتوحة'],
    [11, 'الأقدم أولًا · 11 طلبًا مفتوحًا'],
    [100, 'الأقدم أولًا · 100 طلب مفتوح'],
  ] as const
  for (const [count, expected] of labels)
    expect(i18n.t('kitchenDisplay.openTickets', { count })).toBe(expected)
  api.getQueue.mockImplementation(async (station) => {
    const result = queue(station)
    Object.assign(result.tickets[0], { channel: 'takeaway', table_label: null })
    result.tickets[0].lines[0].allergens = ['Sesame', 'Wheat']
    return result
  })
  render(<KitchenWorkspace />)
  expect(await screen.findByText('سفري')).toBeVisible()
  expect(screen.getByText('مسببات الحساسية: Sesame، Wheat')).toBeVisible()
  expect(screen.queryByText(/SCRUM-/)).not.toBeInTheDocument()
})
