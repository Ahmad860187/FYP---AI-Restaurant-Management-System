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

export const STORAGE_KEY = 'mise.outbox.v1'
const listeners = new Set<() => void>()

export function readOutbox(): OutboxEntry[] {
  try {
    const parsed: unknown = JSON.parse(
      window.localStorage.getItem(STORAGE_KEY) ?? '[]',
    )
    return Array.isArray(parsed) ? (parsed as OutboxEntry[]) : []
  } catch {
    return []
  }
}

function write(entries: OutboxEntry[]) {
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(entries))
  listeners.forEach((listener) => listener())
}

export function subscribeOutbox(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

/** Queue work under the key of its first attempt. Queuing the same key twice is a no-op. */
export function enqueue(body: OrderBody, key: string): OutboxEntry {
  const entries = readOutbox()
  const existing = entries.find((entry) => entry.key === key)
  if (existing) return existing
  const entry: OutboxEntry = {
    key,
    kind: 'order',
    body,
    createdAt: new Date().toISOString(),
    attempts: 0,
  }
  write([...entries, entry])
  return entry
}

export function discard(key: string) {
  write(readOutbox().filter((entry) => entry.key !== key))
}

function update(key: string, change: Partial<OutboxEntry>) {
  write(
    readOutbox().map((entry) =>
      entry.key === key ? { ...entry, ...change } : entry,
    ),
  )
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
 * kept. Calls made while a pass is running share that pass.
 */
export function flush(send: Sender): Promise<FlushResult> {
  running ??= pass(send).finally(() => {
    running = null
  })
  return running
}
