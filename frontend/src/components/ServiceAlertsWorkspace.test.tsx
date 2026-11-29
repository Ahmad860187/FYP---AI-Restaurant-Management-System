import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import i18n from '../i18n'
import { ApiFailure } from '../api/restaurant'
import type { StationLoad } from '../api/kitchen'
import {
  ALERTS_REFRESH_MS,
  ServiceAlertsWorkspace,
} from './ServiceAlertsWorkspace'

const api = vi.hoisted(() => ({
  restoreSession: vi.fn(),
  staffRequest: vi.fn(),
  getStationLoads: vi.fn(),
  getServiceAlerts: vi.fn(),
  recordAlertAction: vi.fn(),
}))
vi.mock('../api/staff', () => ({
  restoreSession: api.restoreSession,
  staffRequest: api.staffRequest,
  tenantPath: '/restaurants/test',
}))
vi.mock('../api/kitchen', () => ({ getStationLoads: api.getStationLoads }))
vi.mock('../api/alerts', () => ({
  getServiceAlerts: api.getServiceAlerts,
  recordAlertAction: api.recordAlertAction,
}))

const load = (changes: Partial<StationLoad>): StationLoad => ({
  station_id: 'grill',
  name: 'Grill',
  state: 'normal',
  open_items: 2,
  normal_items: 2,
  tables: [],
  expected_delay_minutes: null,
  ...changes,
})

beforeEach(() => {
  api.restoreSession.mockResolvedValue({})
  api.staffRequest.mockResolvedValue({
    owner: false,
    permissions: ['kitchen.read'],
  })
})
afterEach(async () => {
  cleanup()
  vi.clearAllMocks()
  await i18n.changeLanguage('en')
})

test('an overloaded station is one warning with its tables and the expected delay', async () => {
  api.getStationLoads.mockResolvedValue([
    load({
      state: 'overloaded',
      open_items: 5,
      tables: ['T1', 'T2', '#14'],
      expected_delay_minutes: 30,
    }),
    load({ station_id: 'cold', name: 'Cold mezze' }),
  ])
  render(<ServiceAlertsWorkspace />)
  const warning = await screen.findByRole('alert', {
    name: 'Grill is overloaded',
  })
  expect(warning).toHaveTextContent('5 open items, normally up to 2')
  expect(warning).toHaveTextContent('Tables waiting: T1, T2, #14')
  expect(warning).toHaveTextContent('Expected delay: about 30 minutes')
  expect(screen.getAllByRole('alert')).toHaveLength(1)
  expect(screen.queryByText(/All stations/)).toBeNull()
})

test('a station still learning says so and is never called normal', async () => {
  api.getStationLoads.mockResolvedValue([
    load({ state: 'learning', normal_items: null, open_items: 9 }),
  ])
  render(<ServiceAlertsWorkspace />)
  expect(
    await screen.findByText(
      'Grill: still learning its normal level, so no warning yet.',
    ),
  ).toBeVisible()
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.queryByText(/normal level\./)).toBeNull()
})

test('with some stations still learning, only measured ones are called normal', async () => {
  api.getStationLoads.mockResolvedValue([
    load({}),
    load({ station_id: 'cold', name: 'Cold mezze', state: 'learning' }),
  ])
  render(<ServiceAlertsWorkspace />)
  expect(
    await screen.findByText(
      'Stations with enough data are within their normal level.',
    ),
  ).toBeVisible()
  expect(screen.queryByText(/^All stations/)).toBeNull()
})

async function overloadedThen(failure: ApiFailure) {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  api.getStationLoads
    .mockResolvedValueOnce([
      load({
        state: 'overloaded',
        open_items: 5,
        tables: ['T1'],
        expected_delay_minutes: 30,
      }),
    ])
    .mockRejectedValueOnce(failure)
  render(<ServiceAlertsWorkspace />)
  await screen.findByRole('alert', { name: 'Grill is overloaded' })
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ALERTS_REFRESH_MS)
  })
}

test('a refresh refused as signed out drops the warnings and asks to sign in', async () => {
  try {
    await overloadedThen(
      new ApiFailure(401, 'authentication_required', 'Sign in.'),
    )
    expect(
      await screen.findByRole('link', { name: 'Go to staff sign in' }),
    ).toBeVisible()
    expect(screen.queryByText(/Grill is overloaded/)).toBeNull()
  } finally {
    vi.useRealTimers()
  }
})

