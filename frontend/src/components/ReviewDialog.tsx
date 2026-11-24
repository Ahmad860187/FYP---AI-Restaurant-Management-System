import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import type { CartLine } from '../domain/menu'
import {
  cents,
  chosenModifierNames,
  formatCents,
  formatList,
  subtotalCents,
} from '../domain/menu'
import { Icon } from './Icon'
import { ConnectionStatus } from './ConnectionStatus'
export function ReviewDialog({
  lines,
  service,
  table,
  currency,
  submitting,
  errors,
  onSubmit,
  onQueue,
  onClose,
  guest = false,
  canEdit = true,
}: {
  lines: CartLine[]
  service: 'Dine in' | 'Takeaway'
  table: string
  currency: string
  submitting: boolean
  errors: string[]
  onSubmit: () => Promise<void>
  /** Offered after an uncertain failure: save on this device and send automatically. */
  onQueue?: () => void
  onClose: () => void
  /** A guest at the table (SCRUM-55): guest connection wording and "Send order". */
  guest?: boolean
  /** False while an unconfirmed guest send freezes the order: no "Continue editing". */
  canEdit?: boolean
}) {
  const { t, i18n } = useTranslation()
  const language = i18n.resolvedLanguage ?? 'en'
  const dialogRef = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = dialogRef.current
    const previouslyFocused =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null
    dialog?.showModal()
    return () => {
      dialog?.close()
      if (previouslyFocused?.isConnected) previouslyFocused.focus()
    }
  }, [])
  return (
    <dialog
      ref={dialogRef}
      className="review-dialog"
      aria-labelledby="review-title"
      onCancel={(event) => {
        if (submitting) event.preventDefault()
        else onClose()
      }}
      onClick={(event) => {
        if (!submitting && event.target === event.currentTarget) onClose()
      }}
    >
      <ConnectionStatus guest={guest} />
      <div className="dialog-heading">
        <h2 id="review-title">{t('review.title')}</h2>
        <button
          className="icon-button"
          aria-label={t('review.close')}
          disabled={submitting}
          onClick={onClose}
        >
          <Icon name="close" />
        </button>
      </div>
      <p className="muted">
        {service === 'Dine in'
          ? t('review.dineInTable', { table })
          : t('order.takeaway')}
      </p>
      <ul className="review-lines">
        {lines.map((line) => {
          const { key, item, quantity, notes, allergenRequirements } = line
          const changes = chosenModifierNames(line)
          return (
            <li key={key}>
              <span>
                <b>{quantity} ×</b> {item.name}
                {notes.trim() && (
                  <small className="line-note">{notes.trim()}</small>
                )}
                {changes.length > 0 && (
                  <small className="line-note">
                    {t('review.modifiers', {
                      modifiers: formatList(changes, language),
                    })}
                  </small>
                )}
                {allergenRequirements.length > 0 && (
                  <small className="line-allergy">
                    {t('review.allergy', {
                      allergens: formatList(allergenRequirements, language),
                    })}
                  </small>
                )}
              </span>
              <strong>
                {formatCents(
                  cents(item.price.amount) * BigInt(quantity),
                  currency,
                  language,
                )}
              </strong>
            </li>
          )
        })}
      </ul>
      <div className="total-row">
        <span>{t('review.estimatedSubtotal')}</span>
        <strong>{formatCents(subtotalCents(lines), currency, language)}</strong>
      </div>
      <p className="preview-notice">{t('review.notice')}</p>
      {errors.length > 0 && (
        <div className="submit-error" role="alert">
          <strong>{t('review.notConfirmed')}</strong>
          <ul>
            {errors.map((message, index) => (
              <li key={`${index}-${message}`}>{message}</li>
            ))}
          </ul>
        </div>
      )}
      <button
        className="primary-button"
        onClick={() => void onSubmit()}
        disabled={submitting}
      >
        {submitting
          ? t(guest ? 'guest.sending' : 'review.saving')
          : t(guest ? 'guest.send' : 'review.place')}{' '}
        <Icon name="arrow" />
      </button>
      {onQueue && !submitting && (
        <button className="secondary-button" onClick={onQueue}>
          {t('outbox.queue')}
        </button>
      )}
      {canEdit && (
        <button className="text-link" onClick={onClose} disabled={submitting}>
          {t('review.continue')}
        </button>
      )}
    </dialog>
  )
}
