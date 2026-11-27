import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import i18n from '../i18n'
import { ApiFailure } from '../api/restaurant'
import type { StationLoad } from '../api/kitchen'
import { ServiceAlertsWorkspace } from './ServiceAlertsWorkspace'

const api = vi.hoisted(() => ({
  restoreSession: vi.fn(),
  staffRequest: vi.fn(),
  getStationLoads: vi.fn(),
}))
vi.mock('../api/staff', () => ({
  restoreSession: api.restoreSession,
  staffRequest: api.staffRequest,
  tenantPath: '/restaurants/test',
}))
vi.mock('../api/kitchen', () => ({ getStationLoads: api.getStationLoads }))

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

test('a station still learning says so and raises no warning', async () => {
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
  expect(
    screen.getByText('All stations are within their normal level.'),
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
