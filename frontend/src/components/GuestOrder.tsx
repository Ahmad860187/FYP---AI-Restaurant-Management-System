import { useEffect, useRef, useState } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiFailure, postOrder } from '../api/restaurant'
import type { ApiOrder } from '../api/restaurant'
import { ConnectionRequired } from '../connectivity'
import { isRefusal } from '../domain/attempts'
import {
  commitAllergyDrafts,
  formatCents,
  hasAllergyDrafts,
  hasStuckAllergyDrafts,
  money,
  orderBody,
  subtotalCents,
} from '../domain/menu'
import type { CartLine } from '../domain/menu'
import { CartLineItem } from './CartLineItem'
import { Icon } from './Icon'
import { ReviewDialog } from './ReviewDialog'

const UNAVAILABLE_CODES = ['menu_item_unavailable', 'menu_item_not_found']

/**
 * A guest's own order from the table QR menu (SCRUM-55). It goes through the same
 * public order API as a waiter's dine-in order, so the server prices it, routes each
 * line to its kitchen station and lists it on the table's bill. There is no offline
 * queue for guests (ADR-0003 G5): when nothing can be sent the guest is told so and
 * the dishes stay here. An unconfirmed send keeps its Idempotency-Key, so sending the
 * same order again is applied once.
 */
