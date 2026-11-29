import { fireEvent, render, screen } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import i18n from '../i18n'
import { staffRequest } from '../api/staff'
import { PrepSuggestions } from './PrepSuggestions'

vi.mock('../api/staff', () => ({
  staffRequest: vi.fn(),
  tenantPath: '/restaurants/test',
}))

test('shows both costs, calculation basis and missing history without a quantity', async () => {
  await i18n.changeLanguage('en')
  const dates = ['2026-11-22', '2026-11-15', '2026-11-08']
  const noHistory = { dates: [], sold_out_dates: [], typical_quantity: null }
  const lunch = {
    dates,
    sold_out_dates: ['2026-11-01'],
    typical_quantity: 3,
    bookings_raised_quantity: true,
  }
  vi.mocked(staffRequest)
    .mockResolvedValueOnce({
      business_date: '2026-11-29',
      today: '2026-11-29',
      timezone: 'Asia/Beirut',
      currency: 'USD',
      sample_days: 4,
      minimum_sample_days: 3,
      rows: [
        {
          item_id: 'hummus',
          item: 'Hummus',
          morning: null,
          lunch: 9,
          evening: null,
          waste_per_extra_portion: '1.15',
          sales_per_missing_portion: '6.50',
          basis: {
            morning: noHistory,
            lunch,
            evening: noHistory,
          },
        },
      ],
    })
    .mockResolvedValueOnce({
      business_date: '2026-11-29',
      timezone: 'Asia/Beirut',
      item: 'Hummus',
      part: 'lunch',
      bookings: 3,
      quantity: 9,
      minimum_sample_days: 3,
      basis: lunch,
      record_count: 1,
      next_offset: null,
      stockouts: [],
      records: [
        {
          id: 'order-a',
          display_number: 51,
          business_date: dates[0],
          placed_at: '2026-11-22T11:00:00Z',
          channel: 'dine_in',
          dish_quantity: 4,
        },
      ],
    })
  render(<PrepSuggestions />)
  fireEvent.click(screen.getByText('Preparation quantities'))
  fireEvent.change(screen.getByLabelText('Business date'), {
    target: { value: '2026-11-29' },
  })
  for (const name of [/Morning/, /Lunch/, /Evening/]) {
    fireEvent.change(screen.getByLabelText(name), {
      target: { value: name.source === 'Lunch' ? '3' : '0' },
    })
  }
  fireEvent.click(screen.getByRole('button', { name: 'Suggest quantities' }))
  expect(
    await screen.findByText(/Ingredient cost per extra portion · 1.15 USD/),
  ).toBeVisible()
  expect(
    screen.getByText(/Potential sale per missing portion · 6.50 USD/),
  ).toBeVisible()
  expect(
    screen.getAllByText('0 comparable days recorded, 3 required.'),
  ).toHaveLength(2)
  fireEvent.click(screen.getByText('View basis'))
  expect(screen.getByText('Typical quantity 3')).toBeVisible()
  expect(screen.getByText('Bookings raised the suggestion.')).toBeVisible()
  expect(screen.getByText('Excluded sold-out dates Nov 1, 2026')).toBeVisible()
  HTMLDialogElement.prototype.showModal ??= function () {
    this.open = true
  }
  HTMLDialogElement.prototype.close ??= function () {
    this.open = false
  }
  fireEvent.click(screen.getByRole('button', { name: 'View evidence' }))
  expect(await screen.findByText('Order #51')).toBeVisible()
  expect(screen.getByText(/4 portions of this dish/)).toBeVisible()
  expect(staffRequest).toHaveBeenNthCalledWith(
    2,
    '/restaurants/test/insights/prep-suggestions/evidence?business_date=2026-11-29&item_id=hummus&part=lunch&bookings=3&as_of=2026-11-29&offset=0&limit=50',
    'GET',
    undefined,
    expect.any(AbortSignal),
  )
})
