import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import {
  connectionFetch,
  CONNECTION_TIMEOUT_MS,
  getDisconnectedAt,
  monitorConnection,
  requireConnection,
} from './connectivity'

let fetchMock: ReturnType<typeof vi.fn>
let stop: (() => void) | undefined
beforeEach(async () => {
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true)
  fetchMock = vi.fn(async () => new Response('{}'))
  vi.stubGlobal('fetch', fetchMock)
  await connectionFetch('/api/test')
  fetchMock.mockClear()
})
afterEach(() => {
  stop?.()
  stop = undefined
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  sessionStorage.clear()
})

test('browser loss blocks mutations without a request; online waits for a verified response', async () => {
  stop = monitorConnection(() => connectionFetch('/api/test'))
  await new Promise((done) => setTimeout(done, 0))
  const online = vi.spyOn(navigator, 'onLine', 'get')
  online.mockReturnValue(false)
  window.dispatchEvent(new Event('offline'))
  const since = getDisconnectedAt()
  expect(since).not.toBeNull()
  fetchMock.mockClear()
  await expect(connectionFetch('/api/pay', { method: 'POST' })).rejects.toThrow(
    'No request was sent',
  )
  expect(fetchMock).not.toHaveBeenCalled()
  let resolve!: (response: Response) => void
  fetchMock.mockImplementation(
    () =>
      new Promise<Response>((done) => {
        resolve = done
      }),
  )
  online.mockReturnValue(true)
  window.dispatchEvent(new Event('online'))
  expect(getDisconnectedAt()).toBe(since)
  resolve(new Response('{}'))
  await vi.waitFor(() => expect(getDisconnectedAt()).toBeNull())
  fetchMock.mockResolvedValue(new Response('{}'))
  await connectionFetch('/api/pay', { method: 'POST' })
})

test('API loss with browser still online is detected, retains its start time, and recovers', async () => {
  fetchMock.mockRejectedValue(new TypeError('Failed to fetch'))
  await expect(connectionFetch('/api/test')).rejects.toThrow(
    'Cannot reach the server',
  )
  const since = getDisconnectedAt()
  await expect(connectionFetch('/api/test')).rejects.toThrow()
  expect(getDisconnectedAt()).toBe(since)
  expect(sessionStorage.getItem('mise.disconnectedAt')).toBe(String(since))
  fetchMock.mockResolvedValue(new Response('{}', { status: 401 }))
  await connectionFetch('/api/test')
  expect(getDisconnectedAt()).toBeNull() // Authentication failure is not a network outage.
  expect(sessionStorage.getItem('mise.disconnectedAt')).toBeNull()
})

test('caller cancellation does not declare an outage', async () => {
  const controller = new AbortController()
  controller.abort()
  fetchMock.mockRejectedValue(new DOMException('Aborted', 'AbortError'))
  await expect(
    connectionFetch('/api/test', { signal: controller.signal }),
  ).rejects.toThrow('Aborted')
  expect(getDisconnectedAt()).toBeNull()
})

test('a hanging request times out and a lost mutation is never automatically replayed', async () => {
  vi.useFakeTimers()
  fetchMock.mockImplementation(
    (_url, init: RequestInit) =>
      new Promise((_resolve, reject) => {
        init.signal?.addEventListener('abort', () =>
          reject(new DOMException('Aborted', 'AbortError')),
        )
      }),
  )
  const pending = expect(
    connectionFetch('/api/order', { method: 'POST' }),
  ).rejects.toThrow('may have reached the server')
  await vi.advanceTimersByTimeAsync(CONNECTION_TIMEOUT_MS)
  await pending
  expect(getDisconnectedAt()).not.toBeNull()
  expect(fetchMock).toHaveBeenCalledTimes(1)
})

test('a response started before disconnection cannot clear the outage', async () => {
  let resolve!: (response: Response) => void
  fetchMock.mockImplementation(
    () =>
      new Promise<Response>((done) => {
        resolve = done
      }),
  )
  const pending = connectionFetch('/api/test')
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
  expect(requireConnection).toThrow()
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true)
  resolve(new Response('{}'))
  await pending
  expect(getDisconnectedAt()).not.toBeNull()
})

