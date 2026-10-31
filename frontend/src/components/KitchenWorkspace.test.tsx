import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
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
test('one touch sends one next-state update and blocks duplicate taps until saved', async () => {
  let finish: ((value: unknown) => void) | undefined
  api.advanceLine.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve
      }),
  )
  render(<KitchenWorkspace />)
  const start = await screen.findByRole('button', { name: 'Start cooking' })
  fireEvent.click(start)
  expect(screen.getByRole('button', { name: 'Saving…' })).toBeDisabled()
  expect(api.advanceLine).toHaveBeenCalledExactlyOnceWith('cold', 'preparing')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  status = 'preparing'
  finish?.({ status: 'preparing' })
  await screen.findByRole('button', { name: 'Mark ready' })
  expect(
    screen.getByText('Hummus: Cooking. Time recorded.'),
  ).toBeInTheDocument()
})
test('going offline pauses status actions', async () => {
  render(<KitchenWorkspace />)
  await screen.findByRole('button', { name: 'Start cooking' })
  fireEvent(window, new Event('offline'))
  await waitFor(() =>
    expect(
      screen.getByRole('button', { name: 'Start cooking' }),
    ).toBeDisabled(),
  )
  expect(screen.getByText('Offline · Actions paused')).toBeVisible()
  expect(api.advanceLine).not.toHaveBeenCalled()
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
  expect(screen.getByRole('button', { name: 'Start cooking' })).toBeDisabled()
  fireEvent.click(screen.getByRole('button', { name: 'Start cooking' }))
  expect(api.advanceLine).not.toHaveBeenCalled()
  expect(screen.getByText('Not synchronized · Actions paused')).toBeVisible()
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
  expect(screen.getByRole('button', { name: 'Start cooking' })).toBeEnabled()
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
  expect(screen.getByRole('button', { name: 'بدء الطهي' })).toBeVisible()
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
  expect(
    screen.getByRole('button', { name: 'Commencer la cuisson' }),
  ).toBeVisible()
  expect(screen.getByText('Allergènes : Sesame')).toBeVisible()
  expect(document.documentElement.dir).toBe('ltr')
  expect(formatTime).toHaveBeenCalledWith('fr')
})
