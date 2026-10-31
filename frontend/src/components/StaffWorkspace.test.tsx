import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { StaffWorkspace } from './StaffWorkspace'
import { ApiFailure } from '../api/restaurant'
import i18n from '../i18n'

afterEach(cleanup)

const api = vi.hoisted(() => ({
  restoreSession: vi.fn(),
  signIn: vi.fn(),
  signOut: vi.fn(),
  staffRequest: vi.fn(),
}))
vi.mock('../api/staff', () => ({ ...api, tenantPath: '/restaurants/test' }))
const session = {
  user_id: 'user',
  login: 'synthetic.owner',
  csrf_token: 'csrf',
  restaurants: ['test'],
}
beforeEach(async () => {
  await i18n.changeLanguage('en')
  vi.clearAllMocks()
  api.restoreSession.mockRejectedValue(
    new ApiFailure(401, 'authentication_required', 'Sign in.'),
  )
  api.signIn.mockResolvedValue(session)
})

test.each([
  ['ar', 'تسجيل الدخول', 'اسم المستخدم', 'كلمة المرور'],
  ['fr', 'Se connecter', 'Identifiant', 'Mot de passe'],
])(
  'staff login is accessible in %s',
  async (language, button, username, password) => {
    await i18n.changeLanguage(language)
    render(<StaffWorkspace />)
    await waitFor(() =>
      expect(screen.getByRole('button', { name: button })).toBeEnabled(),
    )
    expect(screen.getByLabelText(username)).toBeInTheDocument()
    expect(screen.getByLabelText(password)).toBeInTheDocument()
    expect(screen.queryByText('Staff sign in')).not.toBeInTheDocument()
  },
)
async function signIn() {
  render(<StaffWorkspace />)
  await waitFor(() =>
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeEnabled(),
  )
  fireEvent.change(screen.getByLabelText('Login'), {
    target: { value: 'synthetic.owner' },
  })
  fireEvent.change(screen.getByLabelText('Password'), {
    target: { value: 'synthetic-password' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
}
test('a non-owner sees permitted tools and server refusals, without owner administration', async () => {
  api.staffRequest.mockImplementation(async (path: string) => {
    if (path.endsWith('/staff/access'))
      return { user_id: 'user', owner: false, permissions: ['reports.read'] }
    throw new ApiFailure(
      403,
      'permission_denied',
      'You do not have permission for this action.',
    )
  })
  await signIn()
  await screen.findByRole('heading', { name: 'Your access' })
  expect(
    screen.queryByRole('heading', { name: 'Role permissions' }),
  ).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Load order count' }))
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'You do not have permission',
  )
})
test('owner edits submit selected permissions with the displayed version', async () => {
  api.staffRequest.mockImplementation(async (path: string, method = 'GET') => {
    if (method === 'PUT') return {}
    if (path.endsWith('/staff/access'))
      return { user_id: 'user', owner: true, permissions: [] }
    if (path.endsWith('/staff/roles'))
      return [{ id: 'role', name: 'Waiter', permissions: [], version: 3 }]
    return []
  })
  await signIn()
  await screen.findByRole('heading', { name: 'Role permissions' })
  fireEvent.click(screen.getByLabelText('Apply discounts'))
  fireEvent.click(
    screen.getByRole('button', { name: 'Save Waiter permissions' }),
  )
  await waitFor(() =>
    expect(api.staffRequest).toHaveBeenCalledWith(
      '/restaurants/test/staff/roles/role/permissions',
      'PUT',
      { version: 3, permissions: ['discounts.apply'] },
    ),
  )
  expect(await screen.findByRole('status')).toHaveTextContent(
    'Permissions saved.',
  )
})
