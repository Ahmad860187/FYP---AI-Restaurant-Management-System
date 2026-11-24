# Offline outbox: queued work applied exactly once (SCRUM-114)

When an order is placed but the server cannot confirm it (network failure, timeout,
HTTP 5xx, 408 or 429), the review dialog offers **Save on this device and send
automatically**. The order then goes into a small queue in the browser
(`frontend/src/offline/outbox.ts`). Each queued order is its own `localStorage`
record named `mise.outbox.v1:<Idempotency-Key>`.

## Why it is applied exactly once

- The queued order keeps the `Idempotency-Key` of the attempt that failed. Every
  retry sends that same key; a new key is never made for queued work.
- The server stores each key with a hash of the request (SCRUM-130). A retry of
  work it already applied returns **200** with the original order instead of
  creating another one, even when several retries race.
- An entry leaves the queue only after the server acknowledges it (201 or 200). A
  lost acknowledgement just means one more harmless replay.
- Entries are sent oldest first, one at a time. A network or server failure stops
  the pass and keeps that entry and everything after it for the next pass.
- If the server refuses an entry (other 4xx, e.g. a dish sold out meanwhile), it is
  kept, marked refused, never resent, and shown for a person to discard.

The queue is sent when the order screen opens, when the browser reports it is back
online, every 15 seconds while entries wait, and on **Send now**. Calls made while a
pass is running share it.

## Several tabs

- Queuing, acknowledging and discarding each write or remove only their own record,
  never a shared list, so one tab cannot overwrite another tab's newly queued order.
- Sending holds a cross-tab lock (Web Locks API, `mise-outbox-send`), so only one tab
  sends and updates entries at a time. An update never recreates an entry that was
  acknowledged or discarded meanwhile.
- In a browser without Web Locks, two tabs may send the same entry at once; no entry
  is lost and the server's idempotency turns the second send into a replay.

Discounts and payments (SCRUM-24/22) use the same `Idempotency-Key` rule on the
server, so they can join this queue later without server changes.

## Limits

- Guest orders from a table QR code (SCRUM-55) are never queued. A guest may leave
  or order through a waiter meanwhile, which a late automatic send would duplicate,
  and nobody would see a refused entry. ADR-0003 G5 keeps guests off the outage path,
  so the guest is told the order was not sent and to ask their server; an unconfirmed
  send keeps its key, so sending it again is applied once.
- Only orders are queued. Card payments are never queued offline (ADR-0001), and
  with a cloud-hosted server a queued order reaches the kitchen only once sent. With the
  in-restaurant server (ADR-0003) the kitchen keeps receiving orders during an internet
  outage; offline printing and cash (SCRUM-112) are still deferred.
- The server numbers and timestamps a queued order when it arrives, not when it
  was captured.
- `localStorage` was chosen over IndexedDB for synchronous writes and no new
  dependency; one record per entry gives the same no-lost-update property as one
  IndexedDB record per entry. It holds a few hundred orders comfortably. Clearing
  site data clears the queue.
- Changes made both offline and online to the same record (SCRUM-115) are not
  handled here.
