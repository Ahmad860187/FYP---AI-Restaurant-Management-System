import { useTranslation } from 'react-i18next'
import { useEffect, useState } from 'react'
import { ApiFailure } from '../api/restaurant'
import type { ApiMenu } from '../api/restaurant'
import { watchMenu } from '../api/liveMenu'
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
import { StaffSchedule } from './StaffSchedule'
import { PayrollHours, StaffTimeClock } from './StaffHours'
import './StaffWorkspace.css'
import { ConnectionRequired, requireConnection } from '../connectivity'
import { money } from '../domain/menu'
import { InvoiceEntry } from './InvoiceEntry'

const permissions = [
  'discounts.apply',
  'orders.void',
  'payments.refund',
  'menu.prices.update',
  'menu.recipes.manage',
  'reports.read',
  'orders.read',
  'orders.create',
  'kitchen.read',
  'kitchen.update',
  'kitchen.prep_time.manage',
  'staff.schedule.manage',
  'staff.payroll.read',
  'brief.read',
]

function signInErrorKey(failure: unknown) {
  if (failure instanceof ConnectionRequired)
    return `connection.${failure.reason}` as const
  if (failure instanceof ApiFailure) {
    if (failure.code === 'invalid_credentials')
      return 'staff.signInInvalidCredentials'
    if (failure.code === 'login_throttled') return 'staff.signInThrottled'
  }
  return 'staff.signInFailed'
}

type StaffError = string | { key: ReturnType<typeof signInErrorKey> }

