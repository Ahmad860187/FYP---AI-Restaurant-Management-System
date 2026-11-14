import { useCallback, useEffect, useMemo, useState } from 'react'
import { useSyncExternalStore } from 'react'
import {
  discard,
  flush,
  readOutbox,
  STORAGE_PREFIX,
  subscribeOutbox,
} from './outbox'
import type { OutboxEntry, Sender } from './outbox'

export const RETRY_INTERVAL_MS = 15_000

function subscribe(listener: () => void) {
  const unsubscribe = subscribeOutbox(listener)
  // Another tab changed the queue.
  const onStorage = (event: StorageEvent) => {
    if (event.key === null || event.key.startsWith(STORAGE_PREFIX)) listener()
  }
  window.addEventListener('storage', onStorage)
  return () => {
    unsubscribe()
    window.removeEventListener('storage', onStorage)
  }
}

// A string, so an unchanged queue compares equal and does not re-render.
const snapshot = () => JSON.stringify(readOutbox())

/** Keeps sending queued work: now, when the browser comes back online, and every 15 s. */
export function useOutbox(send: Sender) {
  const raw = useSyncExternalStore(subscribe, snapshot)
  const entries = useMemo(() => JSON.parse(raw) as OutboxEntry[], [raw])
  const [sent, setSent] = useState<string[]>([])
  const sendNow = useCallback(async () => {
    const result = await flush(send)
    if (result.sent.length)
      setSent((previous) => [
        ...previous,
        ...result.sent.map(({ result: order }) => order.display_number),
      ])
  }, [send])

  useEffect(() => {
    const onOnline = () => void sendNow()
    // Send anything left from earlier visits as soon as the screen is up.
    const first = window.setTimeout(onOnline, 0)
    window.addEventListener('online', onOnline)
    const timer = window.setInterval(() => {
      if (readOutbox().some((entry) => !entry.refused)) void sendNow()
    }, RETRY_INTERVAL_MS)
    return () => {
      window.clearTimeout(first)
      window.removeEventListener('online', onOnline)
      window.clearInterval(timer)
    }
  }, [sendNow])

  return {
    entries,
    sent,
    sendNow,
    discard,
    clearSent: () => setSent([]),
  }
}
