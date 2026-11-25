import type { TFunction } from 'i18next'

const messages: Record<string, string> = {
  'Net sales are order lines minus discounts; tips are not sales. Orders count whether or not the bill is paid. Average order value is net sales per order, rounded half up.':
    'n0',
  'Hours are when each order was placed, in restaurant time.': 'n1',
  'Hours without orders are not listed.': 'n2',
  'Weekdays are business days: an order at 01:00 on Saturday counts for Friday.':
    'n3',
  'Weekdays without orders are not listed.': 'n4',
  'Ranked by quantity sold; ties are ordered by name.': 'n5',
  'Dish sales are line prices before order discounts.': 'n6',
  'Only time inside the period is counted; periods still open count up to now.':
    'n7',
  'On-demand brief; no shift schedule or automatic delivery is configured.':
    'n8',
  'Only recorded events are summarized. An empty section is omitted, not a forecast of no problems.':
    'n9',
  'Ingredient costs are per base unit, not dish selling prices. Latest three rises shown; costs retain their recorded precision.':
    'n10',
  'No orders were placed in this period.': 'n11',
  'No dishes were sold in this period.': 'n12',
  'No dish was marked sold out in this period.': 'n13',
}

/** Translate server-authored catalog notes; preserve unknown source/user text. */
export function metricText(text: string, t: TFunction): string {
  const key = messages[text]
  if (key) return t(`metricNotes.${key}` as 'metricNotes.n0')
  const still = /^Still marked sold out now: (.*)\.$/.exec(text)
  return still ? t('metricNotes.still', { names: still[1] }) : text
}
