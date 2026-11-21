import { describe, expect, it } from 'vitest'
import {
  addItem,
  allergenLabel,
  commitAllergyDrafts,
  fitAllergyDraft,
  hasAllergyDrafts,
  hasStuckAllergyDrafts,
  setAllergyDraft,
  shownAllergies,
  canAdd,
  cents,
  changeQuantity,
  formatList,
  MAX_ALLERGEN_REQUIREMENTS,
  MAX_NOTES_LENGTH,
  MAX_ORDER_LINES,
  MAX_QUANTITY,
  menuAllergens,
  money,
  orderBody,
  quantityOf,
  removeLine,
  setLineNotes,
  subtotalCents,
  toggleAllergenRequirement,
  toggleModifier,
  chosenModifierNames,
  MAX_LINE_MODIFIERS,
} from './menu'
import type { CartLine, MenuItem } from './menu'

// Intl adds invisible spaces and a right-to-left mark; named here so expectations stay readable.
const NBSP = String.fromCharCode(0xa0)
const NNBSP = String.fromCharCode(0x202f)
const RLM = String.fromCharCode(0x200f)

const hummus: MenuItem = {
  id: '2f12f8e7-2abf-5d2e-94e3-0acc4706e513',
  name: 'Hummus & warm pita',
  originalName: 'Hummus & warm pita',
  description: 'Demo dish',
  categoryId: 'mezze',
  category: 'Mezze',
  price: { amount: '6.50', currency: 'USD' },
  allergens: ['Sesame'],
  modifiers: [],
  available: true,
  accent: 'sand',
}
const line = (item: MenuItem, quantity: number, notes = ''): CartLine => ({
  key: item.id + ':' + notes,
  item,
  quantity,
  notes,
  allergenRequirements: [],
  allergyDraft: '',
  modifierIds: [],
})

describe('modifiers chosen on a line (US-010a AC2)', () => {
  const modifiers = Array.from({ length: MAX_LINE_MODIFIERS + 1 }, (_, n) => ({
    id: 'modifier-' + n,
    name: 'Change ' + n,
  }))
  const dish = { ...hummus, modifiers }

  it('toggles only modifiers set up for the dish, in the order chosen, up to ten', () => {
    let lines = addItem([], dish)
    const key = lines[0].key
    lines = toggleModifier(lines, key, 'modifier-2')
    lines = toggleModifier(lines, key, 'modifier-0')
    lines = toggleModifier(lines, key, 'not-this-dish')
    expect(lines[0].modifierIds).toEqual(['modifier-2', 'modifier-0'])
    expect(chosenModifierNames(lines[0])).toEqual(['Change 2', 'Change 0'])
    lines = toggleModifier(lines, key, 'modifier-2')
    expect(lines[0].modifierIds).toEqual(['modifier-0'])
    // modifier-0 comes off, then 1-10 fill the line to the limit.
    for (const { id } of modifiers) lines = toggleModifier(lines, key, id)
    expect(lines[0].modifierIds).toHaveLength(MAX_LINE_MODIFIERS)
    lines = toggleModifier(lines, key, 'modifier-0')
    expect(lines[0].modifierIds).not.toContain('modifier-0')
  })

  it('sends modifier ids only when chosen and keeps a changed dish on its own line', () => {
    let lines = addItem([], dish)
    lines = toggleModifier(lines, lines[0].key, 'modifier-1')
    lines = addItem(lines, dish)
    expect(lines).toHaveLength(2)
    expect(orderBody(lines, 'Takeaway', '').lines).toEqual([
      { menu_item_id: dish.id, quantity: 1, modifier_ids: ['modifier-1'] },
      { menu_item_id: dish.id, quantity: 1 },
    ])
  })
})

