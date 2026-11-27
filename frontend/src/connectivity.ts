import i18next from './i18n'

const STORAGE_KEY = 'mise.disconnectedAt'
export const CONNECTION_TIMEOUT_MS = 8000
export const CONNECTION_CHECK_MS = 10000
const listeners = new Set<() => void>()
let revision = 0

function savedDisconnection(): number | null {
  try {
    const value = Number(sessionStorage.getItem(STORAGE_KEY))
    if (value > 0 && value <= Date.now()) return value
  } catch {
    // The indicator still works when storage is blocked.
  }
  return navigator.onLine ? null : Date.now()
}

let disconnectedAt = savedDisconnection()
// The server answered while the browser reported no network. With an in-restaurant
// server (ADR-0003) the local network can work during an internet outage, so the
// server's answer outranks the browser's hint until the connection changes again.
let serverOutranksHint = false
export const getDisconnectedAt = () => disconnectedAt
export function subscribeConnection(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

function recordConnection(connected: boolean) {
  serverOutranksHint = connected && !navigator.onLine
  const next = connected ? null : (disconnectedAt ?? Date.now())
  if (!connected || next !== disconnectedAt) revision++
  try {
    if (next === null) sessionStorage.removeItem(STORAGE_KEY)
    else sessionStorage.setItem(STORAGE_KEY, String(next))
  } catch {
    /* Storage is optional. */
  }
  if (next === disconnectedAt) return
  disconnectedAt = next
  listeners.forEach((listener) => listener())
}

export class ConnectionRequired extends Error {
  constructor(
    public readonly reason:
      'required' | 'uncertain' | 'unavailable' = 'required',
  ) {
    super(i18next.t(`connection.${reason}` as const))
  }
}

/** Guard for connection-dependent operations, including future card/loyalty APIs. */
export function requireConnection() {
  if (disconnectedAt !== null) throw new ConnectionRequired()
  if (!navigator.onLine && !serverOutranksHint) {
    recordConnection(false)
    throw new ConnectionRequired()
  }
}

/** Never retries a mutation: a lost response may already have committed. */
export async function connectionFetch(
  url: string,
  init: RequestInit = {},
  options: { guard?: boolean; timeoutMs?: number } = {},
) {
  const mutation = !['GET', 'HEAD'].includes(
    (init.method || 'GET').toUpperCase(),
  )
  if (mutation && options.guard !== false) requireConnection()
  const started = revision
  const controller = new AbortController()
  // Forward caller cancellation without AbortSignal.any (older guest browsers).
  const cancel = () => controller.abort(init.signal?.reason)
  if (init.signal?.aborted) cancel()
  else init.signal?.addEventListener('abort', cancel, { once: true })
  const signal = controller.signal
  const timer = setTimeout(
    () => controller.abort(),
    options.timeoutMs ?? CONNECTION_TIMEOUT_MS,
  )
  try {
    const response = await fetch(url, { ...init, signal })
    // Ignore a response from before a later connection change. A response is proof
    // the server is reachable, even if the browser reports no network.
    if (started === revision) {
      if (response.status >= 500) recordConnection(false)
      else recordConnection(true)
    }
    return response
  } catch (error) {
    if (init.signal?.aborted) throw error
    if (started === revision) recordConnection(false)
    throw new ConnectionRequired(mutation ? 'uncertain' : 'unavailable')
  } finally {
    clearTimeout(timer)
    init.signal?.removeEventListener('abort', cancel)
  }
}

/** The browser lost its network: pause until a fresh API response says otherwise. */
export function reportBrowserOffline() {
  recordConnection(false)
}

/** Browser events are hints; only a fresh API response clears an outage. */
export function monitorConnection(probe: () => Promise<unknown>) {
  if (disconnectedAt !== null) recordConnection(false)
  let running = false
  const check = async () => {
    if (running) return
    running = true
    try {
      await probe()
    } catch {
      /* Requests report network failures themselves. */
    } finally {
      running = false
    }
  }
  const offline = reportBrowserOffline
  const online = () => {
    void check()
  }
  window.addEventListener('offline', offline)
  window.addEventListener('online', online)
  const timer = setInterval(online, CONNECTION_CHECK_MS)
  void check()
  return () => {
    clearInterval(timer)
    window.removeEventListener('offline', offline)
    window.removeEventListener('online', online)
  }
}
