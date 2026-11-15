import { useId, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  allergenLabel,
  fitAllergyDraft,
  MAX_ALLERGEN_REQUIREMENTS,
} from '../domain/menu'
import { Icon } from './Icon'

interface Props {
  /** The line as screen readers know it (dish, note and allergies), in the interface language. */
  label: string
  selected: string[]
  /** Allergen labels on the menu, offered as one-touch choices. */
  choices: string[]
  /** Text typed in "Other allergy", kept on the order line so it is never lost. */
  draft: string
  onToggle: (allergen: string) => void
  onDraftChange: (draft: string) => void
  /** Adds the typed allergy to the line (on Add, Enter or closing the panel). */
  onCommitDraft: () => void
}

/**
 * The guest's stated allergies for one order line (SCRUM-39). Chosen allergies stay
 * visible on the line; the menu's own labels are one tap away, and any other allergy
 * can be typed, so the kitchen never has to rely on someone remembering to tell it.
 * Typed text stays on the order line until it is added (Add, Enter, closing the
 * panel, or "Review order"), so it is never silently dropped. It is deliberately not
 * added on blur: that would change the layout under the finger mid-tap and race a
 * chip toggle for the same allergen.
 */
export function AllergyPicker({
  label,
  selected,
  choices,
  draft,
  onToggle,
  onDraftChange,
  onCommitDraft,
}: Props) {
  const { t } = useTranslation()
  // Mounting with typed text (e.g. back from another screen) really opens the panel,
  // so clearing the text to retype it never collapses it mid-edit.
  const [open, setOpen] = useState(() => allergenLabel(draft) !== '')
  const panel = useId()
  const field = useRef<HTMLInputElement>(null)
  // Where the cursor belongs after an edit that had to be fitted (-1: leave it).
  // It is set before the browser handles the next key, so fast typing never races it.
  const pendingCaret = useRef(-1)
  const placeCaret = () => {
    const caret = pendingCaret.current
    pendingCaret.current = -1
    if (caret >= 0) field.current?.setSelectionRange(caret, caret)
  }
  // After React writes the fitted text (which moves the cursor to the end)...
  useLayoutEffect(placeCaret)
  const isSelected = (allergen: string) =>
    selected.some((other) => other.toLowerCase() === allergen.toLowerCase())
  const full = selected.length >= MAX_ALLERGEN_REQUIREMENTS
  const pending = allergenLabel(draft) !== ''
  const stuck = pending && full && !isSelected(allergenLabel(draft))
  // Typed text keeps the panel open (also after leaving the screen and coming back),
  // so an allergy that will be sent is never hidden from the waiter.
  const expanded = open || pending
  return (
    <div
      className="allergy-picker"
      role="group"
      aria-label={t('order.allergyFor', { name: label })}
    >
      {selected.length > 0 && (
        <ul className="allergy-selected">
          {selected.map((allergen) => (
            <li key={allergen}>
              <span>{allergen}</span>
              <button
                aria-label={t('order.allergyRemove', { allergen })}
                onClick={() => onToggle(allergen)}
              >
                <Icon name="close" size={12} />
              </button>
            </li>
          ))}
        </ul>
      )}
      <button
        className="allergy-toggle"
        aria-expanded={expanded}
        aria-controls={panel}
        onClick={() => {
          if (!expanded) {
            setOpen(true)
            return
          }
          // A typed allergy that cannot fit stays in view with the limit message.
          if (stuck) return
          if (pending) onCommitDraft()
          setOpen(false)
        }}
      >
        <Icon name={expanded ? 'minus' : 'plus'} size={12} />
        {t('order.allergyToggle')}
      </button>
      {expanded && (
        <div id={panel} className="allergy-panel">
          {choices.length > 0 && (
            <div
              className="allergy-choices"
              role="group"
              aria-label={t('order.allergyChoices')}
            >
              {choices.map((choice) => (
                <button
                  key={choice}
                  aria-pressed={isSelected(choice)}
                  disabled={full && !isSelected(choice)}
                  onClick={() => onToggle(choice)}
                >
                  {choice}
                </button>
              ))}
            </div>
          )}
          <form
            className="allergy-other"
            onSubmit={(event) => {
              event.preventDefault()
              onCommitDraft()
            }}
          >
            <input
              aria-label={t('order.allergyOther')}
              placeholder={t('order.allergyOther')}
              value={draft}
              data-stuck={stuck || undefined}
              ref={field}
              onChange={(event) => {
                const input = event.target
                const { value, caret } = fitAllergyDraft(
                  draft,
                  input.value,
                  input.selectionStart ?? undefined,
                )
                // Like maxlength: keep the cursor right after what was inserted.
                pendingCaret.current = caret
                onDraftChange(value)
                // ...or, when a refused key leaves the text unchanged and nothing
                // re-renders, right after React restores the controlled value.
                if (caret >= 0) queueMicrotask(placeCaret)
              }}
            />
            <button type="submit" disabled={full || !pending}>
              {t('order.allergyAdd')}
            </button>
          </form>
          {full && (
            <p className="small muted" role={stuck ? 'alert' : undefined}>
              {t('order.allergyLimit', { max: MAX_ALLERGEN_REQUIREMENTS })}
            </p>
          )}
        </div>
      )}
    </div>
  )
}