export function GuestOrder({
  lines,
  setLines,
  allergenChoices,
  currency,
  table,
  onMenuStale,
}: {
  /** The draft, with dish names in the current language. */
  lines: CartLine[]
  setLines: Dispatch<SetStateAction<CartLine[]>>
  allergenChoices: string[]
  currency: string
  table: string
  /** The server refused a dish as unavailable: reload the menu, which drops it. */
  onMenuStale: () => void
}) {
  const { t, i18n } = useTranslation()
  const language = i18n.resolvedLanguage ?? 'en'
  const [reviewing, setReviewing] = useState(false)
  const [sending, setSending] = useState(false)
  const [errors, setErrors] = useState<string[]>([])
  const [confirmed, setConfirmed] = useState<ApiOrder | null>(null)
  const [allergyBlocked, setAllergyBlocked] = useState(0)
  // `unconfirmed`: this body was sent with this key and no answer came back.
  const attempt = useRef<{
    body: string
    key: string
    unconfirmed: boolean
  } | null>(null)
  const confirmation = useRef<HTMLDivElement>(null)
  const notice = useRef<HTMLDivElement>(null)
  const quantity = lines.reduce((total, line) => total + line.quantity, 0)
  const allergyStuck = hasStuckAllergyDrafts(lines)
  if (!allergyStuck && allergyBlocked !== 0) setAllergyBlocked(0)
  // A refused dish emptied the draft: nothing is left to send, so close the review
  // and keep its explanation on the page.
  const emptied = !sending && lines.length === 0 && errors.length > 0
  if (reviewing && emptied) setReviewing(false)
  useEffect(() => {
    if (confirmed) confirmation.current?.focus()
  }, [confirmed])
  useEffect(() => {
    if (!reviewing && emptied) notice.current?.focus()
  }, [reviewing, emptied])

  function review() {
    // A typed allergy is added before review, never dropped (SCRUM-39).
    const committed = commitAllergyDrafts(lines)
    setLines(committed)
    if (hasAllergyDrafts(committed)) {
      setAllergyBlocked((count) => count + 1)
      document
        .querySelector<HTMLInputElement>('input[data-stuck="true"]')
        ?.focus()
      return
    }
    setErrors([])
    setReviewing(true)
  }

  function explain(error: unknown, unconfirmed: boolean): string[] {
    if (error instanceof ApiFailure && UNAVAILABLE_CODES.includes(error.code)) {
      return [
        t('order.partlyUnavailable'),
        ...error.details.map((detail) =>
          t('order.noLongerAvailable', {
            name:
              lines[Number(detail.location[2])]?.item.name ?? t('order.anItem'),
          }),
        ),
        t('order.removedRetry'),
      ]
    }
    if (error instanceof ConnectionRequired && error.reason === 'required') {
      // An earlier send of this order got no answer and may be in the kitchen, so
      // the guest must not reorder it through a waiter.
      return [t(unconfirmed ? 'guest.offlinePending' : 'guest.offline')]
    }
    if (
      error instanceof ApiFailure &&
      error.status < 500 &&
      ![408, 429].includes(error.status)
    ) {
      return [t('guest.refused')]
    }
    // Sent, but no answer: the order may be in the kitchen already.
    return [t('guest.notConfirmed')]
  }

  async function send() {
    if (sending || lines.length === 0) return
    const body = orderBody(lines, 'Dine in', table)
    const serialized = JSON.stringify(body)
    // The same order keeps its key, so a retry after a lost answer is applied once.
    const current =
      attempt.current?.body === serialized
        ? attempt.current
        : { body: serialized, key: crypto.randomUUID(), unconfirmed: false }
    attempt.current = current
    setSending(true)
    setErrors([])
    try {
      const saved = await postOrder(body, current.key)
      attempt.current = null
      setLines([])
      setReviewing(false)
      setConfirmed(saved)
    } catch (error) {
      setErrors(explain(error, current.unconfirmed))
      // A refusal proves this key was never applied; any other failure after
      // sending leaves the outcome unknown.
      if (isRefusal(error)) current.unconfirmed = false
      else if (!(
        error instanceof ConnectionRequired && error.reason === 'required'
      ))
        current.unconfirmed = true
      if (error instanceof ApiFailure && UNAVAILABLE_CODES.includes(error.code))
        onMenuStale()
    } finally {
      setSending(false)
    }
  }

  return (
    <section
      id="guest-order"
      className="guest-order"
      aria-labelledby="guest-order-title"
    >
      <h2 id="guest-order-title">
        {t('guest.yourOrder')} <span>{quantity}</span>
      </h2>
      {confirmed && (
        <div
          ref={confirmation}
          tabIndex={-1}
          className="order-confirmation"
          role="status"
        >
          <strong>
            {t('guest.sent', { number: confirmed.display_number })}
          </strong>
          <span>
            {t('order.savedLines', {
              // Portions, as the guest counted them while ordering.
              count: confirmed.lines.reduce(
                (total, line) => total + line.quantity,
                0,
              ),
              total: money(confirmed.total, language),
            })}
          </span>
          <span>{t('guest.sentNext', { table })}</span>
          <button onClick={() => setConfirmed(null)}>
            {t('order.dismiss')}
          </button>
        </div>
      )}
      {!reviewing && emptied && (
        <div ref={notice} tabIndex={-1} className="submit-error" role="alert">
          <ul>
            {errors.map((message, index) => (
              <li key={`${index}-${message}`}>{message}</li>
            ))}
          </ul>
        </div>
      )}
      {lines.length === 0 ? (
        <p className="guest-empty">{t('guest.empty')}</p>
      ) : (
        <>
          <ul className="cart-lines">
            {lines.map((line) => (
              <CartLineItem
                key={line.key}
                line={line}
                allergenChoices={allergenChoices}
                currency={currency}
                setLines={setLines}
                withNote={false}
              />
            ))}
          </ul>
          <div className="total-row">
            <strong>{t('order.subtotal')}</strong>
            <strong>
              {formatCents(subtotalCents(lines), currency, language)}
            </strong>
          </div>
          <p className="muted small">{t('order.estimate')}</p>
          {allergyBlocked > 0 && allergyStuck && (
            <p
              className="order-allergy-alert"
              role="alert"
              key={allergyBlocked}
            >
              {t('order.allergyNotAdded')}
            </p>
          )}
          <button className="primary-button" onClick={review}>
            {t('order.review')} <Icon name="arrow" size={18} />
          </button>
        </>
      )}
      {reviewing && (
        <ReviewDialog
          guest
          lines={lines}
          service="Dine in"
          table={table}
          currency={currency}
          submitting={sending}
          errors={errors}
          onSubmit={send}
          onClose={() => setReviewing(false)}
        />
      )}
    </section>
  )
}
