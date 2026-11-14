import { ApiFailure } from '../api/restaurant'
import type { ApiOrder, OrderBody } from '../api/restaurant'

/**
 * Durable queue of work captured while the server could not be reached (US-048a).
 *
 * Exactly once: each entry keeps the Idempotency-Key it was given when the work was
 * captured, and every retry sends that same key. An entry leaves the queue only after
 * the server acknowledges it (201 created, or 200 replay when an earlier attempt was
 * applied but its response was lost), so a retried transmission can never apply twice.
 */
export type OutboxEntry = {
  key: string
  kind: 'order'
  body: OrderBody
  createdAt: string
  attempts: number
  /** Set when the server refused the entry; it then waits for a person to decide. */
  refused?: { code: string; message: string }
}

export type FlushResult = {
  sent: { entry: OutboxEntry; result: ApiOrder }[]
  refused: OutboxEntry[]
  pending: number
}

export type Sender = (entry: OutboxEntry) => Promise<ApiOrder>

/**
 * One storage record per entry, named by its key. Queuing, acknowledging and
 * discarding each touch only their own record, so tabs never rewrite (and lose)
 * each other's entries the way a shared array would.
 */
export const STORAGE_PREFIX = 'mise.outbox.v1:'
const recordName = (key: string) => STORAGE_PREFIX + key
const listeners = new Set<() => void>()

function parse(raw: string | null): OutboxEntry | null {
  if (!raw) return null
  try {
    const parsed: unknown = JSON.parse(raw)
    return parsed && typeof parsed === 'object' && 'key' in parsed
      ? (parsed as OutboxEntry)
      : null
  } catch {
    return null
  }
}

/** Every entry, oldest first. */
export function readOutbox(): OutboxEntry[] {
  const entries: OutboxEntry[] = []
  for (let index = 0; index < window.localStorage.length; index++) {
    const name = window.localStorage.key(index)
    if (!name?.startsWith(STORAGE_PREFIX)) continue
    const entry = parse(window.localStorage.getItem(name))
    if (entry) entries.push(entry)
  }
  return entries.sort(
    (a, b) =>
      a.createdAt.localeCompare(b.createdAt) || a.key.localeCompare(b.key),
  )
}

function changed() {
  listeners.forEach((listener) => listener())
}

export function subscribeOutbox(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

/** Queue work under the key of its first attempt. Queuing the same key twice is a no-op. */
export function enqueue(body: OrderBody, key: string): OutboxEntry {
  const existing = parse(window.localStorage.getItem(recordName(key)))
  if (existing) return existing
  const entry: OutboxEntry = {
    key,
    kind: 'order',
    body,
    createdAt: new Date().toISOString(),
    attempts: 0,
  }
  window.localStorage.setItem(recordName(key), JSON.stringify(entry))
  changed()
  return entry
}

export function discard(key: string) {
  window.localStorage.removeItem(recordName(key))
  changed()
}

/** Never brings back an entry that was acknowledged or discarded meanwhile. */
function update(key: string, change: Partial<OutboxEntry>) {
  const current = parse(window.localStorage.getItem(recordName(key)))
  if (!current) return
  window.localStorage.setItem(
    recordName(key),
    JSON.stringify({ ...current, ...change }),
  )
  changed()
}

/** The server answered and refused the request itself; resending would not help. */
function isRefusal(error: unknown): error is ApiFailure {
  return (
    error instanceof ApiFailure &&
    error.status >= 400 &&
    error.status < 500 &&
    error.status !== 408 &&
    error.status !== 429
  )
}

let running: Promise<FlushResult> | null = null

async function pass(send: Sender): Promise<FlushResult> {
  const result: FlushResult = { sent: [], refused: [], pending: 0 }
  for (;;) {
    // Re-read every time: another tab may have sent or discarded entries.
    const entry = readOutbox().find((candidate) => !candidate.refused)
    if (!entry) break
    try {
      const saved = await send(entry)
      discard(entry.key)
      result.sent.push({ entry, result: saved })
    } catch (error) {
      if (isRefusal(error)) {
        const refused = { code: error.code, message: error.message }
        update(entry.key, { refused, attempts: entry.attempts + 1 })
        result.refused.push({ ...entry, refused })
        continue
      }
      update(entry.key, { attempts: entry.attempts + 1 })
      break
    }
  }
  result.pending = readOutbox().filter((entry) => !entry.refused).length
  return result
}

/**
 * Send queued entries oldest first, one at a time. A network or server failure stops
 * the pass and keeps the entry (and every later one) for the next pass, so order is
 * kept. Calls made while a pass is running in this tab share that pass; other tabs
 * wait for the cross-tab send lock.
 */
export function flush(send: Sender): Promise<FlushResult> {
  running ??= withSendLock(() => pass(send)).finally(() => {
    running = null
  })
  return running
}

/**
 * One sender across all tabs (Web Locks API), so only one tab updates or acknowledges
 * entries at a time. Browsers without it still never lose entries (one record each);
 * at worst two tabs send the same entry and the server replays it.
 */
export const SEND_LOCK = 'mise-outbox-send'
function withSendLock<T>(work: () => Promise<T>): Promise<T> {
  return 'locks' in navigator && navigator.locks
    ? navigator.locks.request(SEND_LOCK, work)
    : work()
}