test('the monitor detects API failure while idle and recovers without replaying writes', async () => {
  vi.useFakeTimers()
  stop = monitorConnection(() => connectionFetch('/api/test'))
  await vi.advanceTimersByTimeAsync(0)
  fetchMock.mockRejectedValue(new TypeError('Connection refused'))
  await vi.advanceTimersByTimeAsync(10000)
  expect(getDisconnectedAt()).not.toBeNull()
  fetchMock.mockResolvedValue(new Response('{}'))
  await vi.advanceTimersByTimeAsync(10000)
  expect(getDisconnectedAt()).toBeNull()
  expect(fetchMock.mock.calls.every(([, init]) => !init.method)).toBe(true)
})

test('blocked taps preserve a recovery response already in flight', async () => {
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
  expect(requireConnection).toThrow()
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true)
  let resolve!: (response: Response) => void
  fetchMock.mockImplementation(
    () =>
      new Promise<Response>((done) => {
        resolve = done
      }),
  )
  const pending = connectionFetch('/api/test')
  expect(requireConnection).toThrow()
  resolve(new Response('{}'))
  await pending
  expect(getDisconnectedAt()).toBeNull()
})

test('only an explicitly queued sender can send while an outage is recorded', async () => {
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
  expect(requireConnection).toThrow()
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true)
  await expect(
    connectionFetch('/api/pay', { method: 'POST' }),
  ).rejects.toMatchObject({ reason: 'required' })
  expect(fetchMock).not.toHaveBeenCalled()
  await connectionFetch(
    '/api/orders',
    { method: 'POST', headers: { 'Idempotency-Key': 'saved-key' } },
    { guard: false },
  )
  expect(fetchMock).toHaveBeenCalledTimes(1)
  expect(getDisconnectedAt()).toBeNull()
})

test('a server answer outranks the browser offline hint until the server fails', async () => {
  // Internet down, restaurant network up (ADR-0003): the browser says offline.
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
  expect(requireConnection).toThrow()
  expect(getDisconnectedAt()).not.toBeNull()
  await connectionFetch('/api/test') // the in-restaurant server answered
  expect(getDisconnectedAt()).toBeNull()
  expect(requireConnection).not.toThrow()
  fetchMock.mockClear()
  await connectionFetch('/api/orders', { method: 'POST' })
  expect(fetchMock).toHaveBeenCalledTimes(1)
  // The local network itself drops: taps are blocked again without a request.
  fetchMock.mockRejectedValue(new TypeError('Failed to fetch'))
  await expect(connectionFetch('/api/test')).rejects.toThrow()
  fetchMock.mockClear()
  await expect(
    connectionFetch('/api/pay', { method: 'POST' }),
  ).rejects.toMatchObject({ reason: 'required' })
  expect(fetchMock).not.toHaveBeenCalled()
})

test('menu loads without AbortSignal.any and releases the caller listener', async () => {
  vi.spyOn(AbortSignal, 'any').mockImplementation(() => {
    throw new Error('unsupported')
  })
  const controller = new AbortController()
  const remove = vi.spyOn(controller.signal, 'removeEventListener')
  const { getMenu } = await import('./api/restaurant')
  await expect(getMenu(controller.signal)).resolves.toEqual({})
  expect(fetchMock).toHaveBeenCalledTimes(1)
  expect(remove).toHaveBeenCalledWith('abort', expect.any(Function))
})

test('forwarded caller cancellation aborts the request without declaring an outage', async () => {
  const controller = new AbortController()
  fetchMock.mockImplementation(
    (_url, init: RequestInit) =>
      new Promise((_resolve, reject) => {
        init.signal?.addEventListener('abort', () =>
          reject(new DOMException('Aborted', 'AbortError')),
        )
      }),
  )
  const pending = connectionFetch('/api/test', { signal: controller.signal })
  const result = expect(pending).rejects.toThrow('Aborted')
  controller.abort()
  await result
  expect(getDisconnectedAt()).toBeNull()
})
