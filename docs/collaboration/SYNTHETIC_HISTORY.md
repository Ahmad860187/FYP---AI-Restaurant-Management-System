# SCRUM-155: reproducible synthetic restaurant history

This is invented evaluation/demo data, never real restaurant performance. Label
every presentation result **synthetic data**. The generator does not call a model,
enable AI, change dish prices, or claim that an analytics feature passed evaluation.

## Run once

Use the SCRUM-155 checkout and an empty PostgreSQL database whose name ends in
`_demo` (or `_test`). From `backend/`, after installing the project's dependencies:

```powershell
$env:DATABASE_URL = 'postgresql+psycopg://restaurant_app:YOUR_LOCAL_PASSWORD@127.0.0.1:5432/fall_history_demo'
python -m scripts.demo_history --migrate --seed 42 --end-date 2026-11-26
```

The initial run prompts privately for a **demo-only** password (12–128 characters)
for SCRUM-153's five `demo.*` accounts. It can also read `DEMO_PASSWORD` from the
environment. Never commit a password or the real connection string. The password
is not included in the JSON report. Existing account passwords are preserved.

The command applies this checkout's migrations when `--migrate` is supplied,
reuses SCRUM-153's menu/roles/recipe/modifier setup and the original seed, and
adds exactly 90 completed restaurant business dates. The example covers
29 Aug–26 Nov 2026. Choose an end date before the restaurant's current business
date. Without `--end-date`, the first run selects yesterday; reruns reuse that
stored date, so the window does not slide silently.

An untouched original `python -m scripts.seed` database is also recognized: the
history command finishes SCRUM-153 account/recipe setup without replacing the
original menu or sample ticket. Extra tenants, users or operational records do
not qualify for that initialization path.

Keep the JSON output as the dataset receipt. It contains the seed, generator
version, date range, restaurant ID, record counts, a SHA-256 of the generated
facts, the planted-event ground truth, and the two known setup price rises with
their exact timestamps and an `in_period` flag. The receipt is also stored atomically
in `staff_access_events` as `demo.history`.

The [verified seed-42 example](../design/SCRUM-155-example.json) contains 2,477
orders, 4,954 order lines, 19,816 kitchen status events and 2,477 settled payments
for the example date range. Its 392 discounts include the planted give-away week.

## Rerun or reset

Run the same command again. It verifies the generated facts and returns
`created: false`, without writing rows, consuming order numbers, resetting stock,
or changing passwords. If a historical record or parameter changed, the command
refuses and preserves the existing data. For another seed/date, create another
empty `_demo` database; there is no destructive reset option.

Reproduction means the same **seed + end date + generator version**, using the
same PostgreSQL timezone rules. UUIDs, facts and receipt hash are reproducible
on fresh databases. PostgreSQL identity sequence values on status/cost events,
password hashes and live catalog/recipe state are not part of the archive
hash. Identity values identify records, not business facts. Fresh history setup
pins the two baseline cost changes before the archive window. An existing setup
keeps its real timestamps: recognized baseline rises are listed in
`setup_price_rises`, and any within the archive enter the hash. A pre-existing
baseline therefore may have a different receipt/hash from a fresh database.

Version 2 changes the timing samples and archive hash. A version-1 manifest is
refused without modifying it; use a new dedicated database for version 2. Live
availability, current ingredient costs and closing the original bowl price for a
new price do not invalidate unchanged historical observations. Editing an archived
payment still causes a safe refusal. The hash does not certify today's recipe or
current catalog after a rehearsal edit; use a fresh controlled dataset before
evaluating current cost/margin results against the planted ground truth.

For held-out data, repeat on a different fresh database with `--seed 73` and the
same end date. Dates/types of planted events remain fixed; orders, quantities,
payment mix and timing samples change. Neither seed is real-world validation.

## What the records contain

- Dine-in and takeaway orders, all eight original dishes plus a synthetic
  chicken bowl, all five kitchen stations, lunch/evening peaks, and higher
  Saturday/Sunday volume. Orders at 01:00 belong to the previous business date.
- Every historical line has queued → preparing → ready → served timestamps;
  completed historical lines do not populate the live kitchen queue.
- Reasoned percentage discounts and exactly settled bills. USD cash/card and
  LBP cash payments use stored exact Decimal amounts. The synthetic conversion
  is 89,500 LBP/USD, recorded as a bounded historical rate and on each LBP
  payment. It is not a current market-rate claim.
- An explicitly synthetic bowl recipe, ingredient cost change and closed
  peak-time unavailability period. The original rehearsal menu, current rates,
  sample ticket, passwords and inventory are preserved.

This is an **archive fixture**, not replay through ordering/payment APIs. It
does not replay old orders against today's opening stock or generate historical
stock deliveries. The new bowl is for analysis; its archive recipe has no seeded
current stock. Do not use the archive to claim inventory reconciliation.

## Planted ground truth

Dates below are relative to the receipt's inclusive end date, in Asia/Beirut:

