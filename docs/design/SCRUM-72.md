# SCRUM-72 — inspect metric evidence

First catalog evidence slice, based on main `d038109`. No translation work.

Open `/#/insights` through Reports & evidence. Staff with reports.read choose a
business date and metric, then open View evidence with one action. Exact figures,
scope, assumptions, missing-data reasons and source records are shown. The screen
is English while translation is deferred. Failed evidence requests clear the old
figure; changed recomputed rows produce a visible warning.

Browser previews: [phone](SCRUM-72-phone.png), [desktop](SCRUM-72-desktop.png).
These use synthetic API responses; PostgreSQL correctness is checked separately
by `test_evidence.py`, not claimed from the screenshots.

`POST /api/v1/restaurants/{restaurant_id}/insights/evidence?offset=0&limit=50`
accepts the existing metric query body. Pass a finding's `evidence.recompute`
body so relative periods become fixed business dates. Requires `reports.read`
and the existing session/CSRF/Origin checks. Refusals use the existing audit
boundary; successful reads record `evidence:<metric>`.

The response contains the freshly computed rows and a page of contributing
orders, order lines, or sold-out periods. Source IDs come from the metric,
never from caller-supplied IDs. Every source query also checks restaurant_id.
Orders include exact gross sales, discounts and net sales; lines include
historical unit price and quantity; periods include their original timestamps.
Notes retain the metric's assumptions and describe current-record semantics.
An empty period returns `unavailable`, its reason, and no figures.

Example synthetic Friday body:

```json
{"metric":"sales_summary","period":{"start_date":"2026-11-13","end_date":"2026-11-13"}}
```

For the existing test fixture, the two contributing orders have net sales
15.75 USD and 6.50 USD, reproducing 22.25 USD. This is test data, not restaurant
performance. `next_offset` retrieves contributors beyond the old 50-ID preview.
Top-dish evidence deliberately includes all candidate lines used for ranking,
matching the existing catalog semantics.

Remaining acceptance work: integrate future findings and invoice/shift evidence
when those producers exist. This endpoint is not a saved
historical snapshot: concurrent writes may change results between pages or reads.
Money stays in separate currencies. No AI calls, migrations or new dependencies.
SCRUM-72 remains In Progress; this slice alone does not complete AC1–AC3.

Validation on 25 Nov 2026: 403 backend tests passed against a dedicated PostgreSQL
18 test database, none skipped; 144 frontend unit tests; 31 root process tests;
one Edge browser test covering 1440px desktop and 390px phone; Ruff, frontend
lint/format, API consistency and production build passed. Local Node is 25.9,
outside the declared Node 24 range, so CI on the declared runtime remains needed.
No full existing browser suite, container run or remote CI run is claimed for
this branch. Existing PRs #50/#52 touch metric internals this endpoint reuses;
recheck integration after either merges.

Snapshot follow-up: staff authorization can commit its audit transaction. The
evidence route now starts its repeatable-read snapshot after that commit; a
regression checks the isolation level during the actual catalog read.