test('a refresh refused for permission drops the warnings', async () => {
  try {
    await overloadedThen(
      new ApiFailure(403, 'permission_denied', 'No permission.'),
    )
    expect(
      await screen.findByText('Your role cannot see kitchen stations.'),
    ).toBeVisible()
    expect(screen.queryByText(/Grill is overloaded/)).toBeNull()
  } finally {
    vi.useRealTimers()
  }
})

test('an account change drops the previous warnings and checks access again', async () => {
  api.getStationLoads.mockResolvedValueOnce([
    load({ state: 'overloaded', open_items: 5, expected_delay_minutes: 30 }),
  ])
  render(<ServiceAlertsWorkspace />)
  await screen.findByRole('alert', { name: 'Grill is overloaded' })
  api.staffRequest.mockResolvedValue({ owner: false, permissions: [] })
  act(() => {
    window.dispatchEvent(new Event('staff-session-changed'))
  })
  expect(
    await screen.findByText('Your role cannot see kitchen stations.'),
  ).toBeVisible()
  expect(screen.queryByText(/Grill is overloaded/)).toBeNull()
})

test('a failed access check can be tried again', async () => {
  api.staffRequest.mockRejectedValueOnce(new Error('offline'))
  api.getStationLoads.mockResolvedValue([load({})])
  render(<ServiceAlertsWorkspace />)
  expect(await screen.findByText('Could not check your access.')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
  expect(
    await screen.findByText('All stations are within their normal level.'),
  ).toBeVisible()
})

test('staff without kitchen access are told so and nothing is fetched', async () => {
  api.staffRequest.mockResolvedValue({ owner: false, permissions: [] })
  render(<ServiceAlertsWorkspace />)
  expect(
    await screen.findByText('Your role cannot see kitchen stations.'),
  ).toBeVisible()
  expect(api.getStationLoads).not.toHaveBeenCalled()
})

test('signed-out staff are sent to sign in', async () => {
  api.restoreSession.mockRejectedValue(
    new ApiFailure(401, 'authentication_required', 'Sign in.'),
  )
  render(<ServiceAlertsWorkspace />)
  expect(
    await screen.findByRole('link', { name: 'Go to staff sign in' }),
  ).toHaveAttribute('href', '#/staff')
})

test('the warning is translated', async () => {
  await i18n.changeLanguage('ar')
  api.getStationLoads.mockResolvedValue([
    load({
      state: 'overloaded',
      open_items: 5,
      tables: ['T1'],
      expected_delay_minutes: 3,
    }),
  ])
  render(<ServiceAlertsWorkspace />)
  const warning = await screen.findByRole('alert')
  expect(warning).toHaveTextContent('Grill مثقلة بالطلبات')
  expect(warning).toHaveTextContent('التأخير المتوقع: نحو 3 دقائق')
})

const tableAlert = {
  id: 'alert-1',
  table_label: 'T4',
  detected_at: '2026-11-27T19:00:00Z',
  item_name: 'Hummus',
  station_name: 'Cold mezze',
  waited_minutes: 25,
  usual_minutes: 15,
  suggestion: 'check_station' as const,
}

test('the manager on duty sees a table warning: table, what is unusual, one action', async () => {
  api.staffRequest.mockResolvedValue({
    owner: false,
    permissions: ['orders.read', 'kitchen.read', 'staff.schedule.manage'],
  })
  api.getStationLoads.mockResolvedValue([load({})])
  api.getServiceAlerts.mockResolvedValue({
    business_date: '2026-11-27',
    on_duty: true,
    alerts: [
      tableAlert,
      {
        ...tableAlert,
        id: 'alert-2',
        table_label: 'T9',
        suggestion: 'serve_ready',
      },
    ],
    learning: false,
  })
  render(<ServiceAlertsWorkspace />)
  const t4 = await screen.findByRole('alert', { name: 'Table T4' })
  expect(t4).toHaveTextContent('Hummus has waited 25 min (usually up to 15)')
  expect(t4).toHaveTextContent(
    'Ask Cold mezze about Hummus and tell the guests how long.',
  )
  expect(screen.getByRole('alert', { name: 'Table T9' })).toHaveTextContent(
    'Take the ready Hummus to the table now.',
  )
})

test('kitchen staff without the orders grant see stations but no table warnings', async () => {
  api.getStationLoads.mockResolvedValue([load({})])
  render(<ServiceAlertsWorkspace />)
  await screen.findByText('All stations are within their normal level.')
  expect(api.getServiceAlerts).not.toHaveBeenCalled()
})

test('tables are not judged while their dishes have too little history', async () => {
  api.staffRequest.mockResolvedValue({
    owner: false,
    permissions: ['orders.read', 'kitchen.read', 'staff.schedule.manage'],
  })
  api.getStationLoads.mockResolvedValue([])
  api.getServiceAlerts.mockResolvedValue({
    business_date: '2026-11-27',
    on_duty: true,
    alerts: [],
    learning: true,
  })
  render(<ServiceAlertsWorkspace />)
  expect(
    await screen.findByText(
      'Dishes on open tables do not have enough history yet, so tables are not judged.',
    ),
  ).toBeVisible()
  expect(screen.queryByRole('alert')).toBeNull()
})

test('a slow restaurant shows one service-wide note instead of a warning per table', async () => {
  api.staffRequest.mockResolvedValue({
    owner: false,
    permissions: ['orders.read', 'kitchen.read', 'staff.schedule.manage'],
  })
  api.getStationLoads.mockResolvedValue([])
  api.getServiceAlerts.mockResolvedValue({
    business_date: '2026-11-27',
    on_duty: true,
    alerts: [],
    learning: false,
    service_note: {
      detected_at: '2026-11-27T19:00:00Z',
      slow_tables: 3,
      open_tables: 4,
    },
    not_notified: 3,
  })
  render(<ServiceAlertsWorkspace />)
  const note = await screen.findByRole('alert', {
    name: 'The whole restaurant is slow',
  })
  expect(note).toHaveTextContent('3 of 4 tables are waiting longer than usual.')
  expect(note).toHaveTextContent(/First found slow today at \d{2}:\d{2}/)
  expect(screen.getAllByRole('alert')).toHaveLength(1)
  expect(screen.queryByText(/limit of 5 warnings/)).toBeNull()
})

test('tables held back by the cap are counted, not warned one by one', async () => {
  api.staffRequest.mockResolvedValue({
    owner: false,
    permissions: ['orders.read', 'kitchen.read', 'staff.schedule.manage'],
  })
  api.getStationLoads.mockResolvedValue([])
  api.getServiceAlerts.mockResolvedValue({
    business_date: '2026-11-27',
    on_duty: true,
    alerts: [tableAlert],
    learning: false,
    service_note: null,
    not_notified: 2,
  })
  render(<ServiceAlertsWorkspace />)
  expect(
    await screen.findByText(
      '2 more slow tables are not warned separately: the limit of 5 warnings this service is reached.',
    ),
  ).toBeVisible()
  expect(screen.getAllByRole('alert')).toHaveLength(1)
})

test('a read that finishes as the account changes never shows the old account', async () => {
  let finish: (value: unknown) => void = () => {}
  api.getStationLoads.mockImplementationOnce(
    () => new Promise((resolve) => (finish = resolve)),
  )
  render(<ServiceAlertsWorkspace />)
  await vi.waitFor(() => expect(api.getStationLoads).toHaveBeenCalled())
  // The new account's access check is still on its way.
  api.staffRequest.mockImplementation(() => new Promise(() => {}))
  await act(async () => {
    window.dispatchEvent(new Event('staff-session-changed'))
    finish([
      load({ state: 'overloaded', open_items: 5, expected_delay_minutes: 30 }),
    ])
    await Promise.resolve()
  })
  expect(screen.queryByText(/Grill is overloaded/)).toBeNull()
})

test('replacing a slow read does not report its cancellation as an error', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    api.getStationLoads
      .mockImplementationOnce(
        (signal: AbortSignal) =>
          new Promise((_, reject) =>
            signal.addEventListener('abort', () =>
              reject(new DOMException('Aborted', 'AbortError')),
            ),
          ),
      )
      .mockImplementationOnce(() => new Promise(() => {}))
    render(<ServiceAlertsWorkspace />)
    await vi.waitFor(() => expect(api.getStationLoads).toHaveBeenCalled())
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ALERTS_REFRESH_MS)
    })
    // The first read was cancelled on purpose and the second is still on its way.
    await act(async () => {
      await Promise.resolve()
    })
    expect(api.getStationLoads).toHaveBeenCalledTimes(2)
    expect(screen.queryByText(/Aborted/)).toBeNull()
    expect(screen.queryByRole('alert')).toBeNull()
  } finally {
    vi.useRealTimers()
  }
})