| Event | Stored records and expected fact |
|---|---|
| Ingredient rise | At end − 13 days, synthetic chicken rises from 0.020000 to 0.028000 USD/g (+40%). A bowl uses 250 g chicken plus 0.20 USD rice. At a fixed 20 USD selling price, cost rises from 5.20 to 7.20 USD and gross margin falls from 74% to 64%, crossing the **assumed** 70% evaluation target. |
| Slow station | From end − 13 days, Grill preparation takes 35–45 minutes on Saturday/Sunday at 20:00–21:59, matching the busier generated evening hours; normal Grill samples take 8–14 minutes. Queue wait and served delay vary independently for each line. |
| Peak sell-out | On the last Saturday in the window, the synthetic bowl is sold out 20:00–22:00. No bowl is ordered during that interval; availability is restored afterwards. |
| Give-away week | On the final seven days, every order has a 60% `Manager goodwill` discount, versus a 10% `Regular guest` discount on approximately one normal order in twelve. Payments settle the discounted balance exactly. |

The 70% target is labelled in the receipt; it is not an invented persistent
restaurant setting. Cost-change records are not invoices or supplier records.
Those integrations remain the relevant producers' work.

Fresh-history setup dates Demo chicken +20% and Demo flatbread +2% at noon on
the day before the archive starts. The receipt explicitly lists both with
`in_period: false`. Existing recognized setup events are preserved and listed as
known non-planted rises, including any inside the requested window. Other
pre-existing in-window cost changes are refused. Setup, history and receipt use
one transaction: an overlapping earlier-day plain seed or any later failure
leaves the previous table contents unchanged.

| Station | Normal preparation minutes | Queue wait minutes |
|---|---|---|
| Cold mezze | 4–8 | 1–2 |
| Grill | 8–14 | 2–5 |
| Fryer | 5–9 | 1–4 |
| Bar | 1–4 | 1–2 |
| Pastry | 2–5 | 1–3 |

Each line has its own seeded sample; ready-to-served delay is 1–3 minutes.
Discounts follow the application's Decimal `ROUND_HALF_UP` rule. If an older
seed's exchange rate spans the archive, its period is split around the bounded
historical rate. Before/after values and existing payment rate snapshots are
preserved, so a lookup by time has only one applicable rate.

## Consumer handoff and limits

Use the receipt's `restaurant_id`, dates and planted-event IDs. The existing
metric catalog reads the actual orders, discounts and sold-out records; recipe
costing reads the actual costed components. Kitchen evaluation should join
`order_item_status_events` to the same restaurant's order lines and station.
Generated requests have separate synthetic fingerprints and must not be replayed
as real API idempotency attempts.

SCRUM-147 can consume these hourly catalog results and measure its candidates
against labelled anomalous hours. This generator does not supply causes,
scheduling, delivery, or a precision/recall score. SCRUM-144's official Rule 6 run
still requires its own controlled setup, a second distinct synthetic restaurant,
native-language review and the real model run; a generator test is not that pass.

For ADR-0003, use a **dedicated rehearsal** Compose project with `POSTGRES_DB`
ending in `_demo`, build this checkout's backend image, then run from
`deploy/restaurant/` with that project's usual `-p` / `--env-file` flags:

```text
docker compose run --rm -e DEMO_PASSWORD backend python -m scripts.demo_history --migrate --seed 42 --end-date 2026-11-26
```

`APP_ENV=restaurant` is supported. Production/prod environments and unrelated
databases/tenants/accounts are refused before migrations. Stop rehearsal use
while loading the fixture. This is an operator command, never application startup.

## Review verification

Includes main `df88e6a`, using Python 3.14.4, PostgreSQL 18 and Node 24.22.0.

- Full backend suite on a new dedicated PostgreSQL database: **886
  passed, zero skipped**, including 33 history cases. New regressions cover the
  receipt's baseline rises, fresh/existing setup, unknown cost overlaps, an
  earlier-day plain seed refused with the entire database snapshot unchanged,
  initial setup rollback, preserved live catalog edits, rate-period splitting,
  per-station times, busy-hour slowdown and half-cent discount rounding.
- Frontend: **161 passed**; API type consistency, formatting, lint and production
  build passed. Root process checks: **31 passed**. Backend Ruff/format and
  whitespace checks passed.
- Actual CLI on a new `_demo` database: migrations and the 90-day version-2 load
  succeeded. The second command returned `created: false`, identical counts and
  SHA-256 `53834dae328a7dc722017ea96bd31f1be024d6dead360436900e23a2d5fdb1de`.
- Combined local preview with the SCRUM-72 frontend: actual Chrome owner sign-in
  → reports and brief → evidence showed the same 26 Nov 2026 / Asia/Beirut scope,
  24 orders and USD 292.00 net. Arabic drawer placement and the shared font were
  checked. This combined preview is not a claim that PR #63 contains PR #64.

No new Compose/outage run, physical-device or real-model evaluation is claimed.
Independent review and the approved event-build selection remain separate.
