export type Category = 'Mezze' | 'Mains' | 'Sides' | 'Drinks' | 'Dessert'
export interface MenuItem {
  id: string
  name: string
  description: string
  category: Category
  priceCents: number
  allergens: string[]
  available: boolean
  art:
    | 'hummus'
    | 'salad'
    | 'halloumi'
    | 'chicken'
    | 'fries'
    | 'lemonade'
    | 'coffee'
    | 'cake'
  accent: string
  badge?: string
}
export interface CartLine {
  item: MenuItem
  quantity: number
}
export const MAX_QUANTITY = 20
export function addItem(lines: CartLine[], item: MenuItem): CartLine[] {
  if (!item.available) return lines
  if (!lines.some((line) => line.item.id === item.id))
    return [...lines, { item, quantity: 1 }]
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
export function subtotalCents(lines: CartLine[]): number {
  return lines.reduce(
    (total, line) => total + line.item.priceCents * line.quantity,
    0,
  )
}
// Display only. Fixtures use integer USD cents; the API will own final prices/totals.
export function money(cents: number): string {
  return '$' + (cents / 100).toFixed(2)
}
