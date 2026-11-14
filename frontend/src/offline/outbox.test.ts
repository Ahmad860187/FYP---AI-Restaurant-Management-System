import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { ApiFailure } from '../api/restaurant'
import type { ApiOrder, OrderBody } from '../api/restaurant'
import { discard, enqueue, flush, readOutbox, STORAGE_KEY } from './outbox'
import type { OutboxEntry } from './outbox'

const body = (table: string): OrderBody => ({
  channel: 'dine_in',
  table_label: table,
  lines: [{ menu_item_id: 'hummus', quantity: 1 }],
})
const order = (number: string) => ({ display_number: number }) as ApiOrder
const lost = () => new TypeError('Failed to fetch')

beforeEach(() => window.localStorage.clear())
afterEach(() => vi.restoreAllMocks())

test('queued work keeps the key it was captured with, even after a reload', () => {
  enqueue(body('T1'), 'key-1')
  enqueue(body('T1'), 'key-1')
  // A reload reads the same queue back from storage.
  const stored = JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? '')
  expect(stored).toHaveLength(1)
  expect(readOutbox()[0]).toMatchObject({ key: 'key-1', attempts: 0 })
})

test('a lost response is retried with the same key and leaves the queue only once acknowledged', async () => {
  enqueue(body('T1'), 'key-1')
  const send = vi
    .fn<(entry: OutboxEntry) => Promise<ApiOrder>>()
    // The server applied it, but the answer never arrived.
    .mockRejectedValueOnce(lost())
    // The retry is recognised by its key and replayed (HTTP 200), not applied again.
    .mockResolvedValueOnce(order('7'))

  const first = await flush(send)
  expect(first).toMatchObject({ sent: [], pending: 1 })
  expect(readOutbox()[0].attempts).toBe(1)

  const second = await flush(send)
  expect(second.sent.map(({ result }) => result.display_number)).toEqual(['7'])
  expect(send.mock.calls.map(([entry]) => entry.key)).toEqual([
    'key-1',
    'key-1',
  ])
  expect(readOutbox()).toEqual([])
})

test('work is sent oldest first and a failure holds back everything after it', async () => {
  enqueue(body('T1'), 'key-1')
  enqueue(body('T2'), 'key-2')
  const send = vi
    .fn<(entry: OutboxEntry) => Promise<ApiOrder>>()
    .mockRejectedValueOnce(new ApiFailure(503, 'unavailable', 'Try later'))
    .mockResolvedValue(order('1'))
  await flush(send)
  expect(send).toHaveBeenCalledTimes(1)
  expect(readOutbox().map((entry) => entry.key)).toEqual(['key-1', 'key-2'])
  await flush(send)
  expect(send.mock.calls.map(([entry]) => entry.key)).toEqual([
    'key-1',
    'key-1',
    'key-2',
  ])
  expect(readOutbox()).toEqual([])
})

test('a refusal is kept for a person to decide and never resent', async () => {
  enqueue(body('T1'), 'key-1')
  enqueue(body('T2'), 'key-2')
  const send = vi
    .fn<(entry: OutboxEntry) => Promise<ApiOrder>>()
    .mockRejectedValueOnce(
      new ApiFailure(422, 'menu_item_unavailable', 'Hummus is sold out.'),
    )
    .mockResolvedValueOnce(order('2'))
  const result = await flush(send)
  expect(result.refused.map((entry) => entry.refused)).toEqual([
    { code: 'menu_item_unavailable', message: 'Hummus is sold out.' },
  ])
  expect(result.sent).toHaveLength(1)
  await flush(send)
  expect(send).toHaveBeenCalledTimes(2)
  discard('key-1')
  expect(readOutbox()).toEqual([])
})

test('timeouts and rate limits are retried, not refused', async () => {
  enqueue(body('T1'), 'key-1')
  const send = vi
    .fn<(entry: OutboxEntry) => Promise<ApiOrder>>()
    .mockRejectedValueOnce(new ApiFailure(429, 'too_many_requests', 'Slow'))
    .mockRejectedValueOnce(new ApiFailure(408, 'request_timeout', 'Slow'))
    .mockResolvedValueOnce(order('3'))
  await flush(send)
  await flush(send)
  expect(readOutbox()[0].refused).toBeUndefined()
  await flush(send)
  expect(readOutbox()).toEqual([])
})

test('overlapping flushes share one pass, so nothing is sent twice at once', async () => {
  enqueue(body('T1'), 'key-1')
  let finish: (value: ApiOrder) => void = () => undefined
  const send = vi.fn(
    () =>
      new Promise<ApiOrder>((resolve) => {
        finish = resolve
      }),
  )
  const first = flush(send)
  const second = flush(send)
  expect(second).toBe(first)
  await vi.waitFor(() => expect(send).toHaveBeenCalledTimes(1))
  finish(order('4'))
  await first
  expect(send).toHaveBeenCalledTimes(1)
})

test('a damaged queue reads as empty instead of crashing the till', () => {
  window.localStorage.setItem(STORAGE_KEY, '{not json')
  expect(readOutbox()).toEqual([])
})
