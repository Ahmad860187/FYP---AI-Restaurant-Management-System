import { describe, expect, it } from 'vitest'
import {
  addItem,
  cents,
  changeQuantity,
  MAX_QUANTITY,
  money,
  orderBody,
  subtotalCents,
} from './menu'
import type { CartLine, MenuItem } from './menu'

const hummus: MenuItem = {
  id: '2f12f8e7-2abf-5d2e-94e3-0acc4706e513',
  name: 'Hummus & warm pita',
  description: 'Demo dish',
  category: 'Mezze',
  price: { amount: '6.50', currency: 'USD' },
  allergens: ['Sesame'],
  available: true,
  accent: 'sand',
}

describe('API-backed order calculations', () => {
  it('keeps decimal totals exact with integer cents', () => {
    const lines: CartLine[] = [
      {
        item: { ...hummus, price: { amount: '0.10', currency: 'USD' } },
        quantity: 3,
      },
      {
        item: { ...hummus, price: { amount: '0.20', currency: 'USD' } },
        quantity: 1,
      },
    ]
    expect(subtotalCents(lines)).toBe(50n)
    expect(money({ amount: '0.50', currency: 'USD' })).toBe('USD 0.50')
    expect(() => cents('0.001')).toThrow('invalid money')
  })

  it('refuses unavailable items and caps repeated additions at the API limit', () => {
    expect(addItem([], { ...hummus, available: false })).toEqual([])
    let lines: CartLine[] = []
    for (let i = 0; i < 110; i++) lines = addItem(lines, hummus)
    expect(lines[0].quantity).toBe(MAX_QUANTITY)
    expect(changeQuantity(lines, hummus.id, 1)[0].quantity).toBe(MAX_QUANTITY)
    expect(
      changeQuantity([{ item: hummus, quantity: 1 }], hummus.id, -1),
    ).toEqual([])
  })

  it('builds dine-in and takeaway API requests without a synthetic table for takeaway', () => {
    const lines = [{ item: hummus, quantity: 2 }]
    expect(orderBody(lines, 'Dine in', ' T12 ', ' No onions ')).toEqual({
      channel: 'dine_in',
      table_label: 'T12',
      lines: [{ menu_item_id: hummus.id, quantity: 2, notes: 'No onions' }],
    })
    expect(orderBody(lines, 'Takeaway', 'T12', '')).toEqual({
      channel: 'takeaway',
      lines: [{ menu_item_id: hummus.id, quantity: 2 }],
    })
  })
})
