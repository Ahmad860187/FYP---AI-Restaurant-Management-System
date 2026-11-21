import type { Dispatch, SetStateAction } from 'react'
import { useTranslation } from 'react-i18next'
import {
  cents,
  changeQuantity,
  commitAllergyDrafts,
  formatCents,
  formatList,
  MAX_NOTES_LENGTH,
  MAX_QUANTITY,
  money,
  removeLine,
  setAllergyDraft,
  setLineNotes,
  shownAllergies,
  toggleAllergenRequirement,
  toggleModifier,
} from '../domain/menu'
import type { CartLine } from '../domain/menu'
import { AllergyPicker } from './AllergyPicker'
import { FoodArt } from './FoodArt'
import { Icon } from './Icon'

/**
 * How screen readers name a line. The stated allergies are part of it, so a plain
 * portion and an allergy portion of the same dish never sound alike.
 */
function lineLabel(
  line: CartLine,
  withAllergies: (label: string, allergens: string[]) => string,
): string {
  const notes = line.notes.trim()
  const label = line.item.name + (notes ? ' (' + notes + ')' : '')
  const allergens = shownAllergies(line)
  return allergens.length > 0 ? withAllergies(label, allergens) : label
}

/**
 * One editable order line: quantity, modifiers and stated allergies, plus a kitchen
 * note for staff. Waiters and guests at the table (SCRUM-55) edit lines with this same
 * component, so a typed allergy is never dropped on either side.
 */
export function CartLineItem({
  line,
  allergenChoices,
  currency,
  setLines,
  withNote = true,
}: {
  line: CartLine
  allergenChoices: string[]
  currency: string
  setLines: Dispatch<SetStateAction<CartLine[]>>
  /** Staff add free-text kitchen notes; guests choose modifiers instead. */
  withNote?: boolean
}) {
  const { t, i18n } = useTranslation()
  const language = i18n.resolvedLanguage ?? 'en'
  const { item, quantity: count } = line
  const withAllergies = (base: string, allergens: string[]) =>
    t('order.lineWithAllergy', {
      label: base,
      allergens: formatList(allergens, language),
    })
  const label = lineLabel(line, withAllergies)
  const noteName =
    shownAllergies(line).length > 0
      ? withAllergies(item.name, shownAllergies(line))
      : item.name
  return (
    <li>
      <div className={'cart-art ' + item.accent}>
        {item.art ? (
          <FoodArt kind={item.art} />
        ) : (
          <Icon name="menu" size={24} />
        )}
      </div>
      <div className="cart-item-details">
        <h3>{item.name}</h3>
        <span className="small muted">
          {t('order.each', { price: money(item.price, language) })}
        </span>
        <div className="quantity-control">
          <button
            aria-label={t('order.decrease', { label })}
            onClick={() =>
              setLines((previous) => changeQuantity(previous, line.key, -1))
            }
          >
            <Icon name="minus" size={14} />
          </button>
          <span aria-label={t('order.quantity', { label })}>{count}</span>
          <button
            aria-label={t('order.increase', { label })}
            disabled={count >= MAX_QUANTITY}
            onClick={() =>
              setLines((previous) => changeQuantity(previous, line.key, 1))
            }
          >
            <Icon name="plus" size={14} />
          </button>
        </div>
        {withNote && (
          <input
            className="line-note-input"
            aria-label={t('order.noteFor', { name: noteName })}
            placeholder={t('order.notePlaceholder')}
            maxLength={MAX_NOTES_LENGTH}
            value={line.notes}
            onChange={(event) =>
              setLines((previous) =>
                setLineNotes(previous, line.key, event.target.value),
              )
            }
          />
        )}
        <AllergyPicker
          label={label}
          selected={line.allergenRequirements}
          choices={allergenChoices}
          draft={line.allergyDraft}
          onToggle={(allergen) =>
            setLines((previous) =>
              toggleAllergenRequirement(previous, line.key, allergen),
            )
          }
          onDraftChange={(draft) =>
            setLines((previous) => setAllergyDraft(previous, line.key, draft))
          }
          onCommitDraft={() =>
            setLines((previous) => commitAllergyDrafts(previous, line.key))
          }
        />
        {item.modifiers.length > 0 && (
          <div
            className="allergy-choices line-modifiers"
            role="group"
            aria-label={t('order.modifiersFor', { label })}
          >
            {item.modifiers.map((modifier) => (
              <button
                key={modifier.id}
                type="button"
                aria-pressed={line.modifierIds.includes(modifier.id)}
                onClick={() =>
                  setLines((previous) =>
                    toggleModifier(previous, line.key, modifier.id),
                  )
                }
              >
                {modifier.name}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="cart-item-end">
        <strong>
          {formatCents(
            cents(item.price.amount) * BigInt(count),
            currency,
            language,
          )}
        </strong>
        <button
          className="remove-button"
          aria-label={t('order.remove', { label })}
          onClick={() => setLines((previous) => removeLine(previous, line.key))}
        >
          <Icon name="close" size={15} />
        </button>
      </div>
    </li>
  )
}
