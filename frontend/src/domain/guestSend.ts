/**
 * Whether a guest's order was sent and no answer came back (SCRUM-55). It may already
 * be in the kitchen, so while this is true the guest's draft is frozen, only the same
 * order can be sent again (with the same Idempotency-Key), and no screen tells the
 * guest to order through a waiter instead.
 */
let unconfirmed = false
const listeners = new Set<() => void>()

export const isGuestSendUnconfirmed = () => unconfirmed

export function subscribeGuestSend(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function setGuestSendUnconfirmed(value: boolean) {
  if (value === unconfirmed) return
  unconfirmed = value
  listeners.forEach((listener) => listener())
}
