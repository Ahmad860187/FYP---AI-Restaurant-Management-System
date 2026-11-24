# ADR-0005: One shared check per table

Status: Proposed. Not to be implemented until the team approves it (table below).
Date: 2026-11-24
Decision owner: Ahmad Karnib
Jira: [SCRUM-55](https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-55) (US-019b, AC2; epic EP-07 Guest Channels)
Reviewers: Sidra Smadi (architecture, database), Sleiman Koumaira (payments and discounts,
SCRUM-22/24), Theana Mansour (backend; outbox and tips)

> **Proposed decision:** add a small `checks` table. Every order belongs to exactly one check.
> A dine-in order joins its table's open check for that business day, or opens one; a
> takeaway order gets its own check. A check closes when a payment or discount brings its
> balance to exactly zero, and the next order at that table opens a new check. A check's id
> is the id of the order that opened it, so existing payments, discounts, idempotency keys
> and the Bills screen keep working. Kitchen tickets, order numbers, the guest receipt key,
> stock and the offline outbox do not change.

## Context and user need

SCRUM-55 AC2: "Given a guest places an order, when it is confirmed, then it enters the same
flow as a waiter's order and is attached to the table's check."

Today one order is one bill. `get_bill` and `list_bills` work per order
([bills.py:118](../../backend/app/bills.py), [bills.py:169](../../backend/app/bills.py)).
Payments and discounts reference one order through composite foreign keys
([models.py:1034](../../backend/app/models.py), [models.py:1122](../../backend/app/models.py)),
and the payment row lock is the order row ([payments.py:117-122](../../backend/app/payments.py)).
PR #49 lets guests order from the table QR code through the same public `POST /orders` as
waiters. Without this ADR, a table where a guest orders twice and a waiter adds drinks has
three separate bills, and the cashier settles them one by one.

On 2026-11-22 the product owner (Ahmad) decided: **one shared bill per table**, for guest and
waiter orders alike. That changes how payments and discounts are applied and adds a table,
which [DECISION_PROTOCOL.md](DECISION_PROTOCOL.md) lists as ADR territory ("database …
payments").

## Decision criteria

Hard requirements:
- Money stays exact (`Decimal`) and computed on the server; one currency per bill.
- Every new row and query is scoped by `restaurant_id`, with composite foreign keys
  ([ordering-schema.md](ordering-schema.md) design rules).
- A guest phone and a waiter ordering for the same table at the same moment end on one check.
- Order idempotency and the offline outbox are unchanged: a replayed order keeps its request
  hash and lands on its original check ([OFFLINE_OUTBOX.md](../collaboration/OFFLINE_OUTBOX.md)).
- Payment and discount retries stay idempotent.
- Kitchen dispatch, display numbers and the guest receipt key (ADR-0002) are unchanged, so the
  8 Dec demo path (guest QR order in Arabic with a nut allergy) runs the code of PR #49.
- The demo-critical part can merge by Fri 27 Nov; the sprint ends Mon 30 Nov 12:00.

Weighted preferences: smallest change to merged payment, discount and tip code (high); the
current Bills screen keeps working while PRs land (high); PRs under about 400 hand-written
lines (medium); easy to extend to a "close table" action and table list later (medium).

Unknowns: how often real tables span the 04:00 business-day rollover; whether pilots want a
table list instead of typed labels (OP-03).

## Options considered

### Option A – A stored `checks` table (proposed)

Orders get a `check_id`. The open check of a table is found or created in the same
transaction that saves the order, by one upsert guarded by a partial unique index. Payments
and discounts act on the whole check.

- Benefits: one place that says which orders share a bill; the database enforces one open
  check per table and one currency per check; the race is solved by the index, not by code.
- Costs: migration 0020 with a backfill; payment and discount code moves from "lock the order"
  to "lock the check". About 1,200 lines over five PRs, tests included.
- Failure modes: a typed table label that does not match (T7 vs T17) joins the wrong check;
  a forgotten open check absorbs the next party at that table until 04:00.

### Option B – Compute checks on read, keep money rows per order

No new table: a check is the table's orders on one business day while they still owe.
A table payment is split across the orders, oldest first, as several `payments` rows with
derived idempotency keys.

- Rejected: membership is derived from timestamps that do not follow lock order, so a
  payment can count an order that later reads as outside the check. Splitting one payment
  into several append-only rows (ON DELETE RESTRICT) is the most new money code of the three
  options, and the Bills screen must be rewritten before the demo.

### Option C – Append to the table's open order

A table has one open order; a second order adds its lines to it.

- Rejected: it rewires order identity, replay, display numbers, kitchen ticket grouping,
  stock and the receipt key (which ADR-0002 defines per order), all on the path the demo
  opens with, eight days before the sprint ends.

### Simpler baseline – keep one bill per order

What PR #49 delivers on its own: the guest order is on a bill labelled with the table.
It stays the fallback if this ADR is not approved in time, and the demo still works.

## Evidence and experiments

- 2026-11-22, read-only design review of this repository at 698d9f3 (no backend change
  since, up to 5b1e2d4). It mapped the bill, payment, discount, tip, ordering, kitchen and
  offline code, wrote options A, B and C in full, and scored each out of 10 against two sets
  of criteria. Correctness (money, tenants, races, replay): A 8, B 6, C 5. Delivery
  (deadline, PR size, disruption to merged work): A 8, B 5, C 4. Corrections from that
  scoring are folded into this ADR (business date in the open-check key; check id equals
  the opening order id).
- Facts checked in code on 2026-11-24: the foreign keys and partial-index precedent
  ([models.py:359](../../backend/app/models.py)), the payment hash taken from the path id
  before the lock ([payments.py:119](../../backend/app/payments.py)), and the Bills screen
  using `order_id` as the bill's handle ([BillsWorkspace.tsx:262](../../frontend/src/components/BillsWorkspace.tsx),
  [PaymentPanel.tsx:23](../../frontend/src/components/PaymentPanel.tsx)).
