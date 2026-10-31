# Kitchen workflow: SCRUM-21, SCRUM-36 and SCRUM-37

Owner in Jira: Sleiman Koumaira. Implementation requested explicitly by Theana
Mansour in chat on 2026-10-31. This authorizes work on these tickets without
reassigning them or changing Sleiman's branches. The implementation is split into SCRUM-21 dispatch, SCRUM-36 display and
SCRUM-37 actions. Merge SCRUM-48 first, then those branches in that order.
Each PR targets main; review against its preceding dependency branch.

## Choices and behavior

- Use the WebSocket event contract and one-process broadcaster already selected
  in ADR-0001. No new service, dependency or architecture choice is introduced.
  PostgreSQL/REST remain authoritative. Multi-worker broadcasting is not enabled.
- A cook signs in through Staff access and selects a station. Only that station's
  ticket lines appear; notes and allergen snapshots stay visible. The current
  contract orders tickets oldest first, not by an invented course deadline.
- A successfully committed new order emits one ticket.created event per affected
  station. Idempotent order replay emits no second creation event. Notifications
  never precede a commit or turn a notification failure into an order failure.
- The browser reloads REST on socket open/reconnect and after each notification.
  One-second REST reconciliation also handles dropped events, temporary gaps or a
  proxy that blocks WebSockets. Failed refresh pauses actions and labels the data
  unsynchronized. Offline actions are not queued or silently retried.
- WebSocket handshake checks exact Origin, the HttpOnly staff session, live
  restaurant membership, kitchen.read and station ownership. Permissions/expiry
  are checked again each second; access loss closes the socket. Session tokens
  are never put into WebSocket URLs. Slow-client queues are bounded at 100 notifications and rooms are cleaned up
  on disconnect; REST reconciliation recovers any dropped notice.
- One tap advances queued -> preparing -> ready -> served. There is no confirmation
  dialog. A pending action is disabled until resolved; view-only accounts cannot
  tap. Existing server transition validation, row locking and timestamp history
  remain authoritative; repeating the same target creates no new history entry.
- The status route preserves its authorization transaction across the domain
  service's savepoint and commits before publishing. This fixes the transaction
  conflict exposed when the previous public adapter gained a permission check.

## Acceptance coverage

| Ticket | Implementation | Verification |
|---|---|---|
| SCRUM-21 | Post-commit station push and automatic REST reload | PostgreSQL WebSocket test and timed browser order-to-visible-ticket test assert under 3 seconds locally |
| SCRUM-36 | Selected-station queue, oldest first, prominent names, notes and allergens | Mixed-station backend/browser tests; switching test hides the previous station immediately |
| SCRUM-36 AC3 | Primary controls at least 12 CSS mm, 64 px status buttons, 28 px item names, optional fullscreen | Browser checks reference CSS target dimensions; physical device measurement and two-metre legibility require a real screen/user check |
| SCRUM-37 | One-tap advance, no modal, saved timestamp, duplicate-tap protection | Real authenticated PATCH + database history tests, browser action sequence and UI pending/offline tests |

A local under-three-second result is evidence for this setup, not a restaurant
network SLA or proof of physical two-metre readability. Scheduled due times,
station-specific staff assignments and full offline dispatch remain separate
features. Kitchen.read currently permits choosing stations within the restaurant;
selection isolates the displayed queue and the server rejects cross-tenant stations.

## Run and review

Use the existing Compose migrate/seed workflow and SCRUM-48 owner bootstrap.
Grant kitchen.read and kitchen.update to a synthetic Kitchen account as needed;
open /#/kitchen and select a station. Keep the backend at one worker under this
ADR. Vite proxies /ws with WebSocket support as well as the existing /api proxy.

Run all checks in AGENTS.md. The browser suite now includes kitchen.e2e.ts: it
signs in, selects Cold mezze, submits a mixed-station guest order, measures dispatch,
checks target dimensions/notes/allergens, recovers from offline, advances the cold
line to served and confirms the grill line remains queued. Its JSON attachment
records measured milliseconds; its laptop screenshot is a test artifact. CI runs
each browser test twice against the disposable Compose stack.

Before merging, independently review authentication/revocation, post-commit event
publication and the transaction fix. Keep Jira ownership and status truthful; do
not mark these tickets Done before the required review and merge. Validate 12 mm
physical controls and two-metre name readability on the intended kitchen display.

## Verification on 2026-10-31

- Backend: 148 tests passed against isolated PostgreSQL 18.6 kitchen_test;
  ruff format/check passed.
- Frontend: 18 unit tests passed; generated API check, formatting, lint and build
  passed. Local Node 25.9.0 emits engine warnings; CI uses declared Node 24.22.0.
- Browser: all six runs passed in Chrome (three tests repeated twice), including
  dispatch measurements of see the latest browser dispatch.json artifacts. Primary status target: 514 x 64 CSS px.
- Root governance: 29 tests passed; git diff --check passed.
- Initial browser station-selector locator was corrected. Repeated local sign-ins
  later reached the intended throttle; only scrum_split_preview's synthetic login
  counters were reset before the final passing suite. No production bypass added.
- Physical target measurement and two-metre readability are not tested by software.
