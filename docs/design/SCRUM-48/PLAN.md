# SCRUM-48: permissions implementation and acceptance plan

Status: Proposed, implementation gated by [ADR-0002](../../architecture/ADR-0002-staff-access.md).
Owner: Theana Mansour. Jira: [SCRUM-48](https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-48).
This document does not add endpoints, tables, dependencies or UI to the application.

## Current evidence and scope

Main inspected: `0b11b89`, 2026-10-31. Only ADR-0001 is accepted. Live SCRUM-48
is In Progress, assigned to Theana, 5 points, no issue links/comments at inspection.
Open PRs #20/#21 concern recipes/allergens; neither implements staff access.
The local SCRUM-20 commit and stash are unrelated and must remain untouched.

| Existing surface | Current file | Proposed access after approval |
|---|---|---|
| GET menu | backend/app/routers/menu.py | Public menu only; no staff data |
| POST orders | backend/app/routers/orders.py | Existing no-account guest flow kept explicitly separate from staff identity; no sensitive fields accepted |
| GET order by ID | backend/app/routers/orders.py | Staff `orders.read`; guest access only through an order-specific receipt credential, never UUID knowledge alone |
| GET stations / station queue | backend/app/routers/kitchen.py | Active membership, `kitchen.read`; station access scoped server-side |
| PATCH line status | backend/app/routers/kitchen.py | `kitchen.update`, restaurant and station checks before mutation |
| GET / and /health | backend/app/main.py | Public minimal health response |
| Discount / void / refund / price edit / reports | No routes on main | Permission keys and future enforcement contract; no fabricated endpoint or business action |

Guest receipt authorization is a cross-component contract dependency: agree with
Ahmad before changing GET order or its frontend consumer. Initial guest submission
still returns its own receipt; later re-read must require an order-scoped credential.
Do not implement broad public station/order reads as a workaround for smoke tests.
Guest abuse controls and table-link policy require a separate agreed contract;
table labels and restaurant UUIDs are not authentication. No real pilot until that
boundary is resolved and tested. Missing business actions prevent claiming full AC1.

## Proposed permissions and roles

Permissions are fixed server-known action keys; owner-editable grants assign them
to restaurant roles. Never trust a client-supplied role/permission list.

| Action key | Owner | Manager | Waiter | Cashier | Kitchen |
|---|---|---|---|---|---|
| discounts.apply | Yes | No | No | No | No |
| orders.void | Yes | No | No | No | No |
| payments.refund | Yes | No | No | No | No |
| menu.prices.update | Yes | No | No | No | No |
| reports.read | Yes | No | No | No | No |
| orders.read / orders.create | Yes | Yes | Yes | Yes | No |
| kitchen.read / kitchen.update | Yes | Yes | No | No | Yes |

All defaults are proposals, NOT stakeholder-approved authority. Owner may grant
known sensitive keys to non-owner roles after reviewing the consequences. The
owner-only ability to manage staff/grants is not a grantable checkbox. New keys
deny by default until explicitly assigned. No wildcard grants or arbitrary key creation.

## Proposed schema (no migration yet)

- `staff_users`: UUID, normalized login unique, password hash, active flag,
  created/updated timestamps; global identity, no restaurant data in profile.
- `staff_memberships`: restaurant_id, user_id, role_id, active flag, is_owner;
  unique restaurant/user; direct restaurant FK; composite role FK for same tenant.
- `staff_roles`: UUID, restaurant_id, name, version; unique restaurant/name and
  restaurant/id. Shared role edits affect every member, shown explicitly in UI.
- `staff_role_permissions`: restaurant_id, role_id, permission_key; composite
  tenant FK, unique role/key, server-known key validation at API and DB level.
- `staff_sessions`: user_id, token digest unique, timestamps, revocation; never
  store raw token. Session identity does not imply membership in every restaurant.
- `staff_access_events`: UUID, restaurant_id, actor_user_id nullable for failed
  login, action_key, target_kind/id when safely known, outcome/reason_code,
  UTC timestamp, request correlation ID. Tenant and actor references preserve
  history; disable identities rather than deleting audit-linked rows.

Lock restaurant ownership consistently when changing owner flags/active status;
reject last-owner removal. Use version/If-Match on grant edits to avoid lost updates.
No schema changes on a teammate's recipe branch or rewriting applied migrations.

## Proposed API for Ahmad's contract review

All paths under `/api/v1`; reuse `ErrorResponse` from backend/app/errors.py.
These are draft shapes, NOT an addition to the committed OpenAPI snapshot.

