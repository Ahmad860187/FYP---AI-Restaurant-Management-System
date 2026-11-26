# SCRUM-68 — first in-app pre-shift brief

This is a partial implementation: available records, produced on demand when a
manager opens `/#/brief`. It is not automatic delivery before a scheduled shift.
The new route requires `reports.read`; owners can grant it to managers through
the existing permission screen. Translation remains deferred.

`GET /api/v1/restaurants/{restaurant_id}/insights/brief` returns:

- Previous completed business day's exact sales, discounts and order count per
  currency, using the existing metric catalog and 04:00 restaurant-time rollover.
- Sold-out history from that same period, with its original interpretation and
  evidence. Empty recorded-event sections are omitted in the screen.
- Latest three ingredient cost-rise events from that period, their total count,
  original six-decimal costs, unit/currency and source IDs. Reductions, other days
  and other restaurants are excluded. A price-rise event is not a dish-price change.
- Missing inputs: demand forecast, preparation quantities, previous-shift problems
  and actions, and scheduled delivery. These never become invented figures or
  "nothing happened" claims.

The server starts a repeatable-read snapshot **after** staff authorization's audit
transaction and sets Cache-Control: no-store. A successful read is audited under
`shift_brief`; refusals use existing staff authorization. No model call, new
dependency, migration or inferred shift schedule.

The collapsed phone view shows net sales/order count/discounts, the newest price
rise, sold-out summary, and missing inputs. Basis & details expands recorded
precision, additional rows, assumptions and generation time. Figures remain exact
server strings. The browser test verifies the collapsed card's bottom stays within
a 390 × 844 viewport, without horizontal overflow; larger fonts, many currencies
or translated/long content may need scrolling. No universal one-screen claim.

![Synthetic phone brief](SCRUM-68-phone.png)

The preview uses synthetic API responses. PostgreSQL tests separately verify exact
record calculations, fixed previous-business-day boundaries, tenant separation,
report permission, price-rise count/limit and snapshot isolation.

Remaining AC1 work: connect demand/prep and shift/problem/action producers, define
the actual shift schedule and delivery mechanism, and verify arrival before shift
start. No fake forecast, invented service problems or external messaging is added.
Future finding evidence should align with SCRUM-72 (#53), which remains a separate
PR; this branch starts from main and does not import its unmerged implementation.
This PR alone must not mark SCRUM-68 Done.

Validation on 25 Nov 2026: 398 backend tests passed against fresh PostgreSQL 18
(none skipped), 144 frontend tests and 31 root process checks passed. Ruff,
frontend lint/format, generated API consistency, production build and whitespace
checks passed. One installed Edge browser test verifies the 390 × 844 collapsed
view and empty-section behavior with synthetic API responses; the screenshot was
inspected. The full existing browser suite, Docker/outage and physical-device
checks were not run. Local Node 25.9 differs from declared Node 24; CI remains
separate evidence. PR #53 touches shared route registration/contract files, so
whichever merges second must reconcile those additive changes.

Audit follow-up: a late brief response could restore the old account's figures
after a session change and a permission refusal. A regression reproduced this
failure. Session changes now abort the request immediately, before React batches
the render, and failed requests clear the brief. All 144 frontend tests pass.