test('one touch on the suggested action records it on the visit warning', async () => {
  api.staffRequest.mockResolvedValue({
    owner: false,
    permissions: ['orders.read', 'kitchen.read', 'staff.schedule.manage'],
  })
  api.getStationLoads.mockResolvedValue([])
  api.getServiceAlerts.mockResolvedValue({
    business_date: '2026-11-27',
    on_duty: true,
    alerts: [tableAlert],
    learning: false,
    service_note: null,
    not_notified: 0,
  })
  api.recordAlertAction.mockResolvedValue({
    ...tableAlert,
    action: 'check_station',
    acted_at: '2026-11-27T19:05:00Z',
  })
  render(<ServiceAlertsWorkspace />)
  fireEvent.click(
    await screen.findByRole('button', {
      name: 'Ask Cold mezze about Hummus and tell the guests how long.',
    }),
  )
  expect(
    await screen.findByText(
      /^Done: Ask Cold mezze about Hummus and tell the guests how long\./,
    ),
  ).toBeVisible()
  expect(api.recordAlertAction).toHaveBeenCalledExactlyOnceWith(
    'alert-1',
    'check_station',
  )
  expect(
    screen.queryByRole('button', { name: 'Handled another way' }),
  ).toBeNull()
})

test('the manager can record that they handled it another way', async () => {
  api.staffRequest.mockResolvedValue({
    owner: false,
    permissions: ['orders.read', 'kitchen.read', 'staff.schedule.manage'],
  })
  api.getStationLoads.mockResolvedValue([])
  api.getServiceAlerts.mockResolvedValue({
    business_date: '2026-11-27',
    on_duty: true,
    alerts: [tableAlert],
    learning: false,
    service_note: null,
    not_notified: 0,
  })
  api.recordAlertAction.mockRejectedValueOnce(new Error('offline'))
  render(<ServiceAlertsWorkspace />)
  fireEvent.click(
    await screen.findByRole('button', { name: 'Handled another way' }),
  )
  expect(
    await screen.findByText('Could not record that. Try again.'),
  ).toBeVisible()
  expect(api.recordAlertAction).toHaveBeenCalledWith('alert-1', 'other')
})

