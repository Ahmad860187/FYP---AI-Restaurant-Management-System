import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiFailure } from '../api/restaurant'
import { restoreSession, staffRequest, tenantPath } from '../api/staff'
import type { StaffAccess } from '../api/staff'
import type { components } from '../api/schema'
import { Icon } from './Icon'

export type BriefStatus = 'hidden' | 'available' | 'ready'

export function SidebarAccount({
  onBriefStatus,
  onMenuAccess,
}: {
  onBriefStatus?: (status: BriefStatus) => void
  onMenuAccess?: (allowed: boolean) => void
}) {
  const { t } = useTranslation()
  const [account, setAccount] = useState<{
    login: string
    owner: boolean
  } | null>(null)
  const [scheduleNotice, setScheduleNotice] = useState(false)
  const [status, setStatus] = useState<
    'checking' | 'signedIn' | 'signedOut' | 'unavailable'
  >('checking')
  useEffect(() => {
    let version = 0
    async function refresh() {
      const request = ++version
      try {
        const session = await restoreSession()
        const access = await staffRequest<StaffAccess>(
          tenantPath + '/staff/access',
        )
        if (request !== version) return
        setAccount({ login: session.login, owner: access.owner })
        setStatus('signedIn')
        onMenuAccess?.(
          access.owner || access.permissions?.includes('menu.recipes.manage'),
        )
        const allowed =
          access.owner || access.permissions?.includes('reports.read')
        if (!allowed) onBriefStatus?.('hidden')
        const [preview, notice] = await Promise.all([
          staffRequest<{ unread_weeks: string[] }>(
            tenantPath + '/staff/schedule?preview=true',
          ).catch(() => null),
          allowed && onBriefStatus
            ? staffRequest<components['schemas']['BriefNotice']>(
                tenantPath + '/insights/brief/notice',
              ).catch(() => null)
            : null,
        ])
        if (request !== version) return
        setScheduleNotice(Boolean(preview?.unread_weeks?.length))
        if (allowed) onBriefStatus?.(notice?.shift ? 'ready' : 'available')
      } catch (error) {
        if (request !== version) return
        setAccount(null)
        onMenuAccess?.(false)
        setScheduleNotice(false)
        onBriefStatus?.('hidden')
        setStatus(
          error instanceof ApiFailure && error.status === 401
            ? 'signedOut'
            : 'unavailable',
        )
      }
    }
    void refresh()
    const update = () => {
      void refresh()
    }
    const changeAccount = () => {
      setAccount(null)
      onMenuAccess?.(false)
      setScheduleNotice(false)
      onBriefStatus?.('hidden')
      update()
    }
    const poll = window.setInterval(() => {
      if (document.visibilityState === 'visible') update()
    }, 30_000)
    window.addEventListener('staff-session-changed', changeAccount)
    window.addEventListener('hashchange', update)
    window.addEventListener('staff-schedule-published', update)
    window.addEventListener('staff-schedule-seen', update)
    window.addEventListener('focus', update)
    return () => {
      version++
      window.clearInterval(poll)
      window.removeEventListener('staff-session-changed', changeAccount)
      window.removeEventListener('hashchange', update)
      window.removeEventListener('staff-schedule-published', update)
      window.removeEventListener('staff-schedule-seen', update)
      window.removeEventListener('focus', update)
    }
  }, [onBriefStatus, onMenuAccess])
  return (
    <a className="sidebar-account" href="#/staff">
      <span className="sidebar-account-avatar" aria-hidden="true">
        {account ? (
          account.login.slice(0, 1).toUpperCase()
        ) : (
          <svg
            width="20"
            height="20"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.6"
          >
            <circle cx="12" cy="8" r="3.5" />
            <path d="M5 21v-2a7 7 0 0 1 14 0v2" />
          </svg>
        )}
      </span>
      <span className="sidebar-account-copy">
        <small>{t(`account.${status}`)}</small>
        <strong>{account?.login ?? t('account.openStaff')}</strong>
        {scheduleNotice && <span>{t('schedule.notice')}</span>}
        {account && (
          <span>{account.owner ? t('staff.owner') : t('account.staff')}</span>
        )}
      </span>
      <Icon name="chevron" size={14} />
    </a>
  )
}
