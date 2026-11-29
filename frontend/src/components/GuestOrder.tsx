import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiFailure, postOrder } from '../api/restaurant'
import type { ApiMoney, ApiOrder, OrderBody } from '../api/restaurant'
import { ConnectionRequired } from '../connectivity'
import { isRefusal } from '../domain/attempts'
import {
  isGuestSendUnconfirmed,
  setGuestSendUnconfirmed,
  subscribeGuestSend,
} from '../domain/guestSend'
import {
  commitAllergyDrafts,
  decimalAmount,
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
 * the dishes stay here. After a send with no answer the draft is frozen and only that
 * same order, with the same Idempotency-Key, can be sent again, so it is applied once;
 * the server's answer (an order, or a refusal) unfreezes it.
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
  currency: ApiMoney['currency']
  table: string
  /** Reload the menu after a refusal based on unavailable items or changed prices. */
  onMenuStale: () => void
}) {
  const { t, i18n } = useTranslation()
  const language = i18n.resolvedLanguage ?? 'en'
  const [reviewing, setReviewing] = useState(false)
  const [sending, setSending] = useState(false)
  const [errors, setErrors] = useState<string[]>([])
  const [confirmed, setConfirmed] = useState<ApiOrder | null>(null)
  const [allergyBlocked, setAllergyBlocked] = useState(0)
  // The last order sent and its key, kept until the server answers.
  const attempt = useRef<{
    body: OrderBody
    serialized: string
    key: string
  } | null>(null)
  // That send got no answer: the order may already be in the kitchen.
  const unconfirmed = useSyncExternalStore(
    subscribeGuestSend,
    isGuestSendUnconfirmed,
  )
  // No edits while unconfirmed: a changed order would get a new key and a second
  // order in the kitchen.
  const edit: Dispatch<SetStateAction<CartLine[]>> = (change) => {
    if (!isGuestSendUnconfirmed()) setLines(change)
  }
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
  // Leaving this table (another link) forgets its send, as it forgets its dishes.
  useEffect(() => () => setGuestSendUnconfirmed(false), [])

  function review() {
    if (unconfirmed) {
      setReviewing(true)
      return
    }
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

  function explain(error: unknown, pending: boolean): string[] {
    if (error instanceof ApiFailure && error.code === 'order_price_changed') {
      return [t('guest.priceChanged')]
    }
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
      return [t(pending ? 'guest.offlinePending' : 'guest.offline')]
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
    const body = orderBody(lines, 'Dine in', table, {
      amount: decimalAmount(subtotalCents(lines)),
      currency,
    })
    const serialized = JSON.stringify(body)
    // An unconfirmed order is sent again exactly as it was, with its key, so the
    // server applies it once; otherwise the same order keeps its key too.
    const current =
      attempt.current &&
      (isGuestSendUnconfirmed() || attempt.current.serialized === serialized)
        ? attempt.current
        : { body, serialized, key: crypto.randomUUID() }
    attempt.current = current
    const pending = isGuestSendUnconfirmed()
    setSending(true)
    setErrors([])
    try {
      const saved = await postOrder(current.body, current.key)
      attempt.current = null
      setGuestSendUnconfirmed(false)
      setLines([])
      setReviewing(false)
      setConfirmed(saved)
    } catch (error) {
      setErrors(explain(error, pending))
      // A refusal proves this key was never applied, so editing resumes; any other
      // failure after sending leaves the outcome unknown.
      if (isRefusal(error)) {
        attempt.current = null
        setGuestSendUnconfirmed(false)
      } else if (!(
        error instanceof ConnectionRequired && error.reason === 'required'
      ))
        setGuestSendUnconfirmed(true)
      if (
        error instanceof ApiFailure &&
        (error.code === 'order_price_changed' ||
          UNAVAILABLE_CODES.includes(error.code))
      )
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
          {unconfirmed && (
            <p className="guest-paused" role="status">
              {t('guest.editingPaused')}
            </p>
          )}
          <fieldset className="guest-lines" disabled={unconfirmed}>
            <ul className="cart-lines">
              {lines.map((line) => (
                <CartLineItem
                  key={line.key}
                  line={line}
                  allergenChoices={allergenChoices}
                  currency={currency}
                  setLines={edit}
                  withNote={false}
                />
              ))}
            </ul>
          </fieldset>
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
            {t(unconfirmed ? 'guest.sendAgain' : 'order.review')}{' '}
            <Icon name="arrow" size={18} />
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
          canEdit={!unconfirmed}
        />
      )}
    </section>
  )
}
