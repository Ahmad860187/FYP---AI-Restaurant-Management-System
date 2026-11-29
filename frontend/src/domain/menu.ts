import type { ApiMenu, ApiMoney, OrderBody } from '../api/restaurant'
import { menuArt } from '../data/menuArt'
import type { ArtKind } from '../data/menuArt'

/** A choice on one dish, such as "No tahini" (US-010a). It changes the recipe, not the price. */
export interface MenuModifier {
  id: string
  name: string
}

export interface MenuItem {
  id: string
  /** In the interface language when translated, else the original (US-049 AC2). */
  name: string
  /** The restaurant's own name; order lines and kitchen tickets use this one. */
  originalName: string
  description: string
  categoryId: string
  category: string
  price: ApiMoney
  allergens: string[]
  /** Modifiers staff can choose for this dish, in display order. */
  modifiers: MenuModifier[]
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
  /** Allergens the guest stated for this line (US-010a), shown to the kitchen. */
  allergenRequirements: string[]
  /**
   * An allergy typed but not yet added. It is never dropped: `commitAllergyDrafts`
   * adds it before the order is reviewed, so the kitchen always sees it.
   */
  allergyDraft: string
  /**
   * Modifiers chosen for this line, in the order chosen. The server recomputes the
   * line's allergens from the recipe with them applied (US-010a AC2).
   */
  modifierIds: string[]
}
export const MAX_QUANTITY = 99
export const MAX_ORDER_LINES = 50
export const MAX_NOTES_LENGTH = 140
export const MAX_ALLERGEN_LABEL_LENGTH = 50
export const MAX_ALLERGEN_REQUIREMENTS = 14
export const MAX_LINE_MODIFIERS = 10

let lineCounter = 0
const newLineKey = () => 'line-' + ++lineCounter
const plainLine = (lines: CartLine[], itemId: string) =>
  lines.find(
    (line) =>
      line.item.id === itemId &&
      !line.notes.trim() &&
      line.allergenRequirements.length === 0 &&
      line.modifierIds.length === 0 &&
      !allergenLabel(line.allergyDraft),
  )

// C0 controls, DEL and C1 controls: the server refuses them in allergen labels.
// eslint-disable-next-line no-control-regex
const CONTROL_CHARACTERS = /[\u0000-\u001f\u007f-\u009f]/g

// A label must keep a letter, number, punctuation mark or symbol. The server also
// accepts characters newer than its Unicode tables, so it never refuses one of these.
const VISIBLE = /[\p{L}\p{N}\p{P}\p{S}]/u

// Half of an emoji (a lone UTF-16 surrogate) is not valid text for the server.
const LONE_SURROGATES =
  /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/g

// Invisible characters, removed exactly as the server does, since they could leave
// an empty or reversed allergy on a ticket: every Unicode format character (Cf:
// zero-width, bidi controls, soft hyphen, invisible operators ...) and the blank
// fillers that are not Cf (combining grapheme joiner, Hangul fillers, braille blank,
// musical null notehead).
const INVISIBLE = /[\p{Cf}\u034f\u115f\u1160\u2800\u3164\uffa0\u{1d159}]/gu

/**
 * An allergen label as the server will store it: no control or invisible
 * characters, trimmed.
 */
export function allergenLabel(value: string): string {
  const label = value
    .replace(CONTROL_CHARACTERS, '')
    .replace(INVISIBLE, '')
    .replace(LONE_SURROGATES, '')
    .trim()
  // Nothing visible left (e.g. only variation selectors): treated as blank, as the
  // server refuses it.
  return VISIBLE.test(label) ? label : ''
}

/**
 * Repeats are compared by plain lower-casing, never the device's locale, as the
 * server does, so "Sesame" and "sesame" are one allergy on both screens.
 */
const sameAllergen = (a: string, b: string) =>
  a.toLowerCase() === b.toLowerCase()

/** Categories in menu order, named in `language` where a translation exists. */
export function menuCategories(
  menu: ApiMenu,
  language = 'en',
): { id: string; name: string }[] {
  return menu.categories.map((category) => ({
    id: category.id,
    name: category.translations?.[language]?.name ?? category.name,
  }))
}

