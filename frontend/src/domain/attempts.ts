import { ApiFailure } from '../api/restaurant'

/**
 * Requests whose outcome is unknown: sent, but no answer came back. They are kept per
 * bill outside any screen (and across reloads in this tab), so a retry after switching
 * bills reuses the original body and Idempotency-Key and the server applies it once.
 */
export type Attempt<T> = { body: T; key: string }

const STORAGE_KEY = 'mise.unconfirmed.v1'

function load(): Record<string, Attempt<unknown>> {
  try {
    const parsed: unknown = JSON.parse(
      window.sessionStorage.getItem(STORAGE_KEY) ?? '{}',
    )
    return parsed && typeof parsed === 'object'
      ? (parsed as Record<string, Attempt<unknown>>)
      : {}
  } catch {
    return {}
  }
}

function save(all: Record<string, Attempt<unknown>>) {
  try {
    window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(all))
  } catch {
    // Storage full or blocked: the in-memory copy below still covers this visit.
  }
  memory = all
}

let memory: Record<string, Attempt<unknown>> | null = null
const current = () => (memory ??= load())

export function pendingAttempt<T>(scope: string): Attempt<T> | null {
  return (current()[scope] as Attempt<T> | undefined) ?? null
}

/** Start an attempt, or resume the unresolved one for this scope exactly as it was. */
export function beginAttempt<T>(scope: string, body: T): Attempt<T> {
  const existing = pendingAttempt<T>(scope)
  if (existing) return existing
  const attempt = { body, key: crypto.randomUUID() }
  save({ ...current(), [scope]: attempt })
  return attempt
}

/** Forget an attempt once its outcome is known. */
export function settleAttempt(scope: string) {
  const rest = { ...current() }
  delete rest[scope]
  save(rest)
}

// Requests on the wire in this tab, by scope. Kept outside any screen, so a screen
// that unmounts and comes back follows the request it started instead of losing it.
const running = new Map<string, Promise<unknown>>()

/** The request for this scope that has been sent and not yet answered, if any. */
export function runningAttempt<R>(scope: string): Promise<R> | null {
  return (running.get(scope) as Promise<R> | undefined) ?? null
}

/**
 * Send new work, or resume the scope's unresolved attempt with its original body and
 * key. While a request is on the wire every caller gets that same request, so nothing
 * is sent twice. The attempt is settled on success or a refusal, before callers resume.
 */
export function sendAttempt<T, R>(
  scope: string,
  body: T,
  request: (body: T, key: string) => Promise<R>,
): Promise<R> {
  const pending = runningAttempt<R>(scope)
  if (pending) return pending
  const attempt = beginAttempt(scope, body)
  const sent: Promise<R> = request(attempt.body, attempt.key)
    .then(
      (result) => {
        settleAttempt(scope)
        return result
      },
      (error: unknown) => {
        if (isRefusal(error)) settleAttempt(scope)
        throw error
      },
    )
    .finally(() => {
      if (running.get(scope) === sent) running.delete(scope)
    })
  running.set(scope, sent)
  return sent
}

/**
 * The server answered and refused the request, so nothing was applied. Network
 * failures, timeouts, rate limits and 5xx leave the outcome unknown.
 */
export function isRefusal(error: unknown): error is ApiFailure {
  return (
    error instanceof ApiFailure &&
    error.status >= 400 &&
    error.status < 500 &&
    error.status !== 408 &&
    error.status !== 429
  )
}

/** Test helper: forget everything, as a new tab would. */
export function resetAttempts() {
  memory = null
  running.clear()
  try {
    window.sessionStorage.removeItem(STORAGE_KEY)
  } catch {
    // ignore
  }
}
