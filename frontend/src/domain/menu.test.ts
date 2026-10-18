import { describe, expect, it } from 'vitest'
import { sampleMenu } from '../data/sampleMenu'
import {
  addItem,
  changeQuantity,
  MAX_QUANTITY,
  money,
  subtotalCents,
} from './menu'
import type { CartLine } from './menu'
describe('sample order calculations', () => {
  it('keeps decimal totals exact using integer cents', () => {
    const lines = [
      { item: { ...sampleMenu[0], priceCents: 10 }, quantity: 3 },
      { item: { ...sampleMenu[1], priceCents: 20 }, quantity: 1 },
    ]
    expect(subtotalCents(lines)).toBe(50)
    expect(money(subtotalCents(lines))).toBe('$0.50')
  })
  it('refuses unavailable items and caps repeated additions', () => {
    expect(addItem([], { ...sampleMenu[0], available: false })).toEqual([])
    let lines: CartLine[] = []
    for (let i = 0; i < 30; i++) lines = addItem(lines, sampleMenu[0])
    expect(lines[0].quantity).toBe(MAX_QUANTITY)
    expect(changeQuantity(lines, sampleMenu[0].id, 1)[0].quantity).toBe(
      MAX_QUANTITY,
    )
  })
})