- Not measured: nothing was prototyped or run for this ADR. The race and closing rules
  below are design claims; PR1 and PR2 must prove them with PostgreSQL tests.
- It stays Proposed until the team approves it.

## Recommendation (Option A)

### Data model (migration 0020)

New table `checks`:

| Column | Meaning |
|---|---|
| `id` | Always the id of the order that opened the check (generated in Python before insert). |
| `restaurant_id`, `currency` | FK to `restaurants(id, menu_currency)`, like `orders`. |
| `table_label` | The label as typed on the opening order; NULL for takeaway. |
| `table_key` | Normalised table identity, used only to find the open check; NULL for takeaway. |
| `business_date` | The opening order's business date. |
| `opened_at`, `last_order_at` | Database clock. |
| `closed_at` | When the check stopped taking orders. "Paid" stays derived from the balance. |

- Unique `(restaurant_id, id)` and `(restaurant_id, id, currency)`, as on `orders`.
- Partial unique index `uq_checks_open_table` on `(restaurant_id, business_date, table_key)`
  `WHERE closed_at IS NULL`: at most one open check per table per business day. Keeping the
  business date in the key means yesterday's unpaid check never absorbs today's party.
- `orders.check_id` NOT NULL, FK `(restaurant_id, check_id, currency)` to `checks`.
- `payments` and `order_discounts` keep `order_id` and their FK to `orders`, and gain a
  second FK from `(restaurant_id, order_id, currency)` to `checks`: new money rows store the
  check id, which is also the opening order's id, so both keys hold.
- Backfill: one closed check per existing order, with the same id. Every existing payment
  and discount already points at its check. Downgrade is refused once any check holds more
  than one order.

### Attaching an order

- Inside `create_order`'s transaction, after the idempotency replay check and validation:
  dine-in runs `INSERT … ON CONFLICT (restaurant_id, business_date, table_key) WHERE
  closed_at IS NULL DO UPDATE SET last_order_at = now() RETURNING id`; takeaway inserts its
  own check. A replay returns the original order on its original check.
- `table_key`: invisible characters removed (the existing `_visible` rule), Unicode NFKC,
  every decimal digit mapped to ASCII (so Arabic-Indic `٧` equals `7`), case folded, spaces
  removed. So "T7", "t 7", "Ｔ７" and "T٧" are one table; "Table 7" is another. The stored
  `table_label` and the order's request hash are unchanged, so queued orders still replay.
- The guest sends nothing new and never sees the check.

### Money

- Every existing rule runs once against the check: `_settle` for payments, tips and USD/LBP
  conversion ([payments.py:77](../../backend/app/payments.py)), and the discount amount and
  limits ([bills.py:255](../../backend/app/bills.py)).
- Check bill: subtotal = all lines of all its orders; discounts and payments = rows whose
  `order_id` is the check id; balance = subtotal − discounts − paid.
- Payments and discounts lock the check row; the payment and discount hashes are computed
  from the check id after resolving the order to its check.
