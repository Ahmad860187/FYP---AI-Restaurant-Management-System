import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import i18n from '../i18n'
import type { TicketLine } from '../api/kitchen'
import { KitchenStartTime, SAVED_MESSAGE_MS } from './KitchenStartTime'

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

test('only whole minutes from 1 to 240 can be saved, and the range is shown', () => {
  render(
    <KitchenStartTime
      line={line({ start_time_estimated: true })}
      checkedAt={checkedAt}
      canSetDefault
    />,
  )
  fireEvent.click(screen.getByRole('button', { name: 'Set usual time' }))
  const input = screen.getByLabelText('Usual minutes for Hummus')
  const save = screen.getByRole('button', { name: 'Save' })
  for (const bad of ['0', '241', '999']) {
    fireEvent.change(input, { target: { value: bad } })
    expect(save).toBeDisabled()
    expect(screen.getByText('Enter whole minutes from 1 to 240.')).toBeVisible()
  }
  fireEvent.change(input, { target: { value: '240' } })
  expect(save).toBeEnabled()
  expect(screen.queryByText('Enter whole minutes from 1 to 240.')).toBeNull()
})

test('the saved confirmation clears itself; a failure stays', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    api.setDefaultPrepTime
      .mockResolvedValueOnce({ menu_item_id: 'hummus', minutes: 6 })
      .mockRejectedValueOnce(new Error('offline'))
    render(
      <KitchenStartTime
        line={line({ start_time_estimated: true })}
        checkedAt={checkedAt}
        canSetDefault
      />,
    )
    for (const _ of [1, 2]) {
      fireEvent.click(screen.getByRole('button', { name: 'Set usual time' }))
      fireEvent.change(screen.getByLabelText('Usual minutes for Hummus'), {
        target: { value: '6' },
      })
      fireEvent.click(screen.getByRole('button', { name: 'Save' }))
      if (_ === 1) {
        expect(await screen.findByText('Usual time saved.')).toBeVisible()
        await act(async () => {
          await vi.advanceTimersByTimeAsync(SAVED_MESSAGE_MS)
        })
        expect(screen.queryByText('Usual time saved.')).toBeNull()
      }
    }
    expect(
      await screen.findByText('Could not save the usual time. Try again.'),
    ).toBeVisible()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(SAVED_MESSAGE_MS)
    })
    expect(
      screen.getByText('Could not save the usual time. Try again.'),
    ).toBeVisible()
  } finally {
    vi.useRealTimers()
  }
})

test('a second click while saving sends nothing and leaves one result', async () => {
  let finish: (value: unknown) => void = () => {}
  api.setDefaultPrepTime
    .mockImplementationOnce(() => new Promise((resolve) => (finish = resolve)))
    .mockRejectedValue(new Error('offline'))
  render(
    <KitchenStartTime
      line={line({ start_time_estimated: true })}
      checkedAt={checkedAt}
      canSetDefault
    />,
  )
  fireEvent.click(screen.getByRole('button', { name: 'Set usual time' }))
  fireEvent.change(screen.getByLabelText('Usual minutes for Hummus'), {
    target: { value: '6' },
  })
  const save = screen.getByRole('button', { name: 'Save' })
  fireEvent.click(save)
  fireEvent.click(save)
  fireEvent.submit(save.closest('form')!)
  expect(save).toBeDisabled()
  await act(async () => {
    finish({ menu_item_id: 'hummus', minutes: 6 })
  })
  expect(await screen.findByText('Usual time saved.')).toBeVisible()
  expect(screen.queryByText(/Could not save/)).toBeNull()
  expect(api.setDefaultPrepTime).toHaveBeenCalledExactlyOnceWith('hummus', 6)
})
