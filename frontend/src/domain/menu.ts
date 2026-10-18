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
export interface CartLine {
  item: MenuItem
  quantity: number
}
export const MAX_QUANTITY = 99
export const MAX_ORDER_LINES = 50

export function menuItems(menu: ApiMenu): MenuItem[] {
  const categoryNames = new Map(menu.categories.map((c) => [c.id, c.name]))
  return menu.items.map((item) => ({
    id: item.id,
    name: item.name,
    description: item.description || '',
    category: categoryNames.get(item.category_id) || 'Other',
    price: item.price,
    allergens: item.allergens,
    available: item.available,
    art: menuArt[item.name]?.art,
    accent: menuArt[item.name]?.accent || 'sage',
  }))
}

export function addItem(lines: CartLine[], item: MenuItem): CartLine[] {
  if (!item.available) return lines
  if (!lines.some((line) => line.item.id === item.id)) {
    return lines.length < MAX_ORDER_LINES
      ? [...lines, { item, quantity: 1 }]
      : lines
  }
  return lines.map((line) =>
    line.item.id === item.id
      ? { ...line, quantity: Math.min(MAX_QUANTITY, line.quantity + 1) }
      : line,
  )
}
export function changeQuantity(
  lines: CartLine[],
  id: string,
  delta: number,
): CartLine[] {
  return lines
    .map((line) =>
      line.item.id === id
        ? { ...line, quantity: Math.min(MAX_QUANTITY, line.quantity + delta) }
        : line,
    )
    .filter((line) => line.quantity > 0)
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
  note: string,
): OrderBody {
  const shared = {
    lines: lines.map(({ item, quantity }) => ({
      menu_item_id: item.id,
      quantity,
      ...(note.trim() ? { notes: note.trim() } : {}),
    })),
  }
  return service === 'Dine in'
    ? { channel: 'dine_in', table_label: table.trim(), ...shared }
    : { channel: 'takeaway', ...shared }
}
