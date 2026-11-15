# SCRUM-48: permissions implementation and runbook

Owner: Theana Mansour. [Jira SCRUM-48](https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-48).
Decision: [ADR-0002](../../architecture/ADR-0002-staff-access.md), accepted by the
full team as confirmed by Theana on 2026-10-31. Independent implementation review
and merge remain pending.

## Delivered scope

Staff login/logout/session restore/password change; operator owner bootstrap and
password recovery; per-restaurant roles and memberships; versioned owner grant
updates; staff enrollment, role reassignment and disabling; durable refusal and
success events; owner audit list; protected kitchen and order lookup; protected
price changes preserving history; protected order-count report. The frontend
Staff access navigation opens sign-in, grants, enrollment, membership controls,
access events and permitted business tools. Existing guest ordering is retained.

| Sensitive permission | Default for non-owner roles | Backend integration |
|---|---|---|
| discounts.apply | Deny | Reusable require key; discount workflow not yet present |
| orders.void | Deny | Reusable require key; void workflow not yet present |
| payments.refund | Deny | Reusable require key; payment/refund workflow not yet present |
| menu.prices.update | Deny | PUT menu-items/{item_id}/price |
| reports.read | Deny | GET reports/order-count |

Owner can configure all five keys. Manager gets orders/kitchen access, Waiter and
Cashier get order access, Kitchen gets kitchen access. Owner is not an editable
role and cannot be granted by supplying an owner field. Staff access discovery is
available to any active member even when all business permissions are revoked.

This completes the permission-management slice, not discount/void/payment features.
When those tickets add business actions, attach the exact permission dependency
and audit successful mutations in the same transaction. Never create a route that
returns simulated financial success just to demonstrate authorization.

## Local setup

From a checkout containing this branch, migrate and seed using the existing
Compose workflow. Then run the operator command in the backend container:

```powershell
docker compose run --rm backend alembic upgrade head
docker compose run --rm backend python -m scripts.seed
docker compose run --rm backend python -m scripts.staff --restaurant c8fc168c-b516-5055-8a32-7ab06d0332f6 --login your.owner
```

The command prompts for a new password (12-128 characters). There is no default
owner/password and bootstrap refuses replacement. Open `/#/staff`, sign in, assign
only needed grants and create staff accounts. Staff can change their password;
all their sessions are then revoked and they sign in again. An operator can recover
an existing account locally using the same command with `--reset-password`.
Automated isolated tests may pass STAFF_BOOTSTRAP_PASSWORD via environment; never
commit it or put passwords in command arguments/logs. Synthetic local HTTP uses
APP_ENV=development. Production requires HTTPS, non-development APP_ENV and an
explicit comma-separated STAFF_ALLOWED_ORIGINS list. Do not enable permissive CORS.

A guest re-fetches only its receipt using its original secret creation UUID in
`Order-Receipt-Key`; staff lookup requires a session and orders.read. Neither
order UUID knowledge nor a table label authorizes staff access. Public order
creation still requires a fresh unpredictable Idempotency-Key for every attempt.

## Validation

- tests/test_staff_access.py exercises real cookies, expiry, CSRF, allowed origins,
  login throttling, password hashing, owner rules, stale versions, immediate grants,
  immediate membership disabling, tenant refusals, durable denied events, protected
  price/report endpoints and guest receipt isolation against migrated PostgreSQL.
- Existing schema tests compare Alembic migrations with model metadata and test
  migration reversal. Existing ordering/schema adapter tests explicitly inject an
  authorized principal to isolate their domain checks; staff-access tests do not.
- OpenAPI is exported from FastAPI and frontend types generated from that snapshot.
- Browser test still places a guest order, then authenticates a separate kitchen
  request client with an ephemeral owner. CI generates/masks that test password.

Run the repository's backend, frontend, root governance and browser checks listed
in [README.md](../../../README.md#verify-changes). Database tests must use an isolated *_test database. Record actual
results in the PR. Do not mark financial workflows complete or merge this author PR.

## Review and operations

Review session lifecycle/CSRF and denial persistence, role/tenant constraints,
protected route dependencies, guest receipt contract and UI failure states.
Anonymous/foreign-tenant audit entries have no restaurant and require operator
inspection. Owners see their restaurant's latest 50 events. RLS, retention and
public guest anti-abuse controls remain explicit pre-pilot decisions in the ADR.
Permission conflicts return 409; refresh access before retrying. Failed sensitive
requests are not automatically replayed after sign-in. An offline browser cannot
authorize or commit sensitive actions.

Migration 0048 branches from 0001; 0048_merge_recipes joins it with the merged
recipe head 0003 without editing applied migrations. Rollback app routes/UI before
any schema rollback; live audit data
must follow a reviewed retention/export policy. The unrelated SCRUM-20 branch and
stash remain untouched.
