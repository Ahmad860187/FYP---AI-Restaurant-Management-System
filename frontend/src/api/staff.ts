import { restaurantId, ApiFailure } from './restaurant'
import { connectionFetch } from '../connectivity'
import type { components } from './schema'

type S = components['schemas']
export type StaffSession = S['SessionView']
export type StaffAccess = S['AccessView']
export type StaffRole = S['RoleView']
export type StaffMember = S['MemberView']
export type StaffEvent = S['EventView']
const base = (import.meta.env.VITE_API_BASE_URL || '/api/v1').replace(/\/$/, '')
export const tenantPath = `/restaurants/${restaurantId}`
// Only the CSRF value is readable by JavaScript; the session cookie is HttpOnly.
let csrf = ''
export async function staffRequest<T>(
  path: string,
  method = 'GET',
  body?: unknown,
  signal?: AbortSignal,
  headers: Record<string, string> = {},
  timeoutMs?: number,
): Promise<T> {
  const response = await connectionFetch(
    base + path,
    {
      method,
      credentials: 'same-origin',
      cache: 'no-store',
      signal,
      headers: {
        'Content-Type': 'application/json',
        'X-CSRF-Token': csrf,
        ...headers,
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    },
    { timeoutMs },
  )
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new ApiFailure(
      response.status,
      error.code || 'request_failed',
      error.message || 'Request failed.',
      error.details || [],
    )
  }
  return response.status === 204 ? (undefined as T) : response.json()
}
export async function restoreSession() {
  const session = await staffRequest<StaffSession>('/staff/session')
  csrf = session.csrf_token
  return session
}
export async function signIn(login: string, password: string) {
  const session = await staffRequest<StaffSession>('/staff/session', 'POST', {
    login,
    password,
  })
  csrf = session.csrf_token
  window.dispatchEvent(new Event('staff-session-changed'))
  return session
}
export async function signOut() {
  await staffRequest('/staff/session', 'DELETE')
  csrf = ''
  window.dispatchEvent(new Event('staff-session-changed'))
}
