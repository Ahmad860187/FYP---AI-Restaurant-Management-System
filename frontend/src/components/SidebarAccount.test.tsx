import { cleanup, render, screen, act } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import '../i18n'
import { ApiFailure } from '../api/restaurant'
import { restoreSession, staffRequest } from '../api/staff'
import { SidebarAccount } from './SidebarAccount'

vi.mock('../api/staff', () => ({
  restoreSession: vi.fn(),
  staffRequest: vi.fn(),
  tenantPath: '/restaurants/test',
}))
beforeEach(() => {
  vi.resetAllMocks()
})
afterEach(cleanup)

it('links signed-out staff to sign in and updates after a successful sign in', async () => {
  vi.mocked(restoreSession).mockRejectedValue(
    new ApiFailure(401, 'unauthorized', 'Sign in'),
  )
  render(<SidebarAccount />)
  expect(
    await screen.findByRole('link', { name: /Not signed in\s*Staff sign in/ }),
  ).toHaveAttribute('href', '#/staff')
  vi.mocked(restoreSession).mockResolvedValue({
    login: 'theana',
    user_id: '1',
    csrf_token: 'test',
    restaurants: [],
  })
  vi.mocked(staffRequest).mockResolvedValue({ owner: true })
  act(() => {
    window.dispatchEvent(new Event('staff-session-changed'))
  })
  expect(
    await screen.findByRole('link', { name: /Signed in as\s*theana\s*Owner/ }),
  ).toHaveAttribute('href', '#/staff')
  vi.mocked(restoreSession).mockRejectedValue(
    new ApiFailure(401, 'unauthorized', 'Sign in'),
  )
  act(() => {
    window.dispatchEvent(new Event('staff-session-changed'))
  })
  expect(await screen.findByText('Not signed in')).toBeInTheDocument()
})

it('does not claim the user is signed out when the session cannot be checked', async () => {
  vi.mocked(restoreSession).mockRejectedValue(new TypeError('Failed to fetch'))
  render(<SidebarAccount />)
  expect(await screen.findByText('Session unavailable')).toBeInTheDocument()
  expect(screen.queryByText('Not signed in')).not.toBeInTheDocument()
})