| Method and path | Contract sketch and authorization |
|---|---|
| POST /staff/session | login/password JSON; exact Origin + JSON checks; generic 401 invalid_credentials, 429 throttled; issue session and CSRF token, no role authority in input |
| GET /staff/session | identity and accessible restaurant memberships; session CSRF token; Cache-Control: no-store; 401 authentication_required |
| DELETE /staff/session | revoke session, expire cookie; session + CSRF; 204 on logout |
| GET /restaurants/{id}/staff/access | caller's effective keys and role; active membership; never return credentials |
| GET /restaurants/{id}/staff/roles | owner only; role IDs, grant keys, version and affected member count |
| PUT /restaurants/{id}/staff/roles/{role_id}/permissions | owner only + CSRF + If-Match; body exact known key list; atomic replacement; 409 stale version; audit safe before/after |
| PATCH /restaurants/{id}/staff/memberships/{membership_id} | owner only + CSRF; role_id/active; owner ownership changes use separately reviewed flow |
| GET /restaurants/{id}/staff/access-events | owner only; paginated safe event fields; no unrestricted query/body dumps |

Staff enrollment/bootstrap and account recovery are local operator flows in this
proposal, not a public signup API. Every membership role lookup is tenant-bound.
Unknown tenant membership returns a generic 404; known member without permission
gets 403 permission_denied. No response reveals another restaurant's object.
Expired/revoked sessions return 401; invalid CSRF returns 403 csrf_failed.

Authorization flow: authenticate -> active membership -> resolve scoped target ->
required action permission -> business transaction. Unauthenticated attempts to
protected routes are safely recorded where a valid tenant can be resolved without
disclosing it; record only a generic security event otherwise. Unauthorized foreign
target attempts use the caller's validated tenant event, no foreign object details.
Commit denial events outside the business transaction before returning failure;
if that commit fails, fail closed with generic 503 audit_unavailable.

## UI behavior (current visual identity, no redesign)

1. Staff sign-in: generic login errors; no account enumeration or auto-replay of
   the pending sensitive action after sign-in. Guest menu remains separate.
2. Settings -> Staff access (owner only): role selector, affected member count,
   five sensitive permission checkboxes, Save/Cancel; unsaved edits stay local.
   Explain that changing a role affects all its members. Save needs backend owner
   authorization; disable while saving and show 409 reload/review when stale.
3. Staff list: active status and role; no password/hash visibility. Owner management
   cannot be accomplished by editing a normal role's permission checkboxes.
4. Permission denied: keep the user's draft, show 'You do not have permission for
   this action. Ask an authorized colleague.' Do not pretend an approval request
   was sent. Hidden/disabled buttons supplement backend checks, never replace them.
5. Access events: owner-only table of time, actor, action and outcome, paginated.
   No employee ranking. New guest/receipt flow requires an agreed UX with Ahmad.

## Implementation sequence after acceptance

1. Record explicit team approval in ADR-0002; verify current main and PR overlap.
2. Select and pin the maintained password-hash package after compatibility review;
   add identities/session/schema migration, synthetic bootstrap and lifecycle tests.
3. Add tenant-aware permission dependency and separate denial-audit persistence.
4. Implement owner grant administration with concurrency/last-owner protections.
5. Add agreed staff/guest route separation and contract error responses; regenerate
   OpenAPI with backend/app/contract_export.py and frontend api:types together.
6. Add minimal UI in current design and update smoke/e2e clients with explicit
   synthetic staff credentials. Never weaken checks to keep old tests passing.
7. Each future sensitive feature registers its action key and tests real business
   denial and allowance before it ships. Do not mark those integrations complete now.
8. Obtain independent review and green CI; no author self-approval or merge.

## Required verification and acceptance accounting

| Test | Expected evidence |
|---|---|
| Each known sensitive key, role grants changed | Allowed role succeeds, denied role gets 403, business state unchanged on denial |
| Future feature absent | Clearly listed as not integrated; a dummy success endpoint is not evidence |
| Revoked/expired/inactive session or membership | Next protected request denied, including old browser tab |
| Role header/body spoofing and unknown key | No privilege gained; bad grant rejected |
| Foreign restaurant/role/member/target IDs | No data disclosure or foreign mutation; tenant constraints reject invalid links |
| Denied business transaction rolls back | Separate denial event remains committed |
| Audit DB write failure | Action not executed; 503 and operational failure recorded without secrets |
| CSRF/Origin invalid, login cross-origin | Cookie-authenticated mutation/login refused |
| Logout/session rotation/recovery | Old credential cannot authorize requests |
| Concurrent grant edits / owner removal | Stale write rejected; at least one active owner remains |
| Guest receipt vs staff access | Own receipt works under agreed credential; no arbitrary order/kitchen reads |
| Frontend denied or expired response | Draft retained; no silent re-submission or false success |

Run root governance, backend format/lint/pytest with PostgreSQL, frontend api:check,
format/lint/unit/build, Compose smoke and browser e2e after implementation. For this
docs-only PR run governance, metadata/link checks and git diff --check; application
tests have not validated auth. Do not alter the existing Docker port override or
stop unrelated services on host port 8000; use isolated Compose project/test DB.

AC1: designed, not implemented; owner grants and future sensitive endpoints remain.
AC2: designed, not implemented; persistence/refusal need integration tests.
Jira stays In Progress while the team reviews this proposal; no Done claim.