describe('API-backed order calculations', () => {
  it('keeps decimal totals exact with integer cents', () => {
    const lines: CartLine[] = [
      line({ ...hummus, price: { amount: '0.10', currency: 'USD' } }, 3),
      line({ ...hummus, price: { amount: '0.20', currency: 'USD' } }, 1),
    ]
    expect(subtotalCents(lines)).toBe(50n)
    expect(money({ amount: '0.50', currency: 'USD' })).toBe(`USD${NBSP}0.50`)
    expect(() => cents('0.001')).toThrow('invalid money')
  })

  it('formats exact amounts in English, Arabic and French', () => {
    const price = { amount: '90071992547409.93', currency: 'USD' } as const
    // Larger than a float can hold exactly: the cents must survive formatting.
    expect(money(price, 'en')).toBe(`USD${NBSP}90,071,992,547,409.93`)
    expect(money({ amount: '6.50', currency: 'USD' }, 'ar')).toBe(
      `${RLM}6.50${NBSP}USD`,
    )
    expect(money({ amount: '1234.50', currency: 'USD' }, 'fr')).toBe(
      `1${NNBSP}234,50${NBSP}USD`,
    )
    expect(formatList(['Sesame', 'Wheat'], 'en')).toBe('Sesame, Wheat')
  })

  it('keeps the two decimals of Lebanese pound amounts', () => {
    // Intl's default for LBP is whole pounds, which would show 1234.50 as 1,235.
    const price = { amount: '1234.50', currency: 'LBP' } as const
    expect(money(price, 'en')).toBe(`LBP${NBSP}1,234.50`)
    expect(money(price, 'ar')).toBe(`${RLM}1,234.50${NBSP}LBP`)
    expect(money(price, 'fr')).toBe(`1${NNBSP}234,50${NBSP}LBP`)
  })

  it('refuses unavailable items and caps repeated additions at the API limit', () => {
    expect(addItem([], { ...hummus, available: false })).toEqual([])
    let lines: CartLine[] = []
    for (let i = 0; i < 110; i++) lines = addItem(lines, hummus)
    expect(lines).toHaveLength(1)
    expect(lines[0].quantity).toBe(MAX_QUANTITY)
    expect(canAdd(lines, hummus)).toBe(false)
    expect(changeQuantity(lines, lines[0].key, 1)[0].quantity).toBe(
      MAX_QUANTITY,
    )
    expect(changeQuantity([line(hummus, 1)], hummus.id + ':', -1)).toEqual([])
  })

  it('keeps a line with a kitchen note separate from a new plain line', () => {
    let lines = addItem([], hummus)
    lines = setLineNotes(lines, lines[0].key, 'no garlic')
    lines = addItem(lines, hummus)

    expect(lines.map((l) => [l.item.id, l.quantity, l.notes])).toEqual([
      [hummus.id, 1, 'no garlic'],
      [hummus.id, 1, ''],
    ])
    expect(quantityOf(lines, hummus.id)).toBe(2)
    expect(removeLine(lines, lines[0].key)).toEqual([lines[1]])
  })

  it('limits notes to 140 characters and orders to 50 lines', () => {
    let lines: CartLine[] = []
    for (let i = 0; i < MAX_ORDER_LINES; i++) {
      lines = addItem(lines, hummus)
      lines = setLineNotes(lines, lines[lines.length - 1].key, 'x'.repeat(200))
    }
    expect(lines).toHaveLength(MAX_ORDER_LINES)
    expect(lines[0].notes).toHaveLength(MAX_NOTES_LENGTH)
    expect(canAdd(lines, hummus)).toBe(false)
    expect(addItem(lines, hummus)).toBe(lines)
  })

  it('builds dine-in and takeaway API requests with per-line notes', () => {
    const lines = [line(hummus, 2, ' No onions '), line(hummus, 1)]
    expect(orderBody(lines, 'Dine in', ' T12 ')).toEqual({
      channel: 'dine_in',
      table_label: 'T12',
      lines: [
        { menu_item_id: hummus.id, quantity: 2, notes: 'No onions' },
        { menu_item_id: hummus.id, quantity: 1 },
      ],
    })
    expect(orderBody([line(hummus, 2)], 'Takeaway', 'T12')).toEqual({
      channel: 'takeaway',
      lines: [{ menu_item_id: hummus.id, quantity: 2 }],
    })
  })

  it('keeps a line with a guest allergy separate and sends it to the kitchen', () => {
    let lines = addItem([], hummus)
    lines = toggleAllergenRequirement(lines, lines[0].key, ' Sesame ')
    lines = addItem(lines, hummus)
    expect(lines.map((l) => [l.quantity, l.allergenRequirements])).toEqual([
      [1, ['Sesame']],
      [1, []],
    ])
    // Another tap of the same allergen, in any case, removes it again.
    lines = toggleAllergenRequirement(lines, lines[0].key, 'Peanuts')
    lines = toggleAllergenRequirement(lines, lines[0].key, 'sesame')
    expect(lines[0].allergenRequirements).toEqual(['Peanuts'])
    expect(toggleAllergenRequirement(lines, lines[0].key, '  ')).toBe(lines)
    expect(
      toggleAllergenRequirement(lines, lines[0].key, 'x'.repeat(51)),
    ).toEqual(lines)
    expect(orderBody(lines, 'Takeaway', '').lines).toEqual([
      {
        menu_item_id: hummus.id,
        quantity: 1,
        allergen_requirements: ['Peanuts'],
      },
      { menu_item_id: hummus.id, quantity: 1 },
    ])
  })

  it('caps a line at the API limit of stated allergies', () => {
    let lines = addItem([], hummus)
    for (let i = 0; i < MAX_ALLERGEN_REQUIREMENTS + 3; i++) {
      lines = toggleAllergenRequirement(lines, lines[0].key, 'Allergen ' + i)
    }
    expect(lines[0].allergenRequirements).toHaveLength(
      MAX_ALLERGEN_REQUIREMENTS,
    )
    // Removing still works at the limit.
    lines = toggleAllergenRequirement(lines, lines[0].key, 'Allergen 0')
    expect(lines[0].allergenRequirements).toHaveLength(
      MAX_ALLERGEN_REQUIREMENTS - 1,
    )
  })

  it('offers every allergen label on the menu once, sorted', () => {
    expect(
      menuAllergens([
        { ...hummus, allergens: ['Wheat', 'Sesame'] },
        { ...hummus, allergens: ['sesame ', 'Milk', ''] },
      ]),
    ).toEqual(['Milk', 'Sesame', 'Wheat'])
  })

  it('adds a typed allergy before review instead of dropping it', () => {
    let lines = addItem([], hummus)
    lines = setAllergyDraft(lines, lines[0].key, '  Peanuts ')
    // A line with a typed allergy is not a plain portion either.
    lines = addItem(lines, hummus)
    expect(lines).toHaveLength(2)
    expect(hasAllergyDrafts(lines)).toBe(true)
    lines = commitAllergyDrafts(lines)
    expect(lines[0].allergenRequirements).toEqual(['Peanuts'])
    expect(lines[0].allergyDraft).toBe('')
    expect(hasAllergyDrafts(lines)).toBe(false)
    // A repeat in another case is just cleared; blank text is cleared too.
    lines = setAllergyDraft(lines, lines[0].key, 'PEANUTS')
    lines = setAllergyDraft(lines, lines[1].key, '   ')
    lines = commitAllergyDrafts(lines)
    expect(lines.map((l) => [l.allergenRequirements, l.allergyDraft])).toEqual([
      [['Peanuts'], ''],
      [[], ''],
    ])
    expect(
      setAllergyDraft(lines, lines[0].key, 'x'.repeat(80))[0].allergyDraft,
    ).toHaveLength(50)
    // A full draft refuses another character instead of cutting its end.
    const full = setAllergyDraft(lines, lines[0].key, 'a'.repeat(50))
    expect(
      setAllergyDraft(full, full[0].key, 'aaaaQ' + 'a'.repeat(46))[0]
        .allergyDraft,
    ).toBe('a'.repeat(50))
    // Cut on whole characters: 50 emoji stay 50 whole emoji, never half of one.
    const emoji = setAllergyDraft(lines, lines[0].key, '🥜'.repeat(60))[0]
      .allergyDraft
    expect(Array.from(emoji)).toHaveLength(50)
    expect(allergenLabel('a\uD83E')).toBe('a')
  })

  it('keeps a typed allergy that cannot fit, so the review can be stopped', () => {
    let lines = addItem([], hummus)
    for (let i = 0; i < MAX_ALLERGEN_REQUIREMENTS; i++) {
      lines = toggleAllergenRequirement(lines, lines[0].key, 'Allergen ' + i)
    }
    lines = setAllergyDraft(lines, lines[0].key, 'Mustard')
    lines = commitAllergyDrafts(lines)
    expect(lines[0].allergenRequirements).toHaveLength(
      MAX_ALLERGEN_REQUIREMENTS,
    )
    expect(lines[0].allergyDraft).toBe('Mustard')
    expect(hasAllergyDrafts(lines)).toBe(true)
    // Only the named line is committed when a key is given.
    const other = addItem(lines, { ...hummus, id: 'other' })
    const typed = setAllergyDraft(other, other[1].key, 'Milk')
    expect(
      commitAllergyDrafts(typed, other[1].key).map((l) => l.allergyDraft),
    ).toEqual(['Mustard', ''])
  })

  it('cleans and compares labels exactly as the server does', () => {
    expect(allergenLabel(' Pea\u0000nuts\u0085 ')).toBe('Peanuts')
    expect(allergenLabel('\u0085\t')).toBe('')
    // Invisible formatting characters never reach a ticket.
    expect(allergenLabel('\u200b')).toBe('')
    expect(allergenLabel('\u202epeanut')).toBe('peanut')
    expect(allergenLabel(' Pea\u200bnuts\ufeff ')).toBe('Peanuts')
    expect(allergenLabel('\u2066Sesame\u2069')).toBe('Sesame')
    // Every format character and the blank fillers, as on the server.
    for (const blank of [
      '\u00ad',
      '\u034f',
      '\u180e',
      '\u2061\u2062\u2063\u2064',
      '\u2800',
      '\u3164',
      '\u115f\u1160\uffa0',
    ]) {
      expect(allergenLabel(blank)).toBe('')
    }
    expect(allergenLabel('Pea\u00adnuts\u2800')).toBe('Peanuts')
    // Nothing visible left: blank, as the server refuses it.
    for (const marks of [
      '\ufe0f',
      '\u{e0100}',
      '\u180b\u180c\u180d\u180f',
      '\u17b4\u17b5',
      '\u{16fe4}',
      '\u{1d159}',
    ]) {
      expect(allergenLabel(marks)).toBe('')
    }
    expect(allergenLabel('Pea\ufe0fnuts')).toBe('Pea\ufe0fnuts')
    expect(allergenLabel('\u{1fae9}')).toBe('\u{1fae9}')
    let lines = addItem([], hummus)
    lines = toggleAllergenRequirement(lines, lines[0].key, 'Weiß')
    // Plain lower-casing ("weiß" vs "weiss") keeps both, like the server.
    lines = toggleAllergenRequirement(lines, lines[0].key, 'WEISS')
    expect(lines[0].allergenRequirements).toEqual(['Weiß', 'WEISS'])
    lines = toggleAllergenRequirement(lines, lines[0].key, 'weiß')
    expect(lines[0].allergenRequirements).toEqual(['WEISS'])
    expect(toggleAllergenRequirement(lines, lines[0].key, '\u0000\u0007')).toBe(
      lines,
    )
  })

  it('measures labels in characters and can always remove one', () => {
    let lines = addItem([], hummus)
    // 30 emoji are 30 characters for the server but 60 UTF-16 units.
    const emoji = '🥜'.repeat(30)
    lines = toggleAllergenRequirement(lines, lines[0].key, emoji)
    expect(lines[0].allergenRequirements).toEqual([emoji])
    lines = toggleAllergenRequirement(lines, lines[0].key, emoji)
    expect(lines[0].allergenRequirements).toEqual([])
    // A typed label over the limit that reached the line is still removable.
    const long = { ...lines[0], allergenRequirements: ['y'.repeat(60)] }
    expect(
      toggleAllergenRequirement([long], long.key, 'y'.repeat(60))[0]
        .allergenRequirements,
    ).toEqual([])
  })

  it('clears typed text for the allergy a chip just added or removed', () => {
    let lines = addItem([], hummus)
    lines = setAllergyDraft(lines, lines[0].key, 'sesame')
    lines = toggleAllergenRequirement(lines, lines[0].key, 'Sesame')
    expect([lines[0].allergenRequirements, lines[0].allergyDraft]).toEqual([
      ['Sesame'],
      '',
    ])
    lines = setAllergyDraft(lines, lines[0].key, 'SESAME')
    lines = toggleAllergenRequirement(lines, lines[0].key, 'Sesame')
    expect(commitAllergyDrafts(lines)[0].allergenRequirements).toEqual([])
    // Text for a different allergy stays.
    lines = setAllergyDraft(lines, lines[0].key, 'Kiwi')
    lines = toggleAllergenRequirement(lines, lines[0].key, 'Milk')
    expect(lines[0].allergyDraft).toBe('Kiwi')
  })

  it('knows which typed allergies are stuck and names lines with them', () => {
    let lines = addItem([], hummus)
    lines = setAllergyDraft(lines, lines[0].key, 'Kiwi')
    expect(hasStuckAllergyDrafts(lines)).toBe(false)
    expect(shownAllergies(lines[0])).toEqual(['Kiwi'])
    for (let i = 0; i < MAX_ALLERGEN_REQUIREMENTS; i++) {
      lines = toggleAllergenRequirement(lines, lines[0].key, 'Allergen ' + i)
    }
    expect(hasStuckAllergyDrafts(lines)).toBe(true)
    lines = toggleAllergenRequirement(lines, lines[0].key, 'Allergen 0')
    expect(hasStuckAllergyDrafts(lines)).toBe(false)
  })

  it('fits an edit into 50 characters like maxlength, never cutting typed text', () => {
    const typed = 'Peanuts - severe, carries EpiPen; also no sesame' // 48
    // A paste at the start keeps everything already typed; only the paste is cut.
    expect(fitAllergyDraft(typed, 'Shellfish, ' + typed)).toEqual({
      value: 'Sh' + typed,
      caret: 2,
    })
    // In the middle too, and the cursor stays right after what was inserted.
    const middle = typed.slice(0, 7) + ' ABC' + typed.slice(7)
    expect(fitAllergyDraft(typed, middle, 11)).toEqual({
      value: typed.slice(0, 7) + ' A' + typed.slice(7),
      caret: 9,
    })
    // The cursor settles inserts whose text repeats around them.
    expect(fitAllergyDraft(typed, 'Peanuts nuts' + typed.slice(7), 12)).toEqual(
      {
        value: 'Peanuts n' + typed.slice(7),
        caret: 9,
      },
    )
    // Without the cursor, a shared space is still never taken from typed text.
    expect(Array.from(fitAllergyDraft(typed, middle).value)).toHaveLength(50)
    expect(fitAllergyDraft(typed, middle).value).toContain('- severe')
    // A full field refuses another character wherever it is typed.
    const full = 'a'.repeat(50)
    expect(fitAllergyDraft(full, 'aaaaQ' + 'a'.repeat(46)).value).toBe(full)
    // Select-all and paste replaces the text, cut to 50 like maxlength.
    const pasted =
      'Shellfish and crustaceans, anaphylaxis, EpiPen in bag at bar'
    expect(fitAllergyDraft(full, pasted).value).toBe(pasted.slice(0, 50))
    expect(fitAllergyDraft('', pasted).value).toBe(pasted.slice(0, 50))
    expect(fitAllergyDraft('Peanut', 'Peanut' + pasted).value).toBe(
      'Peanut' + pasted.slice(0, 44),
    )
    // Edits that fit are left alone.
    expect(fitAllergyDraft('Pea', 'Peanut')).toEqual({
      value: 'Peanut',
      caret: -1,
    })
    // Emoji count as one character and are never cut in half; the cursor is in
    // UTF-16 units for setSelectionRange.
    const nuts = '🥜'.repeat(30)
    const fitted = fitAllergyDraft(nuts, nuts + '🥚'.repeat(30))
    expect(Array.from(fitted.value)).toHaveLength(50)
    expect(fitted.value).toBe(nuts + '🥚'.repeat(20))
    expect(fitted.caret).toBe(fitted.value.length)
  })
})
