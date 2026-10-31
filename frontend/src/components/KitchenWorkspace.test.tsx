import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { KitchenWorkspace } from './KitchenWorkspace'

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
afterEach(cleanup)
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
