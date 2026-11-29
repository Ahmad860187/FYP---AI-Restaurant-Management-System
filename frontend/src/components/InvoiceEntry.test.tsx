import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import i18n from '../i18n'
import { InvoiceEntry } from './InvoiceEntry'

const staffRequest = vi.hoisted(() => vi.fn())
vi.mock('../api/staff', () => ({
  staffRequest,
  tenantPath: '/restaurants/synthetic',
}))

beforeEach(async () => {
  await i18n.changeLanguage('en')
  staffRequest.mockReset()
})

afterEach(cleanup)

test('preserves the entered invoice and retries the same confirmation after a lost response', async () => {
  staffRequest
    .mockResolvedValueOnce({
      currency: 'USD',
      ingredients: [
        { id: 'flour-id', name: 'Synthetic flour', base_unit: 'g' },
      ],
    })
    .mockRejectedValueOnce(new Error('Connection dropped.'))
    .mockResolvedValueOnce({ id: 'saved-invoice' })
  render(<InvoiceEntry />)
  fireEvent.click(screen.getByText('Confirm supplier invoice'))
  fireEvent.change(await screen.findByLabelText('Supplier'), {
    target: { value: 'Synthetic supplier' },
  })
  fireEvent.change(screen.getByLabelText('Invoice date'), {
    target: { value: '2026-11-24' },
  })
  fireEvent.change(screen.getByLabelText('Ingredient'), {
    target: { value: 'flour-id' },
  })
  fireEvent.change(screen.getByLabelText('Invoice unit'), {
    target: { value: 'kg' },
  })
  fireEvent.change(screen.getByLabelText('Quantity'), {
    target: { value: '2.500' },
  })
  fireEvent.change(screen.getByLabelText('Unit price (USD)'), {
    target: { value: '4.75' },
  })

  fireEvent.click(screen.getByRole('button', { name: 'Review invoice' }))
  expect(screen.getByText(/2.500 kg · 4.75 USD per kg/)).toBeVisible()
  expect(staffRequest).toHaveBeenCalledTimes(1)
  const confirm = screen.getByRole('button', { name: 'Confirm invoice' })
  fireEvent.click(confirm)
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Connection dropped.',
  )
  expect(screen.getByLabelText('Supplier')).toHaveValue('Synthetic supplier')
  fireEvent.click(confirm)
  expect(
    await screen.findByText(/Invoice confirmed.*saved-invoice/),
  ).toBeVisible()
  const [, first, second] = staffRequest.mock.calls
  expect(first).toEqual([
    '/restaurants/synthetic/supplier-invoices',
    'POST',
    {
      supplier: 'Synthetic supplier',
      supplier_reference: null,
      invoice_date: '2026-11-24',
      currency: 'USD',
      lines: [
        {
          ingredient_id: 'flour-id',
          unit: 'kg',
          quantity: '2.500',
          unit_cost: '4.75',
        },
      ],
    },
    undefined,
    { 'Idempotency-Key': expect.any(String) },
  ])
  expect(second).toEqual(first)
})
