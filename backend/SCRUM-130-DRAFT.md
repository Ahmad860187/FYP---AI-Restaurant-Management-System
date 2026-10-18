# SCRUM-130: PostgreSQL backend implementation

Jira: https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-130

PR: https://github.com/Ahmad860187/FYP---AI-Restaurant-Management-System/pull/14

The filename is retained for existing links; this is no longer a validation-only
draft. PR #12's contract and PR #13's reviewed schema are merged. PR #14 includes
main `5f866ab` through a history-preserving merge. No schema, migration, seed,
frontend or teammate-branch changes are part of SCRUM-130.

## Implemented behavior

All six contracted HTTP routes are implemented:

- Menu: restaurant-scoped categories and item ordering, current open prices in
  the restaurant's currency, availability and allergen labels. Items without a
  current price in that currency are omitted rather than given invented prices;
  ordering such a known item returns `menu_item_unavailable`.
- Create/get order: shared request models and aggregate validation errors; separate
  repeated lines; authoritative server Decimal prices/totals and persistent name,
  price, station, allergen and note snapshots.
- Stations and station queue: scoped station lookup, oldest-first tickets, only
  that station's lines, excluding served lines. Ticket labels come from snapshots.
- Status updates: row-locked queued -> preparing -> ready -> served transitions,
  repeated current status as a no-op with unchanged timestamp/history, skips and
  reversals rejected with 409, one event for each real transition.

`app.ordering` owns SQL and transaction boundaries; `app.order_validation` only
formats all domain failures from a projection of the locked scoped rows. Requests
never supply availability or prices. Mixed line failures retain the first failing
line's top-level code and specific codes/locations in every detail, as documented
in the earlier slice. The merged database's non-blank dine-in label constraint
is checked before writing, returning the existing 422 validation envelope instead
of a database CHECK exception, with any failing menu lines also included.

Creation locks the restaurant, requested items and open prices with FOR SHARE,
then calls Sidra's `allocate_display_number()` in the same transaction as the
order, lines and initial queued history. Numbers use the allocator's 04:00
restaurant-local business date. Line order is recovered from the initial status
event identity, preserving repeated lines without introducing a schema column.

The SHA-256 request hash is computed from the validated model's JSON values with
sorted keys, compact separators and explicit defaults (e.g. absent notes becomes
null). UUID spelling and JSON key order/whitespace do not change the fingerprint.
For a restaurant/key pair: 201 creates, 200 replays the current saved order, 409
rejects another body. A 422 writes nothing. Only the named unique idempotency
constraint triggers retry recovery: roll back the entire losing transaction
(including its number), then read the winning order and compare its hash.
Unrelated integrity/storage failures are not disguised as retries.

## Verification

Local Windows / Python 3.14.4, pinned backend dependencies, isolated PostgreSQL
18.6 on loopback port 55432 and database `scrum130_api_test` (synthetic data only):

```powershell
# From backend/
$env:TEST_DATABASE_URL='postgresql+psycopg://scrum130@127.0.0.1:55432/scrum130_api_test'
.venv/Scripts/python.exe -m ruff format --check .
.venv/Scripts/python.exe -m ruff check .
.venv/Scripts/python.exe -m pip check
.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider
.venv/Scripts/python.exe -m pytest tests/test_contract_snapshot.py -q -p no:cacheprovider
```

The full run passed **131 tests, none skipped**. Formatting/lint and dependency
checks passed. Tests exercise production routes through TestClient and independent
PostgreSQL sessions, not the test-only /validate harness as evidence of creation.
They cover migrations/schema/seed, menu, snapshots and Decimal arithmetic, all
invalid lines, tenant isolation, normalized retries, forced same-key races with
identical/different bodies, transaction rollback, local-day numbering, shared
menu/price locks, station routing/order, status history and concurrent double taps.
An earlier full run passed 127 with a local pytest cache-directory warning; the
final run disables only pytest's cache plugin and has no warning or skipped tests.

From root: `python -B -m unittest discover -s tests -v` and `git diff --check`.
Exact final governance and CI outcomes are recorded on PR #14.

The OpenAPI export was regenerated: only the six obsolete 501 responses disappear;
request/response models and contract decisions are unchanged. Kitchen WebSocket
event schemas are unchanged.

Local `docker compose config --quiet` cannot run because Docker is not installed.
The `compose-smoke` GitHub Actions job performs config validation, backend image
build, PostgreSQL startup, migrations, seed twice, backend startup, and real
container health/menu requests, then removes its disposable CI containers/volume.
Its observed result is recorded in the PR; do not infer success merely from this
job's presence.

## Limits and human handoff

No browser/frontend integration or SCRUM-132 test ownership is taken over.
No WebSocket transport, auth/roles, payments, cancellations, price publishing,
or full offline kitchen support is introduced. H6b remains deferred under Accepted
ADR-0001. Restaurant scoping is not user authentication; do not pilot with real
restaurant data before the separately required auth/security decisions.

The schema still does not validate timezone names; invalid configured IANA zones
fail numbering rather than guessing. A future menu must also respect the
contract's bounded Money range for totals. No claim is made that passing these
checks establishes production readiness or measured kitchen latency.

Sidra independently reviews the latest revision. Human approval and required
checks remain necessary before anyone merges. No agent approves/merges or marks
Jira Done.