export function StaffWorkspace() {
  const { t, i18n } = useTranslation()
  const roleLabel = (name: string) => {
    switch (name) {
      case 'Manager':
        return t('staff.Manager')
      case 'Waiter':
        return t('staff.Waiter')
      case 'Cashier':
        return t('staff.Cashier')
      case 'Kitchen':
        return t('staff.Kitchen')
      case 'Head Chef':
        return t('menuConfig.headChef')
      default:
        return name
    }
  }
  const labels: Record<string, string> = {
    'discounts.apply': t('staff.discounts'),
    'orders.void': t('staff.void'),
    'payments.refund': t('staff.refund'),
    'menu.prices.update': t('staff.prices'),
    'menu.recipes.manage': t('menuConfig.permission'),
    'reports.read': t('staff.reports'),
    'orders.read': t('staff.readOrders'),
    'orders.create': t('staff.createOrders'),
    'kitchen.read': t('staff.readKitchen'),
    'kitchen.update': t('staff.updateKitchen'),
    'kitchen.prep_time.manage': t('staff.managePrepTimes'),
    'staff.schedule.manage': t('schedule.permission'),
    'staff.payroll.read': t('hours.permission'),
    'brief.read': t('staff.readBrief'),
  }

  const [session, setSession] = useState<StaffSession | null>(null)
  const [access, setAccess] = useState<StaffAccess | null>(null)
  const canManageSchedule =
    access?.permissions.includes('staff.schedule.manage') ?? false
  const [roles, setRoles] = useState<StaffRole[]>([])
  const [members, setMembers] = useState<StaffMember[]>([])
  const [events, setEvents] = useState<StaffEvent[]>([])
  const [busy, setBusy] = useState(true)
  const [message, setMessage] = useState('')
  const [error, setError] = useState<StaffError>('')
  const errorMessage = typeof error === 'string' ? error : t(error.key)
  const [dishes, setDishes] = useState<ApiMenu['items']>([])
  const [menuVersion, setMenuVersion] = useState(0)
  const mayPrice = access?.permissions.includes('menu.prices.update')
  const [count, setCount] = useState<number | null>(null)

  async function load(next: StaffSession) {
    setSession(next)
    const rights = await staffRequest<StaffAccess>(tenantPath + '/staff/access')
    setAccess(rights)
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

  useEffect(() => {
    if (!mayPrice) return
    return watchMenu(
      (menu) => setDishes(menu.items),
      (failure) => setError(String(failure)),
    )
  }, [mayPrice, access?.user_id, menuVersion])

  async function act(
    operation: () => Promise<unknown>,
    success: string,
    action?: 'signIn',
  ) {
    setBusy(true)
    setError('')
    setMessage('')
    try {
      requireConnection()
      await operation()
      setMessage(success)
    } catch (e) {
      if (action === 'signIn') setError({ key: signInErrorKey(e) })
      else setError(e instanceof Error ? e.message : t('staff.saveError'))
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
        <h2>{t('staff.signInHeading')}</h2>
        <p>{t('staff.signInIntro')}</p>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            const form = e.currentTarget
            const data = new FormData(form)
            void act(
              async () => {
                await load(
                  await signIn(
                    String(data.get('login')),
                    String(data.get('password')),
                  ),
                )
                form.reset()
              },
              t('staff.signedIn'),
              'signIn',
            )
          }}
        >
          <label>
            {t('staff.login')}
            <input
              name="login"
              autoComplete="username"
              required
              maxLength={100}
            />
          </label>
          <label>
            {t('staff.password')}
            <input
              name="password"
              type="password"
              autoComplete="current-password"
              required
              maxLength={128}
            />
          </label>
          <button className="primary-button" disabled={busy}>
            {t('staff.signIn')}
          </button>
        </form>
        {errorMessage && <p role="alert">{errorMessage}</p>}
        {message && <p role="status">{message}</p>}
      </section>
    )

  return (
    <div className="staff-workspace" aria-busy={busy}>
      <div className="staff-toolbar">
        <p>
          {t('staff.signedInAs')} <strong>{session.login}</strong>
          {access?.owner ? ' · ' + t('staff.owner') : ''}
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
            }, t('staff.signedOut'))
          }
        >
          {t('staff.signOut')}
        </button>
      </div>
      {errorMessage && <p role="alert">{errorMessage}</p>}
      {message && <p role="status">{message}</p>}
      <section className="staff-card staff-access-card">
        <div className="staff-access-heading">
          <h2>{t('staff.access')}</h2>
          <button
            disabled={busy}
            onClick={() => void act(() => load(session), t('staff.refreshed'))}
          >
            {t('staff.refresh')}
          </button>
        </div>
        {access?.permissions.length ? (
          <ul className="staff-permission-list" aria-label={t('staff.access')}>
            {access.permissions.map((permission) => (
              <li key={permission}>{labels[permission] || permission}</li>
            ))}
          </ul>
        ) : (
          <p>{t('staff.noGrants')}</p>
        )}
      </section>
      {access && (
        <StaffSchedule
          key={access.user_id + ':' + canManageSchedule}
          canManage={canManageSchedule}
        />
      )}
      {access && <StaffTimeClock key={access.user_id + ':clock'} />}
      {access?.permissions.includes('staff.payroll.read') && (
        <PayrollHours key={access.user_id + ':payroll'} />
      )}
      {access?.owner && (
        <>
          <InvoiceEntry />
          <section className="staff-card">
            <h2>{t('staff.rolePermissions')}</h2>
            <p>{t('staff.roleIntro')}</p>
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
                    }, t('staff.permissionsSaved'))
                  }}
                >
                  <fieldset disabled={busy}>
                    <legend>{roleLabel(role.name)}</legend>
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
                      {t('staff.saveRole', { role: roleLabel(role.name) })}
                    </button>
                  </fieldset>
                </form>
              ))}
            </div>
          </section>
          <section className="staff-card">
            <h2>{t('staff.addStaff')}</h2>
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
                }, t('staff.created'))
              }}
            >
              <label>
                {t('staff.staffLogin')}
                <input
                  name="login"
                  required
                  pattern="[a-zA-Z0-9_.@-]+"
                  maxLength={100}
                  autoComplete="off"
                />
              </label>
              <label>
                {t('staff.initialPassword')}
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
                {t('staff.role')}
                <select name="role_id" required>
                  {roles.map((r) => (
                    <option key={r.id} value={r.id}>
                      {roleLabel(r.name)}
                    </option>
                  ))}
                </select>
              </label>
              <button disabled={busy} className="primary-button">
                {t('staff.create')}
              </button>
            </form>
          </section>
          <section className="staff-card">
            <h2>{t('staff.members')}</h2>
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
                  }, t('staff.memberSaved'))
                }}
              >
                <strong>{member.login}</strong>
                {member.owner ? (
                  <span>{t('staff.protected')}</span>
                ) : (
                  <>
                    <label>
                      {t('staff.role')}
                      <select
                        name="role_id"
                        defaultValue={member.role_id || ''}
                      >
                        {roles.map((r) => (
                          <option key={r.id} value={r.id}>
                            {roleLabel(r.name)}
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
                      {t('staff.active')}
                    </label>
                    <button disabled={busy}>{t('staff.saveAccess')}</button>
                  </>
                )}
              </form>
            ))}
          </section>
          <section className="staff-card">
            <h2>{t('staff.events')}</h2>
            <div className="staff-table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>{t('staff.time')}</th>
                    <th>{t('staff.action')}</th>
                    <th>{t('staff.result')}</th>
                    <th>{t('staff.actor')}</th>
                  </tr>
                </thead>
                <tbody>
                  {events.map((event) => (
                    <tr key={event.id}>
                      <td>
                        {new Date(event.created_at).toLocaleString(
                          i18n.resolvedLanguage,
                        )}
                      </td>
                      <td>{event.action}</td>
                      <td>
                        {event.outcome === 'allowed'
                          ? t('staff.allowed')
                          : event.outcome === 'denied'
                            ? t('staff.denied')
                            : event.outcome}
                      </td>
                      <td>{event.actor_id || t('staff.anonymous')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}

      <section className="staff-card">
        <h2>{t('staff.changePassword')}</h2>
        <p>{t('staff.passwordIntro')}</p>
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
            }, t('staff.passwordChanged'))
          }}
        >
          <label>
            {t('staff.currentPassword')}
            <input
              name="current_password"
              type="password"
              autoComplete="current-password"
              required
              maxLength={128}
            />
          </label>
          <label>
            {t('staff.newPassword')}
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
            {t('staff.changeAndOut')}
          </button>
        </form>
      </section>
      {mayPrice && (
        <section className="staff-card">
          <h2>{t('staff.changePrice')}</h2>
          <p>{t('staff.priceIntro')}</p>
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
                setMenuVersion((value) => value + 1)
                await load(session)
              }, t('staff.priceUpdated'))
            }}
          >
            <label>
              {t('staff.dish')}
              <select name="item" required>
                {dishes.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} · {money(d.price, i18n.resolvedLanguage ?? 'en')}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t('staff.newPrice')}
              <input
                name="amount"
                inputMode="decimal"
                pattern="(0|[1-9][0-9]{0,11})[.][0-9]{2}"
                placeholder="7.00"
                required
              />
            </label>
            <button className="primary-button" disabled={busy}>
              {t('staff.savePrice')}
            </button>
          </form>
        </section>
      )}
      {access?.permissions.includes('reports.read') && (
        <section className="staff-card">
          <h2>{t('staff.report')}</h2>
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
                t('staff.reportLoaded'),
              )
            }
          >
            {t('staff.loadCount')}
          </button>
          {count !== null && <p>{t('staff.total', { count })}</p>}
        </section>
      )}
    </div>
  )
}