/**
 * Dishes in `language`; any missing translation shows the original text.
 * `otherCategory` names dishes whose category is missing, in the same language.
 */
export function menuItems(
  menu: ApiMenu,
  language = 'en',
  otherCategory = 'Other',
): MenuItem[] {
  const categoryNames = new Map(
    menuCategories(menu, language).map((c) => [c.id, c.name]),
  )
  return menu.items.map((item) => {
    const translated = item.translations?.[language]
    return {
      id: item.id,
      name: translated?.name ?? item.name,
      originalName: item.name,
      description: translated?.description ?? item.description ?? '',
      categoryId: item.category_id,
      category: categoryNames.get(item.category_id) || otherCategory,
      price: item.price,
      allergens: item.allergens ?? [],
      modifiers: (item.modifiers ?? []).map(({ id, name }) => ({ id, name })),
      available: item.available,
      art: menuArt[item.name]?.art,
      accent: menuArt[item.name]?.accent || 'sage',
    }
  })
}

/**
 * Dishes in one category (`null` = all) whose name or description contains
 * `query`. The original name also matches, so a guest can search either language.
 */
export function filterItems(
  items: MenuItem[],
  categoryId: string | null,
  query: string,
): MenuItem[] {
  const needle = query.trim().toLowerCase()
  return items.filter(
    (item) =>
      (categoryId === null || item.categoryId === categoryId) &&
      (item.name + ' ' + item.originalName + ' ' + item.description)
        .toLowerCase()
        .includes(needle),
  )
}

/** Whether `addItem` would change the order (available and under the limits). */
export function canAdd(lines: CartLine[], item: MenuItem): boolean {
  if (!item.available) return false
  const plain = plainLine(lines, item.id)
  return plain ? plain.quantity < MAX_QUANTITY : lines.length < MAX_ORDER_LINES
}

