import { expect, it, vi } from 'vitest'
import { watchMenu } from './liveMenu'
import { getMenu } from './restaurant'
import type { ApiMenu } from './restaurant'

vi.mock('./restaurant', () => ({ getMenu: vi.fn() }))

it('refreshes within a minute and stops polling when the menu closes', async () => {
  vi.useFakeTimers()
  const initial: ApiMenu = {
    restaurant_id: 'example',
    currency: 'USD',
    items: [],
    categories: [],
  }
  const later: ApiMenu = { ...initial, currency: 'LBP' }
  vi.mocked(getMenu).mockResolvedValue(later)
  const onMenu = vi.fn()
  const stop = watchMenu(onMenu, vi.fn(), Promise.resolve(initial))
  try {
    await vi.advanceTimersByTimeAsync(0)
    expect(onMenu).toHaveBeenLastCalledWith(initial, true)
    await vi.advanceTimersByTimeAsync(25_000)
    expect(onMenu).toHaveBeenLastCalledWith(later, false)
    stop()
    await vi.advanceTimersByTimeAsync(50_000)
    expect(getMenu).toHaveBeenCalledTimes(1)
  } finally {
    stop()
    vi.useRealTimers()
  }
})