- A payment or discount that brings the balance to exactly zero sets `closed_at` under that
  lock. A closed check never takes another order and never reopens. A tip after closing is
  still accepted, as today.
- A percent discount is a percent of the check subtotal at that moment, stored as an amount.

### API and screens

- PR2 keeps every route and shape. `GET /orders/{order_id}/bill`, `POST …/payments` and
  `POST …/discounts` accept any order on a check and act on the whole check; `GET /bills`
  lists one row per check. The current Bills screen therefore settles a whole table as soon
  as PR2 merges.
- PR3 adds fields (orders per bill, order numbers per list row) and an optional
  `expected_balance` that returns 409 `bill_changed` when an order arrived after the cashier
  opened the bill. PR4 shows "Table T7 · Orders 12, 15" and groups lines per order.

## Product answers (Ahmad, approved 2026-11-24)

| Question | Answer |
|---|---|
| A table pays, then orders dessert | A new check opens. |
| A walkout or comped table | Staff end it with a discount to zero and a reason. A "close table" action comes later. |
| Someone edits the QR link to another table | Accepted for the demo; next step is an unguessable code per table in the QR. |
| Can guests see the table's total? | No. The receipt key still opens only their own order. |
| Percent discount | Applies to the bill so far; later orders are not discounted. |
| Takeaway | One check per order, as today. |
| Split by item (US-002b) | Out of scope; several people can still pay parts by amount. |
| A party across the 04:00 rollover | Two checks. |
| An offline waiter order arriving after the table paid | It joins the table's current open check or opens one. |
| Reports (PR #48) | Stay per order; check discounts count against the opening order. |
| Ticket and owners | Stays under SCRUM-55. Ahmad builds; Sidra reviews this ADR and PR1; Sleiman reviews PR2. |

## Security, privacy and product consequences

- Tenant separation: every new query filters `restaurant_id` first; composite foreign keys
  reject cross-restaurant references; an order id from another restaurant returns 404.
- Guest links: `POST /orders` is public and the table label comes from an editable URL, so
  a guessed label can add orders to another party's check. ADR-0002 already lists guest
  abuse controls as open; a shared check raises the cost of that gap. Accepted for the demo.
- ADR-0003: a shared check works only while guest and staff orders reach one database. The
  internet-facing guest site is still undecided; during an outage guests order through staff.
- Reports: check discounts land on the opening order, so that order's net sales can look low
  while totals stay exact.
- Rollback: the code can be reverted while checks hold one order each. After shared checks
  exist, payments point at check ids that other orders depend on, so rollback means a
  forward fix, not a downgrade.
- Known gaps, not fixed here: no void or move-order flow; money routes write no success audit
  (ADR-0002 asks for one); `list_bills` sums items in SQL while `get_bill` counts lines with a
  status event.

## Delivery plan

| PR | Scope | Size (with tests) | Needed for the demo |
|---|---|---|---|
| PR0 | This ADR | ~245 | Yes: approve by Wed 25 Nov |
| PR1 | `checks` table, migration 0020 and backfill; every order gets its own closed check; no behaviour change | ~300 | Yes |
| PR2 | A table's orders share one check; bills, payments and discounts per check; close at zero | ~380 | Yes: merge by Fri 27 Nov |
| PR3 | Contract fields for orders per bill and `expected_balance` / `bill_changed` | ~170 | No |
| PR4 | Bills screen: table headings, lines per order, table receipt, stale-balance notice | ~260 | No |

Migration 0020 is renumbered if another migration merges first (one Alembic head). PR #49
(guest ordering) does not depend on this plan.

## Team approval

Pending. Each reviewer records a decision here before PR1 merges.

| Person | Decision | Date | Where |
|---|---|---|---|
| Ahmad Karnib | Chose one shared bill per table (2026-11-22); approved this design and the product answers (decision owner) | 2026-11-24 | Recorded in this PR |
| Sidra Smadi | Pending | | |
| Sleiman Koumaira | Pending | | |
| Theana Mansour | Pending | | |

## Revisit triggers

- Typed labels put orders on the wrong check in testing: add a table list (OP-03).
- Guest-link abuse is seen, or a pilot starts: per-table QR secrets or staff confirmation.
- Staff need to close, move or merge checks by hand: a "close table" and "move order" action
  with its own permission key and audit.
- Splitting by item (US-002b) is scheduled: revisit how payments map to orders.
- The internet-facing guest site lands somewhere other than the staff database.