/** Adds one to the dish's line without a note or allergy, or starts a new line. */
export function addItem(lines: CartLine[], item: MenuItem): CartLine[] {
  if (!canAdd(lines, item)) return lines
  const plain = plainLine(lines, item.id)
  if (!plain) {
    return [
      ...lines,
      {
        key: newLineKey(),
        item,
        quantity: 1,
        notes: '',
        allergenRequirements: [],
        allergyDraft: '',
        modifierIds: [],
      },
    ]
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
/** Length as the server counts it: characters (code points), not UTF-16 units. */
const characters = (value: string) => Array.from(value).length

/**
 * Chooses a modifier on a line, or takes it off when it is already chosen. Only the
 * dish's own modifiers are accepted, at most ten per line, as the server allows.
 */
export function toggleModifier(
  lines: CartLine[],
  key: string,
  modifierId: string,
): CartLine[] {
  return lines.map((line) => {
    if (line.key !== key) return line
    if (line.modifierIds.includes(modifierId)) {
      return {
        ...line,
        modifierIds: line.modifierIds.filter((id) => id !== modifierId),
      }
    }
    if (
      !line.item.modifiers.some(({ id }) => id === modifierId) ||
      line.modifierIds.length >= MAX_LINE_MODIFIERS
    ) {
      return line
    }
    return { ...line, modifierIds: [...line.modifierIds, modifierId] }
  })
}

/** The names of a line's chosen modifiers, in the order they were chosen. */
export function chosenModifierNames(line: CartLine): string[] {
  return line.modifierIds.flatMap(
    (id) =>
      line.item.modifiers.find((modifier) => modifier.id === id)?.name ?? [],
  )
}

/**
 * Adds a stated allergen to a line, or removes it when it is already there (ignoring
 * case, as the server does). Blank, over-long and over-the-limit additions are
 * ignored; a removal always works. Text typed for the same allergen is cleared, so
 * a later "Review order" never re-adds an allergy the waiter just took off.
 */
export function toggleAllergenRequirement(
  lines: CartLine[],
  key: string,
  allergen: string,
): CartLine[] {
  const label = allergenLabel(allergen)
  if (!label) return lines
  return lines.map((line) => {
    if (line.key !== key) return line
    const same = (other: string) => sameAllergen(other, label)
    const allergyDraft = same(allergenLabel(line.allergyDraft))
      ? ''
      : line.allergyDraft
    if (line.allergenRequirements.some(same)) {
      return {
        ...line,
        allergyDraft,
        allergenRequirements: line.allergenRequirements.filter(
          (other) => !same(other),
        ),
      }
    }
    if (
      characters(label) > MAX_ALLERGEN_LABEL_LENGTH ||
      line.allergenRequirements.length >= MAX_ALLERGEN_REQUIREMENTS
    ) {
      return line
    }
    return {
      ...line,
      allergyDraft,
      allergenRequirements: [...line.allergenRequirements, label],
    }
  })
}

/**
 * Fits an edit of the "Other allergy" text into 50 characters the way `maxlength`
 * does, but counting characters as the server does (code points, so an emoji is
 * one and is never cut in half): only the newly inserted text is shortened, so
 * what the waiter already typed is never silently cut. `caret` is where the
 * cursor belongs afterwards (in UTF-16 units, for `setSelectionRange`).
 */
export function fitAllergyDraft(
  previous: string,
  next: string,
  /** Cursor in `next` right after the edit (selectionStart), if known. */
  cursor?: number,
): { value: string; caret: number } {
  const after = Array.from(next)
  if (after.length <= MAX_ALLERGEN_LABEL_LENGTH) {
    return { value: next, caret: -1 }
  }
  const before = Array.from(previous)
  // The edit replaced before[start, endBefore) with after[start, endAfter).
  // The cursor marks where the insert ended, so a space or letter repeated on
  // either side of it is never mistaken for part of the insert.
  let endAfter = after.length
  let endBefore = before.length
  const atCursor =
    cursor === undefined ? -1 : Array.from(next.slice(0, cursor)).length
  const tail = after.length - atCursor
  if (
    atCursor >= 0 &&
    tail <= before.length &&
    after.slice(atCursor).join('') ===
      before.slice(before.length - tail).join('')
  ) {
    endAfter = atCursor
    endBefore = before.length - tail
  } else {
    while (
      endBefore > 0 &&
      endAfter > 0 &&
      before[endBefore - 1] === after[endAfter - 1]
    ) {
      endBefore--
      endAfter--
    }
  }
  let start = 0
  while (
    start < endBefore &&
    start < endAfter &&
    before[start] === after[start]
  ) {
    start++
  }
  const kept = before.length - (endBefore - start)
  const room = Math.max(0, MAX_ALLERGEN_LABEL_LENGTH - kept)
  const head = [
    ...after.slice(0, start),
    ...after.slice(start, endAfter).slice(0, room),
  ].join('')
  return { value: head + after.slice(endAfter).join(''), caret: head.length }
}

/** Keeps what is typed in "Other allergy" on the line until it is added. */
export function setAllergyDraft(
  lines: CartLine[],
  key: string,
  draft: string,
): CartLine[] {
  return lines.map((line) =>
    line.key === key
      ? {
          ...line,
          allergyDraft: fitAllergyDraft(line.allergyDraft, draft).value,
        }
      : line,
  )
}

/**
 * Adds every typed-but-not-added allergy to its line (`key` limits it to one line).
 * A draft already on the line is simply cleared. A draft that cannot be added
 * because the line is full stays, so `hasAllergyDrafts` can stop the review.
 */
export function commitAllergyDrafts(
  lines: CartLine[],
  key?: string,
): CartLine[] {
  return lines.map((line) => {
    if (key !== undefined && line.key !== key) return line
    const label = allergenLabel(line.allergyDraft)
    if (!label) {
      return line.allergyDraft ? { ...line, allergyDraft: '' } : line
    }
    if (line.allergenRequirements.some((other) => sameAllergen(other, label))) {
      return { ...line, allergyDraft: '' }
    }
    if (line.allergenRequirements.length >= MAX_ALLERGEN_REQUIREMENTS) {
      return line
    }
    return {
      ...line,
      allergenRequirements: [...line.allergenRequirements, label],
      allergyDraft: '',
    }
  })
}

/** Whether any line still holds a typed allergy that is not on the order. */
export function hasAllergyDrafts(lines: CartLine[]): boolean {
  return lines.some((line) => allergenLabel(line.allergyDraft) !== '')
}

/** Whether some typed allergy could not be added because its line is full. */
export function hasStuckAllergyDrafts(lines: CartLine[]): boolean {
  return hasAllergyDrafts(commitAllergyDrafts(lines))
}

/** The line's allergies including one still being typed, for naming the line. */
export function shownAllergies(line: CartLine): string[] {
  const draft = allergenLabel(line.allergyDraft)
  return draft &&
    !line.allergenRequirements.some((other) => sameAllergen(other, draft))
    ? [...line.allergenRequirements, draft]
    : line.allergenRequirements
}

/** Every allergen label on the menu, sorted, to offer as one-touch choices. */
export function menuAllergens(items: MenuItem[], language = 'en'): string[] {
  const labels = new Map<string, string>()
  for (const item of items) {
    for (const label of item.allergens) {
      const trimmed = allergenLabel(label)
      if (trimmed && !labels.has(trimmed.toLowerCase())) {
        labels.set(trimmed.toLowerCase(), trimmed)
      }
    }
  }
  return [...labels.values()].sort((a, b) => a.localeCompare(b, language))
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

export function decimalAmount(value: bigint): string {
  return `${value / 100n}.${(value % 100n).toString().padStart(2, '0')}`
}

/**
 * Formats exact cents in the interface language. Intl receives a decimal string, so
 * the amount is never rounded through a float. Plain "ar" keeps Western digits, as
 * prices are usually shown in Lebanon; "ar-LB" would switch to Arabic-Indic digits.
 * Two decimals are forced because the API sends two for every currency, while Intl
 * would round LBP to whole pounds.
 */
export function formatCents(
  value: bigint,
  currency: string,
  language = 'en',
): string {
  return new Intl.NumberFormat(language, {
    style: 'currency',
    currency,
    currencyDisplay: 'code',
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(decimalAmount(value) as `${number}`)
}

export function money(value: ApiMoney, language = 'en'): string {
  return formatCents(cents(value.amount), value.currency, language)
}

/** Joins allergen or dish names the way the language lists them ("A, B" / "A، B"). */
export function formatList(values: string[], language = 'en'): string {
  return new Intl.ListFormat(language, { type: 'unit', style: 'short' }).format(
    values,
  )
}

export function orderBody(
  lines: CartLine[],
  service: 'Dine in' | 'Takeaway',
  table: string,
  quote?: ApiMoney,
): OrderBody {
  const shared = {
    lines: lines.map(
      ({ item, quantity, notes, allergenRequirements, modifierIds }) => ({
        menu_item_id: item.id,
        quantity,
        ...(notes.trim() ? { notes: notes.trim() } : {}),
        ...(allergenRequirements.length
          ? { allergen_requirements: allergenRequirements }
          : {}),
        ...(modifierIds.length ? { modifier_ids: modifierIds } : {}),
      }),
    ),
  }
  return service === 'Dine in'
    ? {
        channel: 'dine_in',
        table_label: table.trim(),
        ...shared,
        ...(quote && { expected_total: quote }),
      }
    : { channel: 'takeaway', ...shared }
}

/** Refresh draft prices while keeping order choices intact. */
export function reconcileMenuDraft(
  lines: CartLine[],
  menu: ApiMenu,
  removeUnavailable: boolean,
): CartLine[] {
  const fresh = new Map(menuItems(menu).map((item) => [item.id, item]))
  return lines.flatMap((line) => {
    const item = fresh.get(line.item.id)
    if (removeUnavailable && !item?.available) return []
    return item ? [{ ...line, item }] : [line]
  })
}