test('a check that started before the action does not bring the buttons back', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    api.staffRequest.mockResolvedValue({
      owner: false,
      permissions: ['orders.read', 'kitchen.read', 'staff.schedule.manage'],
    })
    api.getStationLoads.mockResolvedValue([])
    const before = {
      business_date: '2026-11-27',
      on_duty: true,
      alerts: [tableAlert],
      learning: false,
      service_note: null,
      not_notified: 0,
    }
    let late: (value: unknown) => void = () => {}
    api.getServiceAlerts
      .mockResolvedValueOnce(before)
      .mockImplementationOnce(() => new Promise((resolve) => (late = resolve)))
    api.recordAlertAction.mockResolvedValue({
      ...tableAlert,
      action: 'check_station',
      acted_at: '2026-11-27T19:05:00Z',
    })
    render(<ServiceAlertsWorkspace />)
    const action = await screen.findByRole('button', {
      name: 'Ask Cold mezze about Hummus and tell the guests how long.',
    })
    // The next check starts, then the manager taps while it is still on its way.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ALERTS_REFRESH_MS)
    })
    fireEvent.click(action)
    await screen.findByText(/^Done: /)
    await act(async () => {
      late(before)
      await Promise.resolve()
    })
    expect(screen.getByText(/^Done: /)).toBeVisible()
    expect(
      screen.queryByRole('button', { name: 'Handled another way' }),
    ).toBeNull()
  } finally {
    vi.useRealTimers()
  }
})

test('a clock-out clears table alerts on the next poll and keeps station status', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    api.staffRequest.mockResolvedValue({
      permissions: ['orders.read', 'kitchen.read', 'staff.schedule.manage'],
    })
    api.getStationLoads.mockResolvedValue([load({})])
    api.getServiceAlerts
      .mockResolvedValueOnce({
        on_duty: true,
        alerts: [
          {
            ...tableAlert,
            kind: 'remake',
            incident_count: 1,
            usual_count: 0,
            suggestion: 'confirm_remake',
          },
        ],
      })
      .mockResolvedValue({ on_duty: false, alerts: [], learning: false })
    render(<ServiceAlertsWorkspace />)
    const warning = await screen.findByRole('alert', { name: 'Table T4' })
    expect(warning).toHaveTextContent('1 dish remake (usually up to 0)')
    expect(warning).toHaveTextContent(
      'Confirm the replacement with the kitchen',
    )
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ALERTS_REFRESH_MS)
    })
    expect(screen.queryByRole('alert', { name: 'Table T4' })).toBeNull()
    expect(
      screen.getByText('Table warnings go to the manager on duty.'),
    ).toBeVisible()
    expect(
      screen.getByText('All stations are within their normal level.'),
    ).toBeVisible()
  } finally {
    vi.useRealTimers()
  }
})
