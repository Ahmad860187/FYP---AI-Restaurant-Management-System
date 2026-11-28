import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import i18n from '../i18n'
import type { TicketLine } from '../api/kitchen'
import { KitchenStartTime } from './KitchenStartTime'

const api = vi.hoisted(() => ({ setDefaultPrepTime: vi.fn() }))
vi.mock('../api/kitchen', () => ({
  setDefaultPrepTime: api.setDefaultPrepTime,
}))

const checkedAt = '2026-11-27T18:00:00Z'
const line = (changes: Partial<TicketLine> = {}): TicketLine => ({
  order_line_id: 'line-1',
  menu_item_id: 'hummus',
  name: 'Hummus',
  quantity: 1,
  status: 'queued',
  start_at: '2026-11-27T18:08:00Z',
  start_time_estimated: false,
  ...changes,
})

afterEach(async () => {
  cleanup()
  vi.clearAllMocks()
  await i18n.changeLanguage('en')
})

test('a queued line shows when to start it, counted on the server clock', () => {
  render(<KitchenStartTime line={line()} checkedAt={checkedAt} canSetDefault />)
  expect(screen.getByText(/^Start in 8 min/)).toBeVisible()
  expect(screen.queryByText(/estimate/)).toBeNull()
  // Only estimates offer a usual time to the head chef.
  expect(screen.queryByRole('button', { name: 'Set usual time' })).toBeNull()
})

test('a line due now says so, and started lines show nothing', () => {
  const { rerender } = render(
    <KitchenStartTime
      line={line({ start_at: '2026-11-27T17:59:00Z' })}
      checkedAt={checkedAt}
      canSetDefault
    />,
  )
  expect(screen.getByText('Start now')).toBeVisible()
  rerender(
    <KitchenStartTime
      line={line({ status: 'preparing', start_at: null })}
      checkedAt={checkedAt}
      canSetDefault
    />,
  )
  expect(screen.queryByText(/Start/)).toBeNull()
})

test('an estimate is marked, and the head chef can set the dish usual time', async () => {
  api.setDefaultPrepTime.mockResolvedValue({
    menu_item_id: 'hummus',
    minutes: 6,
  })
  render(
    <KitchenStartTime
      line={line({ start_time_estimated: true })}
      checkedAt={checkedAt}
      canSetDefault
    />,
  )
  expect(screen.getByText(/estimate/)).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Set usual time' }))
  const save = screen.getByRole('button', { name: 'Save' })
  fireEvent.change(screen.getByLabelText('Usual minutes for Hummus'), {
    target: { value: 'six' },
  })
  expect(save).toBeDisabled()
  fireEvent.change(screen.getByLabelText('Usual minutes for Hummus'), {
    target: { value: '6' },
  })
  fireEvent.click(save)
  expect(await screen.findByText('Usual time saved.')).toBeVisible()
  expect(api.setDefaultPrepTime).toHaveBeenCalledExactlyOnceWith('hummus', 6)
})

test('staff who cannot update the kitchen see the estimate but cannot change it', () => {
  render(
    <KitchenStartTime
      line={line({ start_time_estimated: true })}
      checkedAt={checkedAt}
      canSetDefault={false}
    />,
  )
  expect(screen.getByText(/estimate/)).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Set usual time' })).toBeNull()
})

test('the start time is translated', async () => {
  await i18n.changeLanguage('ar')
  render(<KitchenStartTime line={line()} checkedAt={checkedAt} canSetDefault />)
  expect(screen.getByText(/^ابدأ بعد 8 دقائق/)).toBeVisible()
})
