import { useEffect, useRef } from 'react'
import type { CartLine } from '../domain/menu'
import { cents, formatCents, subtotalCents } from '../domain/menu'
import { Icon } from './Icon'
export function ReviewDialog({
  lines,
  service,
  table,
  note,
  currency,
  submitting,
  errors,
  onSubmit,
  onClose,
}: {
  lines: CartLine[]
  service: string
  table: string
  note: string
  currency: string
  submitting: boolean
  errors: string[]
  onSubmit: () => Promise<void>
  onClose: () => void
}) {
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
      <div className="dialog-heading">
        <span className="eyebrow">REVIEW YOUR ORDER</span>
        <button
          className="icon-button"
          aria-label="Close order review"
          disabled={submitting}
          onClick={onClose}
        >
          <Icon name="close" />
        </button>
      </div>
      <h2 id="review-title">One last look.</h2>
      <p className="muted">
        {service}
        {service === 'Dine in' ? ' · Table ' + table : ''}
      </p>
      <ul className="review-lines">
        {lines.map(({ item, quantity }) => (
          <li key={item.id}>
            <span>
              <b>{quantity} ×</b> {item.name}
            </span>
            <strong>
              {formatCents(
                cents(item.price.amount) * BigInt(quantity),
                currency,
              )}
            </strong>
          </li>
        ))}
      </ul>
      {note && (
        <div className="review-note">
          <span className="eyebrow">ORDER NOTE</span>
          <p>{note}</p>
        </div>
      )}
      <div className="total-row">
        <span>Estimated subtotal</span>
        <strong>{formatCents(subtotalCents(lines), currency)}</strong>
      </div>
      <p className="preview-notice">
        <Icon name="leaf" /> Confirming saves a real order in the synthetic
        development database. No payment is taken.
      </p>
      {errors.length > 0 && (
        <div className="submit-error" role="alert">
          <strong>Order not confirmed</strong>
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
        {submitting ? 'Saving order…' : 'Place order'} <Icon name="arrow" />
      </button>
      <button className="text-link" onClick={onClose} disabled={submitting}>
        Continue editing
      </button>
    </dialog>
  )
}
