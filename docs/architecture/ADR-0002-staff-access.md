# ADR-0002: Staff identity, sessions and restaurant permissions

Status: Accepted by the full team, as confirmed by Theana Mansour in chat on 2026-10-31. Independent implementation review remains pending.
Decision owner: Theana Mansour
Jira: [SCRUM-48](https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-48)
Reviewers: Sidra Smadi (schema), Ahmad Karnib (contract/frontend), Sleiman Koumaira (integration)

## Authorization and context

Theana authorized choosing and implementing the design in chat on 2026-10-31:
"lets make the decision me and you ... we implement it fully". This overrides
the previous wait for a team decision for this feature branch. It does not
represent the other reviewers' approval or authorize merging. Theana subsequently
confirmed on 2026-10-31 that the full team approved the design ("we all approved").
This records her confirmation; individual approval times were not provided.
Later team changes will revise this ADR and implementation.

SCRUM-48 requires owner-configurable permission keys for discounts, voids,
refunds, price changes and reports. Unauthorized attempts must be refused or
escalated and recorded. We choose refusal; manager escalation is a future UX.
Main at 0b11b89 had no staff identity or authorization. Guests must continue
ordering without an account.

## Options and decision

| Option | Benefit | Cost | Decision |
|---|---|---|---|
| Opaque server-side sessions in PostgreSQL, HttpOnly cookie | Immediate revocation and live grants; fits the same-origin PWA | Database lookup and explicit CSRF controls | Chosen |
| Short-lived bearer tokens plus refresh/revocation | Useful for third-party API clients | More refresh/key management; embedded roles become stale; immediate revocation still needs state | Rejected for this browser-only slice |
| Development-only injected principal | Simple isolated tests | Cannot establish real identity or protect production requests | Tests only |
| Defer access controls | No auth implementation work | Existing staff operations stay public | Rejected |

We chose sessions because PostgreSQL and a same-origin proxy already exist, no
paid identity service is needed, and disabling accounts or changing grants must
affect the next request. No numerical option scoring or performance benchmark is
claimed.

## Implemented controls

- Argon2id passwords through pinned argon2-cffi 25.1.0, 19 MiB memory, two passes,
  one lane. Generic login failures and serialized PostgreSQL counters permit ten
  failed login attempts per account in fifteen minutes. Success clears that
  account's counter; successful logins never consume the failure budget.
  There is no host/IP bucket: the same-origin proxy does not establish a trusted
  client address. This avoids locking the whole restaurant behind one proxy.
  A targeted account can still be refused for the bounded fifteen-minute window;
  this is not prevention of targeted account-lockout denial of service.
  Password changes allow five failed current-password checks per user in fifteen
  minutes across sessions, clear on success and revoke all sessions on change.
  Hashes and secrets are never returned by administration APIs.
- Random 256-bit opaque session token; only SHA-256 digest stored. Login rotates
  the presented session. Twelve-hour absolute and thirty-minute idle expiry.
  Password changes/recovery revoke all sessions for the user; logout deletes the
  current session. There is no JWT or browser local-storage staff credential.
- Production cookie `__Host-mezan_session`, Secure, HttpOnly, SameSite=Lax,
  Path=/, no Domain. Explicit APP_ENV=development uses `mezan_dev_session` for
  local HTTP. Deployments must set APP_ENV and STAFF_ALLOWED_ORIGINS explicitly.
- Session-bound synchronizer CSRF token and exact allowed Origin on mutations;
  login requires an allowed Origin. CSRF value is kept in memory in the frontend.
- Restaurant membership and grants are resolved on each request. Owners have all
  known permissions; unknown keys deny. Ownership is separate from role grants.
  Only owners administer roles/accounts. API membership changes cannot change or
  disable owners. Bootstrap refuses an existing owner or elevation of an existing
  login. Operator password recovery does not change ownership.
- Manager, Waiter, Cashier and Kitchen roles start with operational grants and no
  sensitive grants. Owners edit permission lists using versioned updates; stale
  updates fail with 409. Mutation checks and administration serialize on the same
  restaurant row before reading grants, avoiding stale in-flight write authority.
- Denied authorization, presented invalid/expired sessions, credential and CSRF attempts
  persist through a separate transaction after rollback. If persistence fails,
  return generic 503 and refuse. Successful grant/account/price/report operations
  record their event in the business transaction. Events contain safe action/ID
  metadata, never passwords, tokens, request bodies or raw IPs. Counter keys
  are hashed. Cookie-less authentication probes return 401 without a database
  audit write, so public probes do not create an audit row each time.
  Anonymous/foreign-tenant events are operator-visible, not exposed
  to an unrelated restaurant owner.
- Guest menu and order creation stay public and accept no sensitive financial
  authority. Reading an order requires staff orders.read or that order's original
  unpredictable Idempotency-Key in the Order-Receipt-Key header. IDs alone grant
  nothing. Keys must never appear in URLs or logs. Kitchen reads/updates require
  kitchen.read/kitchen.update. No station/customer data is public for tests.
- Price changes preserve price history; order prices remain snapshots. Reports
  provide a factual order count. Discount/void/refund permission keys are fully
  configurable, but their business workflows do not exist on main and are not
  fabricated by this ticket. Future routes must depend on require(exact_key)
  before mutation and use the same transactional success audit pattern.

## Tenant boundary and limitations

Theana's decision accepts application-enforced tenant filtering and composite
restaurant/role foreign keys for this synthetic implementation. RLS is not
implemented. Review RLS, table-link/guest abuse controls, audit retention and
operational password handling before a real multi-restaurant pilot. This is an
explicit boundary, not a claim of database-policy isolation.

Events are append-only through application routes; this is not protection against
a privileged database administrator. No tamper-proof log is claimed. Login limits
and expired sessions currently require operator housekeeping; add retention jobs
when deployment operations are designed. No sensitive offline actions are enabled.
The owner UI refreshes grants manually; backend authority always uses current data.

Migration 0048 follows 0001 without editing it. Recipe PRs #20/#21 are now merged.
Migration 0048_merge_recipes joins heads 0048 and 0003, preserving both applied
histories and giving `alembic upgrade head` a single target. Never downgrade live
audit records without a retention/export decision.

## Evidence and review

[Implementation and runbook](../design/SCRUM-48/PLAN.md) describes setup and tests.
Security references used in design:
[OWASP authorization](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html),
[sessions](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html),
[CSRF](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html),
[password storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html).
Passing tests do not replace independent security review. No deployment, paid
service, repository-policy change or completed financial workflow
is claimed.

Revisit when adding third-party clients, offline staff actions, financial
settlement workflows, multiple restaurant deployments or different session needs.
