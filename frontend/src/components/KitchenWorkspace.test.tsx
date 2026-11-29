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
import { ApiFailure } from '../api/restaurant'
import { connectionFetch } from '../connectivity'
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
  getMenu: vi.fn(),
  setDishAvailability: vi.fn(),
}))
vi.mock('../api/restaurant', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/restaurant')>()),
  getMenu: api.getMenu,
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
  setDishAvailability: api.setDishAvailability,
}))
let status: 'queued' | 'preparing' | 'ready' = 'queued'
let requirements: string[] = []
function queue(station: string, estimated = false) {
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
            menu_item_id: station,
            name: station === 'cold' ? 'Hummus' : 'Chicken',
            quantity: 1,
            status,
            start_at: estimated ? '2026-10-31T10:05:00Z' : null,
            start_time_estimated: estimated,
            notes: 'No onions',
            modifiers: [{ id: 'no-tahini', name: 'No tahini' }],
            allergens: ['Sesame'],
            allergen_requirements: requirements,
          },
        ],
      },
    ],
  }
}
beforeEach(() => {
  vi.clearAllMocks()
  status = 'queued'
  requirements = []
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
  // A fresh API response clears any outage a test recorded in the shared state.
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response('{}')),
  )
  await connectionFetch('/api/test')
  vi.unstubAllGlobals()
  await i18n.changeLanguage('en')
})
test('station switching hides the previous station and retains notes and allergens', async () => {
  render(<KitchenWorkspace />)
  await screen.findByRole('heading', { name: '1 × Hummus' })
  expect(screen.getByText('Allergens: Sesame')).toBeVisible()
  expect(screen.getByText('Note: No onions')).toBeVisible()
  expect(screen.getByText('Changes: No tahini')).toBeVisible()
  fireEvent.change(screen.getByLabelText('Station'), {
    target: { value: 'grill' },
  })
  expect(
    screen.queryByRole('heading', { name: '1 × Hummus' }),
  ).not.toBeInTheDocument()
  await screen.findByRole('heading', { name: '1 × Chicken' })
})
test('a ticket without a stated allergy shows no allergy alert', async () => {
  render(<KitchenWorkspace />)
  await screen.findByRole('heading', { name: '1 × Hummus' })
  expect(screen.queryByRole('note')).not.toBeInTheDocument()
  expect(screen.queryByText('Allergy')).not.toBeInTheDocument()
})
test.each([false, true])(
  'a cook sees the estimate and only sees its editor with the prep-time grant (%s)',
  async (canEdit) => {
    const permissions = ['kitchen.read', 'kitchen.update']
    if (canEdit) permissions.push('kitchen.prep_time.manage')
    api.staffRequest.mockResolvedValue({ owner: false, permissions })
    api.getQueue.mockImplementation(async (station) => queue(station, true))
    render(<KitchenWorkspace />)

    expect(
      await screen.findByRole('button', { name: 'Start cooking' }),
    ).toBeEnabled()
    expect(screen.getByText(/· estimate/)).toBeVisible()
    const editor = screen.queryByRole('button', { name: 'Set usual time' })
    if (canEdit) expect(editor).toBeVisible()
    else expect(editor).not.toBeInTheDocument()
  },
)
test.each(['queued', 'preparing', 'ready'] as const)(
  'a stated allergy stays prominent on a %s line',
  async (state) => {
    status = state
    requirements = ['Peanuts', 'Sesame']
    render(<KitchenWorkspace />)
    await screen.findByRole('heading', { name: '1 × Hummus' })
    const alert = screen.getByRole('note')
    expect(alert).toHaveTextContent('Allergy: Peanuts, Sesame')
    expect(alert).toHaveClass('kitchen-allergy')
    expect(alert).toBeVisible()
    // The ticket header flags it too, and the dish's own labels stay separate.
    expect(screen.getByText('Allergy')).toHaveClass('kitchen-allergy-badge')
    expect(screen.getByText('Allergens: Sesame')).toBeVisible()
  },
)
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

