import {
  act,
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
const emptySchedule = {
  week_start: '2026-11-23',
  timezone: 'Asia/Beirut',
  version: 0,
  published_at: null,
  published_weeks: [],
  members: [],
  shifts: [],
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
  [
    'ar',
    'تسجيل الدخول',
    'اسم المستخدم',
    'كلمة المرور',
    'اسم المستخدم أو كلمة المرور غير صحيح.',
  ],
  [
    'fr',
    'Se connecter',
    'Identifiant',
    'Mot de passe',
    'Identifiant ou mot de passe incorrect.',
  ],
])(
  'staff login and invalid credential errors are accessible in %s',
  async (language, button, username, password, error) => {
    api.signIn.mockRejectedValueOnce(
      new ApiFailure(401, 'invalid_credentials', 'Invalid login or password.'),
    )
    await i18n.changeLanguage(language)
    render(<StaffWorkspace />)
    await waitFor(() =>
      expect(screen.getByRole('button', { name: button })).toBeEnabled(),
    )
    fireEvent.change(screen.getByLabelText(username), {
      target: { value: 'synthetic.owner' },
    })
    fireEvent.change(screen.getByLabelText(password), {
      target: { value: 'invalid-password' },
    })
    fireEvent.click(screen.getByRole('button', { name: button }))
    expect(await screen.findByRole('alert')).toHaveTextContent(error)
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

test.each([
  [
    429,
    'login_throttled',
    'Too many failed attempts. Try again later.',
    'Trop de tentatives de connexion. Réessayez plus tard.',
  ],
  [
    503,
    'service_unavailable',
    'Could not sign in. Try again.',
    'Impossible de se connecter. Réessayez.',
  ],
])(
  'a sign-in error with status %s follows the selected language',
  async (status, code, english, french) => {
    api.signIn.mockRejectedValueOnce(new ApiFailure(status, code, 'API error.'))
    await signIn()
    expect(await screen.findByRole('alert')).toHaveTextContent(english)

    await act(() => i18n.changeLanguage('fr'))
    expect(screen.getByRole('alert')).toHaveTextContent(french)
  },
)

test('a non-owner sees permitted tools and server refusals, without owner administration', async () => {
  api.staffRequest.mockImplementation(async (path: string) => {
    if (path.endsWith('/staff/access'))
      return { user_id: 'user', owner: false, permissions: ['reports.read'] }
    if (path.endsWith('/staff/schedule')) return emptySchedule
    if (path.endsWith('/staff/time-clock'))
      return { version: 0, clocked_in: false, starts_at: null, ends_at: null }
    throw new ApiFailure(
      403,
      'permission_denied',
      'You do not have permission for this action.',
    )
  })
  await signIn()
  await screen.findByRole('heading', { name: 'Your access' })
  expect(await screen.findByRole('button', { name: 'Clock in' })).toBeVisible()
  expect(
    screen.queryByRole('heading', { name: 'Payroll hours' }),
  ).not.toBeInTheDocument()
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
    if (path.endsWith('/staff/schedule')) return emptySchedule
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
  expect(await screen.findByText('Permissions saved.')).toHaveAttribute(
    'role',
    'status',
  )
})

test('losing the schedule grant clears the manager roster before the personal view arrives', async () => {
  let canManage = true
  api.staffRequest.mockImplementation(async (path: string) => {
    if (path.endsWith('/staff/access'))
      return {
        user_id: 'user',
        owner: false,
        permissions: canManage ? ['staff.schedule.manage'] : [],
      }
    if (path.endsWith('/staff/schedule?manage=true')) {
      return {
        ...emptySchedule,
        members: [{ id: 'other', login: 'Other employee', active: true }],
        shifts: [
          {
            member_id: 'other',
            starts_at: '2026-11-23T08:00:00',
            ends_at: '2026-11-23T09:00:00',
          },
        ],
      }
    }
    if (path.endsWith('/staff/schedule')) return new Promise(() => {})
    throw new Error('Unexpected route')
  })

  await signIn()
  expect(
    await screen.findByRole('option', { name: 'Other employee' }),
  ).toBeInTheDocument()
  canManage = false
  fireEvent.click(screen.getByRole('button', { name: 'Refresh access' }))
  await waitFor(() =>
    expect(
      screen.queryByRole('button', { name: 'Publish schedule' }),
    ).not.toBeInTheDocument(),
  )
  expect(screen.queryByText(/2026-11-23 08:00/)).not.toBeInTheDocument()
})
