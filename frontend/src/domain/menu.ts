import type { ApiMenu, ApiMoney, OrderBody } from '../api/restaurant'
import { menuArt } from '../data/menuArt'
import type { ArtKind } from '../data/menuArt'

export interface MenuItem {
  id: string
  name: string
  description: string
  category: string
  price: ApiMoney
  allergens: string[]
  available: boolean
  art?: ArtKind
  accent: string
}
/**
 * One order line. Lines stay separate as sent (SCRUM-129 contract): the same dish
 * can appear twice, e.g. once plain and once with its own kitchen note.
 */
export interface CartLine {
  key: string
  item: MenuItem
  quantity: number
  notes: string
}
export const MAX_QUANTITY = 99
export const MAX_ORDER_LINES = 50
export const MAX_NOTES_LENGTH = 140

let lineCounter = 0
const newLineKey = () => 'line-' + ++lineCounter
const plainLine = (lines: CartLine[], itemId: string) =>
  lines.find((line) => line.item.id === itemId && !line.notes.trim())

export function menuItems(menu: ApiMenu): MenuItem[] {
  const categoryNames = new Map(menu.categories.map((c) => [c.id, c.name]))
  return menu.items.map((item) => ({
    id: item.id,
    name: item.name,
    description: item.description || '',
    category: categoryNames.get(item.category_id) || 'Other',
    price: item.price,
    allergens: item.allergens ?? [],
    available: item.available,
    art: menuArt[item.name]?.art,
    accent: menuArt[item.name]?.accent || 'sage',
  }))
}

/** Whether `addItem` would change the order (available and under the limits). */
export function canAdd(lines: CartLine[], item: MenuItem): boolean {
  if (!item.available) return false
  const plain = plainLine(lines, item.id)
  return plain ? plain.quantity < MAX_QUANTITY : lines.length < MAX_ORDER_LINES
}

/** Adds one to the dish's line without a note, or starts a new line. */
export function addItem(lines: CartLine[], item: MenuItem): CartLine[] {
  if (!canAdd(lines, item)) return lines
  const plain = plainLine(lines, item.id)
  if (!plain) {
    return [...lines, { key: newLineKey(), item, quantity: 1, notes: '' }]
  }
  return lines.map((line) =>
    line === plain ? { ...line, quantity: line.quantity + 1 } : line,
  )
}
export function changeQuantity(
  lines: CartLine[],
  key: string,
  delta: number,
): CartLine[] {
  return lines
    .map((line) =>
      line.key === key
        ? { ...line, quantity: Math.min(MAX_QUANTITY, line.quantity + delta) }
        : line,
    )
    .filter((line) => line.quantity > 0)
}
export function setLineNotes(
  lines: CartLine[],
  key: string,
  notes: string,
): CartLine[] {
  return lines.map((line) =>
    line.key === key
      ? { ...line, notes: notes.slice(0, MAX_NOTES_LENGTH) }
      : line,
  )
}
export function removeLine(lines: CartLine[], key: string): CartLine[] {
  return lines.filter((line) => line.key !== key)
}
export function quantityOf(lines: CartLine[], itemId: string): number {
  return lines
    .filter((line) => line.item.id === itemId)
    .reduce((total, line) => total + line.quantity, 0)
}
export function cents(amount: string): bigint {
  if (!/^(0|[1-9]\d*)\.\d{2}$/.test(amount)) {
    throw new Error('The API returned an invalid money amount.')
  }
  const [whole, fraction] = amount.split('.')
  return BigInt(whole) * 100n + BigInt(fraction)
}

export function subtotalCents(lines: CartLine[]): bigint {
  return lines.reduce(
    (total, line) =>
      total + cents(line.item.price.amount) * BigInt(line.quantity),
    0n,
  )
}

export function formatCents(value: bigint, currency: string): string {
  const whole = value / 100n
  const fraction = (value % 100n).toString().padStart(2, '0')
  return `${currency} ${whole}.${fraction}`
}

export function money(value: ApiMoney): string {
  return formatCents(cents(value.amount), value.currency)
}

export function orderBody(
  lines: CartLine[],
  service: 'Dine in' | 'Takeaway',
  table: string,
): OrderBody {
  const shared = {
    lines: lines.map(({ item, quantity, notes }) => ({
      menu_item_id: item.id,
      quantity,
      ...(notes.trim() ? { notes: notes.trim() } : {}),
    })),
  }
  return service === 'Dine in'
    ? { channel: 'dine_in', table_label: table.trim(), ...shared }
    : { channel: 'takeaway', ...shared }
}
