# SCRUM-21 — committed station dispatch

Owner: Sleiman Koumaira (`koumaira`). Theana explicitly requested this work.

Uses ADR-0001's single-process WebSocket notification contract with authenticated
restaurant/station rooms, exact Origin checks, bounded queues and live access
revocation. Orders publish after commit; idempotent replays do not publish again.
REST is authoritative and notification failure never rolls back a saved order.

This PR supplies dispatch transport and its API tests. The station display is
the separate SCRUM-36 PR; one-touch actions are the separate SCRUM-37 PR. Merge
SCRUM-48, SCRUM-21, SCRUM-36, then SCRUM-37. Each PR targets main under repository
policy; compare against the preceding branch to review only its own changes.

Acceptance needs the combined display: API timing is checked below three seconds
locally; browser timing is verified on the display branch. Neither proves a
restaurant network SLA. No offline dispatch or multiple backend workers.
