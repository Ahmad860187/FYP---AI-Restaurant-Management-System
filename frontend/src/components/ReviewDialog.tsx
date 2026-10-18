import { useEffect, useRef } from 'react'
import type { CartLine } from '../domain/menu'
import { money, subtotalCents } from '../domain/menu'
import { Icon } from './Icon'
export function ReviewDialog({
  lines,
  service,
  table,
  note,
  onClose,
}: {
  lines: CartLine[]
  service: string
  table: string
  note: string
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
      onCancel={onClose}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div className="dialog-heading">
        <span className="eyebrow">ORDER PREVIEW</span>
        <button
          className="icon-button"
          aria-label="Close order preview"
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
            <strong>{money(item.priceCents * quantity)}</strong>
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
        <span>Sample subtotal</span>
        <strong>{money(subtotalCents(lines))}</strong>
      </div>
      <p className="preview-notice">
        <Icon name="leaf" /> This is a design preview. No order has been sent or
        charged.
      </p>
      <button className="primary-button" onClick={onClose}>
        Continue editing <Icon name="arrow" />
      </button>
    </dialog>
  )
}
