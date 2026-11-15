import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  MAX_ALLERGEN_LABEL_LENGTH,
  MAX_ALLERGEN_REQUIREMENTS,
} from '../domain/menu'
import { Icon } from './Icon'

interface Props {
  /** Dish name in the interface language, for screen-reader labels. */
  name: string
  selected: string[]
  /** Allergen labels on the menu, offered as one-touch choices. */
  choices: string[]
  onToggle: (allergen: string) => void
}

/**
 * The guest's stated allergies for one order line (SCRUM-39). Chosen allergies stay
 * visible on the line; the menu's own labels are one tap away, and any other allergy
 * can be typed, so the kitchen never has to rely on someone remembering to tell it.
 */
export function AllergyPicker({ name, selected, choices, onToggle }: Props) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const [other, setOther] = useState('')
  const panel = useId()
  const isSelected = (label: string) =>
    selected.some(
      (allergen) => allergen.toLocaleLowerCase() === label.toLocaleLowerCase(),
    )
  const full = selected.length >= MAX_ALLERGEN_REQUIREMENTS
  const addOther = () => {
    if (!other.trim() || full) return
    if (!isSelected(other.trim())) onToggle(other)
    setOther('')
  }
  return (
    <div
      className="allergy-picker"
      role="group"
      aria-label={t('order.allergyFor', { name })}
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
        aria-expanded={open}
        aria-controls={panel}
        onClick={() => setOpen((value) => !value)}
      >
        <Icon name={open ? 'minus' : 'plus'} size={12} />
        {t('order.allergyToggle')}
      </button>
      {open && (
        <div id={panel} className="allergy-panel">
          {choices.length > 0 && (
            <div
              className="allergy-choices"
              role="group"
              aria-label={t('order.allergyChoices')}
            >
              {choices.map((label) => (
                <button
                  key={label}
                  aria-pressed={isSelected(label)}
                  disabled={full && !isSelected(label)}
                  onClick={() => onToggle(label)}
                >
                  {label}
                </button>
              ))}
            </div>
          )}
          <form
            className="allergy-other"
            onSubmit={(event) => {
              event.preventDefault()
              addOther()
            }}
          >
            <input
              aria-label={t('order.allergyOther')}
              placeholder={t('order.allergyOther')}
              maxLength={MAX_ALLERGEN_LABEL_LENGTH}
              value={other}
              disabled={full}
              onChange={(event) => setOther(event.target.value)}
            />
            <button type="submit" disabled={full || !other.trim()}>
              {t('order.allergyAdd')}
            </button>
          </form>
          {full && (
            <p className="small muted">
              {t('order.allergyLimit', { max: MAX_ALLERGEN_REQUIREMENTS })}
            </p>
          )}
        </div>
      )}
    </div>
  )
}
