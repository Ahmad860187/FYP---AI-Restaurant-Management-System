import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { ConnectionStatus } from './ConnectionStatus'
import { connectionFetch, requireConnection } from '../connectivity'
import i18n from '../i18n'

afterEach(async () => {
  cleanup()
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response('{}')),
  )
  await connectionFetch('/api/test')
  vi.unstubAllGlobals()
  await i18n.changeLanguage('en')
})

test('elapsed time survives screen changes, appears inside a dialog, and resets on recovery', async () => {
  vi.useFakeTimers()
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
  expect(requireConnection).toThrow()
  const view = render(<ConnectionStatus />)
  expect(screen.getByRole('timer')).toHaveTextContent('Disconnected for 0 s')
  act(() => vi.advanceTimersByTime(12000))
  expect(screen.getByRole('timer')).toHaveTextContent('Disconnected for 12 s')
  view.unmount()
  render(
    <dialog open>
      <ConnectionStatus />
    </dialog>,
  )
  expect(screen.getByRole('timer')).toHaveTextContent('Disconnected for 12 s')
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true)
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response('{}')),
  )
  await act(async () => {
    await connectionFetch('/api/test')
  })
  expect(screen.queryByRole('timer')).toBeNull()
})

test.each(['ar', 'fr'])('the banner is translated in %s', async (language) => {
  await i18n.changeLanguage(language)
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
  expect(requireConnection).toThrow()
  render(<ConnectionStatus />)
  expect(screen.getByRole('status')).not.toHaveTextContent('Offline')
  expect(screen.getByRole('timer')).not.toHaveTextContent('Disconnected')
})