test('kitchen staff confirm a reason to mark a dish unavailable and can restore it', async () => {
  api.getMenu.mockResolvedValue({
    items: [{ id: 'hummus', name: 'Hummus', available: true }],
  })
  let finish: ((value: unknown) => void) | undefined
  api.setDishAvailability
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve
        }),
    )
    .mockResolvedValueOnce({ menu_item_id: 'hummus', available: true })
  render(<KitchenWorkspace />)
  const toggle = await screen.findByRole('button', {
    name: 'Dish availability',
  })
  expect(api.getMenu).not.toHaveBeenCalled()
  fireEvent.click(toggle)
  fireEvent.change(await screen.findByLabelText('Dish'), {
    target: { value: 'hummus' },
  })
  const mark = screen.getByRole('button', { name: 'Mark unavailable' })
  fireEvent.click(mark)
  expect(api.setDishAvailability).not.toHaveBeenCalled()
  fireEvent.change(screen.getByLabelText('Reason'), {
    target: { value: 'sold_out' },
  })
  fireEvent.change(screen.getByLabelText('Note (optional)'), {
    target: { value: 'No chickpeas' },
  })
  fireEvent.click(mark)
  expect(screen.getByRole('button', { name: 'Saving…' })).toBeDisabled()
  expect(api.setDishAvailability).toHaveBeenCalledExactlyOnceWith('hummus', {
    status: 'unavailable',
    reason: 'sold_out',
    note: 'No chickpeas',
  })
  finish?.({ menu_item_id: 'hummus', available: false })
  const restore = await screen.findByRole('button', {
    name: 'Restore availability',
  })
  expect(
    screen.getByRole('option', { name: 'Hummus (unavailable)' }),
  ).toBeInTheDocument()
  expect(screen.queryByLabelText('Reason')).not.toBeInTheDocument()
  fireEvent.click(restore)
  expect(api.setDishAvailability).toHaveBeenLastCalledWith('hummus', {
    status: 'available',
  })
  expect(await screen.findByText('Hummus is available again.')).toBeVisible()
})

test('kitchen staff with read-only access cannot open dish availability', async () => {
  api.staffRequest.mockResolvedValue({
    owner: false,
    permissions: ['kitchen.read'],
  })
  render(<KitchenWorkspace />)
  await screen.findByRole('heading', { name: '1 × Hummus' })
  expect(
    screen.queryByRole('button', { name: 'Dish availability' }),
  ).not.toBeInTheDocument()
  expect(api.getMenu).not.toHaveBeenCalled()
})

test('an in-restaurant server keeps the station live while the browser reports offline', async () => {
  // Internet down, restaurant network up (ADR-0003): the browser's flag is only a hint.
  const browser = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response('{}')),
  )
  await act(async () => {
    await connectionFetch('/api/test') // the local server answered
  })
  render(<KitchenWorkspace />)
  expect(
    await screen.findByRole('button', { name: 'Start cooking' }),
  ).toBeEnabled()
  expect(api.stationSocket).toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Start cooking' }))
  expect(api.advanceLine).toHaveBeenCalledExactlyOnceWith('cold', 'preparing')
  browser.mockRestore()
  vi.unstubAllGlobals()
})

test.each([
  ['ar', 'بدء الطهي', 'تغيرت حالة هذا الصنف. حدّث قبل المحاولة مجدداً.'],
  [
    'fr',
    'Commencer la cuisson',
    'Le statut de cet article a changé. Actualisez avant de réessayer.',
  ],
])(
  'status transition failures use the chosen %s language',
  async (language, button, message) => {
    await i18n.changeLanguage(language)
    api.advanceLine.mockRejectedValue(
      new ApiFailure(
        409,
        'invalid_status_transition',
        'Raw English server message',
      ),
    )
    render(<KitchenWorkspace />)
    fireEvent.click(await screen.findByRole('button', { name: button }))
    expect(await screen.findByText(message)).toBeVisible()
    expect(
      screen.queryByText('Raw English server message'),
    ).not.toBeInTheDocument()
  },
)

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
  requirements = ['Peanuts', 'Milk']
  render(<KitchenWorkspace />)
  expect(await screen.findByText('سفري')).toBeVisible()
  expect(screen.getByText('مسببات الحساسية: Sesame وWheat')).toBeVisible()
  expect(screen.getByRole('note')).toHaveTextContent('حساسية: Peanuts وMilk')
  expect(screen.queryByText(/SCRUM-/)).not.toBeInTheDocument()
})
