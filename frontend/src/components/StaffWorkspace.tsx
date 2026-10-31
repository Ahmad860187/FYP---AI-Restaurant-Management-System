import { useEffect, useState } from 'react'
import { getMenu, ApiFailure } from '../api/restaurant'
import {
  restoreSession,
  signIn,
  signOut,
  staffRequest,
  tenantPath,
} from '../api/staff'
import type {
  StaffAccess,
  StaffEvent,
  StaffMember,
  StaffRole,
  StaffSession,
} from '../api/staff'
import './StaffWorkspace.css'

const permissions = [
  'discounts.apply',
  'orders.void',
  'payments.refund',
  'menu.prices.update',
  'reports.read',
  'orders.read',
  'orders.create',
  'kitchen.read',
  'kitchen.update',
]
const labels: Record<string, string> = {
  'discounts.apply': 'Apply discounts',
  'orders.void': 'Void orders',
  'payments.refund': 'Refund payments',
  'menu.prices.update': 'Change menu prices',
  'reports.read': 'View reports',
  'orders.read': 'Read staff orders',
  'orders.create': 'Create staff orders',
  'kitchen.read': 'View kitchen tickets',
  'kitchen.update': 'Advance kitchen tickets',
}

export function StaffWorkspace() {
  const [session, setSession] = useState<StaffSession | null>(null)
  const [access, setAccess] = useState<StaffAccess | null>(null)
  const [roles, setRoles] = useState<StaffRole[]>([])
  const [members, setMembers] = useState<StaffMember[]>([])
  const [events, setEvents] = useState<StaffEvent[]>([])
  const [busy, setBusy] = useState(true)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [dishes, setDishes] = useState<{ id: string; name: string }[]>([])
  const [count, setCount] = useState<number | null>(null)

  async function load(next: StaffSession) {
    setSession(next)
    const rights = await staffRequest<StaffAccess>(tenantPath + '/staff/access')
    setAccess(rights)
    if (rights.permissions.includes('menu.prices.update'))
      setDishes((await getMenu()).items)
    if (rights.owner) {
      const [r, m, e] = await Promise.all([
        staffRequest<StaffRole[]>(tenantPath + '/staff/roles'),
        staffRequest<StaffMember[]>(tenantPath + '/staff/memberships'),
        staffRequest<StaffEvent[]>(tenantPath + '/staff/access-events'),
      ])
      setRoles(r)
      setMembers(m)
      setEvents(e)
    }
  }
  useEffect(() => {
    let live = true
    restoreSession()
      .then((next) => {
        if (live) return load(next)
      })
      .catch((e) => {
        if (live && !(e instanceof ApiFailure && e.status === 401))
          setError(String(e.message))
      })
      .finally(() => {
        if (live) setBusy(false)
      })
    return () => {
      live = false
    }
  }, [])

  async function act(operation: () => Promise<unknown>, success: string) {
    setBusy(true)
    setError('')
    setMessage('')
    try {
      await operation()
      setMessage(success)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save. Try again.')
      if (e instanceof ApiFailure && e.status === 401) {
        setSession(null)
        setAccess(null)
      }
    } finally {
      setBusy(false)
    }
  }
  if (!session)
    return (
      <section className="staff-card">
        <h2>Staff sign in</h2>
        <p>Use the account provided by your restaurant owner.</p>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            const form = e.currentTarget
            const data = new FormData(form)
            void act(async () => {
              await load(
                await signIn(
                  String(data.get('login')),
                  String(data.get('password')),
                ),
              )
              form.reset()
            }, 'Signed in.')
          }}
        >
          <label>
            Login
            <input
              name="login"
              autoComplete="username"
              required
              maxLength={100}
            />
          </label>
          <label>
            Password
            <input
              name="password"
              type="password"
              autoComplete="current-password"
              required
              maxLength={128}
            />
          </label>
          <button className="primary-button" disabled={busy}>
            Sign in
          </button>
        </form>
        {error && <p role="alert">{error}</p>}
        {message && <p role="status">{message}</p>}
      </section>
    )

  return (
    <div className="staff-workspace" aria-busy={busy}>
      <div className="staff-toolbar">
        <p>
          Signed in as <strong>{session.login}</strong>
          {access?.owner ? ' · Owner' : ''}
        </p>
        <button
          disabled={busy}
          onClick={() =>
            void act(async () => {
              await signOut()
              setSession(null)
              setAccess(null)
              setRoles([])
              setMembers([])
              setEvents([])
            }, 'Signed out.')
          }
        >
          Sign out
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
      <section className="staff-card">
        <h2>Your access</h2>
        <p>
          {access?.permissions.map((p) => labels[p] || p).join(' · ') ||
            'No permissions granted for this restaurant.'}
        </p>
        <button
          disabled={busy}
          onClick={() => void act(() => load(session), 'Access refreshed.')}
        >
          Refresh access
        </button>
      </section>
      {access?.owner && (
        <>
          <section className="staff-card">
            <h2>Role permissions</h2>
            <p>
              Changes apply immediately to every staff member in the role.
              Financial actions become available when their workflows are
              introduced.
            </p>
            <div className="staff-role-grid">
              {roles.map((role) => (
                <form
                  key={role.id}
                  onSubmit={(e) => {
                    e.preventDefault()
                    const data = new FormData(e.currentTarget)
                    void act(async () => {
                      await staffRequest(
                        tenantPath + `/staff/roles/${role.id}/permissions`,
                        'PUT',
                        {
                          version: role.version,
                          permissions: data.getAll('permission'),
                        },
                      )
                      await load(session)
                    }, 'Permissions saved.')
                  }}
                >
                  <fieldset disabled={busy}>
                    <legend>{role.name}</legend>
                    {permissions.map((p) => (
                      <label className="staff-checkbox" key={p}>
                        <input
                          key={role.version + p}
                          type="checkbox"
                          name="permission"
                          value={p}
                          defaultChecked={role.permissions.includes(p)}
                        />
                        {labels[p]}
                      </label>
                    ))}
                    <button className="primary-button">
                      Save {role.name} permissions
                    </button>
                  </fieldset>
                </form>
              ))}
            </div>
          </section>
          <section className="staff-card">
            <h2>Add staff</h2>
            <form
              onSubmit={(e) => {
                e.preventDefault()
                const form = e.currentTarget
                const data = new FormData(form)
                void act(async () => {
                  await staffRequest(
                    tenantPath + '/staff/memberships',
                    'POST',
                    Object.fromEntries(data),
                  )
                  form.reset()
                  await load(session)
                }, 'Staff account created.')
              }}
            >
              <label>
                Staff login
                <input
                  name="login"
                  required
                  pattern="[a-zA-Z0-9_.@-]+"
                  maxLength={100}
                  autoComplete="off"
                />
              </label>
              <label>
                Initial password
                <input
                  name="password"
                  type="password"
                  minLength={12}
                  maxLength={128}
                  required
                  autoComplete="new-password"
                />
              </label>
              <label>
                Role
                <select name="role_id" required>
                  {roles.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </select>
              </label>
              <button disabled={busy} className="primary-button">
                Create staff account
              </button>
            </form>
          </section>
          <section className="staff-card">
            <h2>Staff members</h2>
            {members.map((member) => (
              <form
                key={member.id}
                className="staff-member"
                onSubmit={(e) => {
                  e.preventDefault()
                  const data = new FormData(e.currentTarget)
                  void act(async () => {
                    await staffRequest(
                      tenantPath + `/staff/memberships/${member.id}`,
                      'PATCH',
                      {
                        role_id: data.get('role_id'),
                        active: data.has('active'),
                      },
                    )
                    await load(session)
                  }, 'Membership saved.')
                }}
              >
                <strong>{member.login}</strong>
                {member.owner ? (
                  <span>Owner · Protected</span>
                ) : (
                  <>
                    <label>
                      Role
                      <select
                        name="role_id"
                        defaultValue={member.role_id || ''}
                      >
                        {roles.map((r) => (
                          <option key={r.id} value={r.id}>
                            {r.name}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="staff-checkbox">
                      <input
                        name="active"
                        type="checkbox"
                        defaultChecked={member.active}
                      />
                      Active
                    </label>
                    <button disabled={busy}>Save access</button>
                  </>
                )}
              </form>
            ))}
          </section>
          <section className="staff-card">
            <h2>Recent access events</h2>
            <div className="staff-table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Time</th>
                    <th>Action</th>
                    <th>Result</th>
                    <th>Actor</th>
                  </tr>
                </thead>
                <tbody>
                  {events.map((event) => (
                    <tr key={event.id}>
                      <td>{new Date(event.created_at).toLocaleString()}</td>
                      <td>{event.action}</td>
                      <td>{event.outcome}</td>
                      <td>{event.actor_id || 'Anonymous'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}

      <section className="staff-card">
        <h2>Change your password</h2>
        <p>Changing your password signs you out on every device.</p>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            const form = e.currentTarget
            const data = new FormData(form)
            void act(async () => {
              await staffRequest(
                '/staff/password',
                'PUT',
                Object.fromEntries(data),
              )
              form.reset()
              setSession(null)
              setAccess(null)
            }, 'Password changed. Sign in again.')
          }}
        >
          <label>
            Current password
            <input
              name="current_password"
              type="password"
              autoComplete="current-password"
              required
              maxLength={128}
            />
          </label>
          <label>
            New password
            <input
              name="new_password"
              type="password"
              autoComplete="new-password"
              required
              minLength={12}
              maxLength={128}
            />
          </label>
          <button className="primary-button" disabled={busy}>
            Change password and sign out
          </button>
        </form>
      </section>
      {access?.permissions.includes('menu.prices.update') && (
        <section className="staff-card">
          <h2>Change a menu price</h2>
          <p>
            The new price applies to future orders. Existing order prices stay
            unchanged.
          </p>
          <form
            onSubmit={(e) => {
              e.preventDefault()
              const data = new FormData(e.currentTarget)
              void act(async () => {
                await staffRequest(
                  tenantPath + `/menu-items/${data.get('item')}/price`,
                  'PUT',
                  { amount: data.get('amount') },
                )
                await load(session)
              }, 'Price updated.')
            }}
          >
            <label>
              Dish
              <select name="item" required>
                {dishes.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              New price (menu currency)
              <input
                name="amount"
                inputMode="decimal"
                pattern="(0|[1-9][0-9]{0,11})[.][0-9]{2}"
                placeholder="7.00"
                required
              />
            </label>
            <button className="primary-button" disabled={busy}>
              Save price
            </button>
          </form>
        </section>
      )}
      {access?.permissions.includes('reports.read') && (
        <section className="staff-card">
          <h2>Order report</h2>
          <button
            disabled={busy}
            onClick={() =>
              void act(
                async () =>
                  setCount(
                    await staffRequest<number>(
                      tenantPath + '/reports/order-count',
                    ),
                  ),
                'Report loaded.',
              )
            }
          >
            Load order count
          </button>
          {count !== null && <p>Total orders: {count}</p>}
        </section>
      )}
    </div>
  )
}
