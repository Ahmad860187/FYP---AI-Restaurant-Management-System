import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { ApiFailure } from '../api/restaurant'
import i18n from '../i18n'
import { PayrollHours, StaffTimeClock } from './StaffHours'

const staffRequest = vi.hoisted(() => vi.fn())
vi.mock('../api/staff', () => ({
  staffRequest,
  tenantPath: '/restaurants/test',
}))

const clockPath = '/restaurants/test/staff/time-clock'
const reportPath =
  '/restaurants/test/staff/payroll?start_date=2026-11-23&end_date=2026-11-29'
const timestamp = '2026-11-27T10:00:00Z'

function clock(version: number, clockedIn: boolean) {
  return {
    version,
    clocked_in: clockedIn,
    starts_at: version > 0 ? timestamp : null,
    ends_at: version > 0 && !clockedIn ? timestamp : null,
  }
}

beforeEach(async () => {
  staffRequest.mockReset()
  await i18n.changeLanguage('en')
})

afterEach(cleanup)

test('the time clock submits the displayed version for clock-in and clock-out', async () => {
  staffRequest
    .mockResolvedValueOnce(clock(0, false))
    .mockResolvedValueOnce(clock(1, true))
    .mockResolvedValueOnce(clock(2, false))
  render(<StaffTimeClock />)
  fireEvent.click(await screen.findByRole('button', { name: 'Clock in' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Clock out' }))
  expect(await screen.findByRole('button', { name: 'Clock in' })).toBeEnabled()
  expect(staffRequest).toHaveBeenNthCalledWith(2, clockPath, 'PUT', {
    clocked_in: true,
    version: 0,
  })
  expect(staffRequest).toHaveBeenNthCalledWith(3, clockPath, 'PUT', {
    clocked_in: false,
    version: 1,
  })
})

test('a stale clock reloads with translated feedback and uses the new version', async () => {
  await i18n.changeLanguage('fr')
  staffRequest
    .mockResolvedValueOnce(clock(0, false))
    .mockRejectedValueOnce(
      new ApiFailure(409, 'clock_changed', 'Refresh and try again.'),
    )
    .mockResolvedValueOnce(clock(3, true))
    .mockResolvedValueOnce(clock(4, false))
  render(<StaffTimeClock />)
  fireEvent.click(
    await screen.findByRole('button', { name: i18n.t('hours.clockIn') }),
  )
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Le pointage a changé. L’état actuel est affiché.',
  )
  const clockOut = screen.getByRole('button', {
    name: i18n.t('hours.clockOut'),
  })
  expect(clockOut).toBeEnabled()
  expect(staffRequest).toHaveBeenNthCalledWith(3, clockPath)
  fireEvent.click(clockOut)
  expect(
    await screen.findByRole('button', { name: i18n.t('hours.clockIn') }),
  ).toBeEnabled()
  expect(staffRequest).toHaveBeenNthCalledWith(4, clockPath, 'PUT', {
    clocked_in: false,
    version: 3,
  })
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

function chooseDates(start: string, end: string) {
  fireEvent.change(screen.getByLabelText(i18n.t('hours.from')), {
    target: { value: start },
  })
  fireEvent.change(screen.getByLabelText(i18n.t('hours.through')), {
    target: { value: end },
  })
  fireEvent.click(screen.getByRole('button', { name: i18n.t('hours.load') }))
}

test('payroll shows missing clock-outs and downloads literal staff names with exact seconds', async () => {
  staffRequest.mockResolvedValueOnce({
    start_date: '2026-11-23',
    end_date: '2026-11-29',
    timezone: 'Asia/Beirut',
    rows: [
      {
        member_id: 'employee-a',
        login: '-synthetic',
        scheduled_seconds: 5400,
        actual_seconds: 900,
        open_punch: true,
      },
      {
        member_id: 'employee-b',
        login: '@synthetic',
        scheduled_seconds: 1800,
        actual_seconds: 1800,
        open_punch: false,
      },
    ],
  })
  render(<PayrollHours />)
  chooseDates('2026-11-23', '2026-11-29')
  const row = within(await screen.findByRole('row', { name: /-synthetic/ }))
  expect(row.getByRole('cell', { name: '1.50' })).toBeVisible()
  expect(row.getByRole('cell', { name: '0.25' })).toBeVisible()
  expect(row.getByText('Missing clock-out')).toBeVisible()
  expect(staffRequest).toHaveBeenCalledExactlyOnceWith(reportPath)
  const download = screen.getByRole('link', { name: 'Download payroll CSV' })
  expect(download).toHaveAttribute(
    'download',
    'payroll-2026-11-23-2026-11-29.csv',
  )
  const href = download.getAttribute('href') ?? ''
  const csv = decodeURIComponent(href.split(',')[1])
  expect(csv.split('\r\n')).toEqual([
    'staff,scheduled_hours,actual_hours,scheduled_seconds,actual_seconds,open_punch',
    '"\'-synthetic",1.50,0.25,5400,900,true',
    '"\'@synthetic",0.50,0.50,1800,1800,false',
  ])
})

test('opens the scheduled and actual records for the selected payroll row', async () => {
  const heading = {
    start_date: '2026-11-23',
    end_date: '2026-11-29',
    timezone: 'Asia/Beirut',
  }
  const row = {
    member_id: 'employee-a',
    login: 'synthetic.employee',
    scheduled_seconds: 3600,
    actual_seconds: 0,
    open_punch: true,
  }
  const interval = {
    starts_at: '2026-11-23T08:00:00Z',
    ends_at: '2026-11-23T09:00:00Z',
    counted_from: '2026-11-23T08:00:00Z',
    counted_until: '2026-11-23T09:00:00Z',
    counted_microseconds: 3600000000,
  }
  staffRequest
    .mockResolvedValueOnce({ ...heading, rows: [row] })
    .mockResolvedValueOnce({
      ...heading,
      row,
      record_count: 2,
      next_offset: null,
      records: [
        { ...interval, id: 'shift-a', kind: 'shift' },
        {
          id: 'punch-a',
          kind: 'punch',
          starts_at: interval.starts_at,
          ends_at: null,
          counted_from: null,
          counted_until: null,
          counted_microseconds: null,
        },
      ],
    })
  render(<PayrollHours />)
  chooseDates('2026-11-23', '2026-11-29')
  const button = await screen.findByRole('button', { name: 'View evidence' })
  HTMLDialogElement.prototype.showModal ??= function () {
    this.open = true
  }
  HTMLDialogElement.prototype.close ??= function () {
    this.open = false
  }
  fireEvent.click(button)
  expect(await screen.findByText('Published shift')).toBeVisible()
  expect(screen.getByText('Open punch · excluded from totals')).toBeVisible()
  const requested = new URLSearchParams({
    member_id: 'employee-a',
    start_date: '2026-11-23',
    end_date: '2026-11-29',
    offset: '0',
    limit: '50',
  })
  expect(staffRequest).toHaveBeenNthCalledWith(
    2,
    '/restaurants/test/staff/payroll/evidence?' + requested,
    'GET',
    undefined,
    expect.any(AbortSignal),
  )
})

test('payroll explains reversed and unsupported dates in the selected language', async () => {
  await i18n.changeLanguage('fr')
  staffRequest.mockRejectedValueOnce(
    new ApiFailure(
      422,
      'invalid_payroll_period',
      'Choose a period of at most 366 days.',
    ),
  )
  render(<PayrollHours />)
  chooseDates('2026-11-29', '2026-11-23')
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'La date de fin doit être égale ou postérieure à la date de début.',
  )
  expect(staffRequest).not.toHaveBeenCalled()
  chooseDates('2024-11-23', '2026-11-29')
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Choisissez une période de paie valide de 366 jours au maximum.',
  )
})
