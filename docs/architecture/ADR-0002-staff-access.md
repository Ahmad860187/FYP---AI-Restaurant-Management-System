# ADR-0002: Staff identity, sessions and restaurant permissions

Status: Proposed (not accepted; no runtime implementation in this PR)
Date: 2026-10-31
Decision owner: Theana Mansour (proposal; team to confirm)
Jira: [SCRUM-48](https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-48)
Reviewers: Sidra Smadi (schema/architecture), Ahmad Karnib (contract/frontend), Sleiman Koumaira (integration)

## Context and user need

SCRUM-48 requires owner-configurable permissions for discounts, voids, refunds,
price changes and reports (AC1). Unauthorized attempts must be refused or
escalated and recorded (AC2). Refusal is the proposed first implementation;
manager escalation is not necessary to meet the ticket's alternative wording.

Inspection of main at `0b11b89`: no staff identity, session or authorization
dependency exists. The six restaurant HTTP routes are unauthenticated. Discounts,
voids, refunds, price editing and reports have no endpoints yet. This proposal
does not claim these future workflows exist or that SCRUM-48 is complete.
ADR-0001 and DECISION_PROTOCOL require a team decision before implementing auth.
Detailed contract, matrix and acceptance coverage: [implementation plan](../design/SCRUM-48/PLAN.md).

## Decision criteria

Hard requirements: backend-enforced default denial; restaurant-bound identity;
owner-controlled grants; denied-attempt persistence; immediate access revocation;
no paid identity service; no staff token in browser local storage; preserve a
separate no-account guest path; testable with synthetic identities.

Proposed preference weights, for team review BEFORE numerical scoring:
maintainability/delivery 35, revocation and policy freshness 25, browser/security
fit 25, operational cost 15. No weighted scores or benchmark results are claimed.
Unknowns: owner bootstrap/recovery, idle session duration on kitchen screens,
guest order authorization, report sensitivity and audit retention requirements.

## Options considered

| Option | Benefits | Costs and failure modes |
|---|---|---|
| A: opaque server-side sessions in PostgreSQL, HttpOnly cookie | Logout/revocation without waiting for token expiry; live role lookup; same-origin PWA fits existing proxy | DB lookup; cookie requests need CSRF protection; must handle session expiry during service |
| B: signed short-lived bearer access tokens plus server-side refresh/revocation | Fits third-party clients and OAuth scopes | Token expiry/refresh/key management; embedded roles become stale; immediate revocation still needs server state; browser storage must be designed |
| Simpler baseline: development-only injected principal | Useful for isolated authorization tests, no login dependencies | Not trustworthy identity; cannot satisfy live AC1/AC2; must never enable on public routes or call it authentication |
| Defer | No speculative schema or dependencies | Existing staff operations remain unprotected; no real restaurant deployment |

## Evidence and experiments

Official sources read 2026-10-31; these inform a proposal, not team approval:

- [FastAPI scopes](https://fastapi.tiangolo.com/advanced/security/oauth2-scopes/):
  centralized dependency checks can enforce required permissions. OAuth2 scopes
  are an alternative; choosing action names does not require choosing JWT.
- [OWASP authorization](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html):
  least privilege, default denial, per-request checks, safe failure and testing.
- [OWASP sessions](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html):
  cookie attributes and lifecycle controls. HttpOnly does not eliminate CSRF.
- [OWASP CSRF](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html):
  explicit CSRF defenses for cookie-authenticated mutations.
- [OWASP password storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html):
  salted adaptive hashing; Argon2id recommended, parameters require measurement.

No auth proof of concept, performance benchmark, dependency installation or
security validation has been performed. Existing tests cannot validate this design.

## Recommendation

Recommend A with medium confidence: one browser PWA and PostgreSQL already exist;
immediate logout, disabled membership and permission changes should take effect
on the next request. Propose Argon2id through a maintained library after checking
compatibility and pinning its version; never implement password hashing ourselves.

Proposed controls to approve as one coherent design:

1. Generate a random opaque session token (at least 256 bits); store only its
   digest, user ID, creation/last-use/expiry/revocation timestamps. Rotate at login.
2. Production cookie `__Host-mezan_session`: Secure, HttpOnly, SameSite=Lax,
   Path=/, no Domain. Explicit loopback-only HTTP development configuration uses
   a different cookie name; no silent production downgrade.
3. Synchronizer CSRF token bound to the session plus exact Origin validation on
   cookie-authenticated mutations. Protect login against login-CSRF with exact
   Origin checks and JSON-only requests. CORS is not authorization.
4. Proposed absolute expiry 12 hours, idle expiry 30 minutes; team must confirm
   usability. Login throttling, generic credential errors and audited logout.
   No public staff signup; bootstrap via a one-time local operator command with
   interactive secret entry, no committed/default password. Recovery stays local
   and revokes existing sessions; validate usability before a real pilot.
5. Resolve membership and grants on each request. Client role names, table
   labels, hidden controls or restaurant IDs never establish authority.
6. Only the owner membership administers permission grants or staff membership.
   No owner wildcard over unknown future permission names. Owners get all known
   operational permissions; owner status is separate and cannot be granted by
   an ordinary role update. Other roles start with no sensitive grants.
7. Refuse unauthorized actions with the existing error envelope; record an event
   before responding. Denial events commit through a separate short transaction
   so rolling back the failed business action does not erase the record.
8. If audit persistence fails, deny the action and return a generic 503; emit an
   operational error without request secrets. Do not claim the attempt was saved.

## Security, privacy and product consequences

All new restaurant-owned tables need direct restaurant FKs and composite tenant
FKs. ADR-0001's login trigger also requires an explicit RLS decision: propose
application-enforced tenant filtering with composite FKs for the synthetic first
slice, with cross-tenant tests; require RLS review before a multi-restaurant pilot.
The team must explicitly accept this boundary, not silently defer the trigger.
Permission edits and membership changes require the same owner-row lock;
the last active owner cannot be removed or disabled, including concurrent edits.
Do not record passwords, tokens, request bodies, customer details or raw IPs in
permission events. Role-change events record safe before/after permission keys.
Append-only application access is proposed; hash-chain tamper evidence is NOT
promised. Retention/export need an agreed policy before a real pilot.

No authenticated staff action may be retried automatically after login without
reviewing whether it already succeeded. Sensitive offline actions are refused.
Public guest menu/order routes need their own bounded policy; existing arbitrary
order-ID reads must not remain public merely to preserve a demo. Staff and guest
credentials cannot be interchangeable. See the route boundary in the plan.

Schema must coexist with the recipe PRs: do not edit migration 0001 or reserve
an already-used migration revision. Choose the next revision after refreshing
main at implementation time. Rollback requires reverting route/UI integration
before removing the new tables; never remove live audit data without policy.
No deployments, paid services, repository policy changes or real data are authorized.

## Human approval

Not approved. A draft PR or passing CI does not accept this ADR.
The team must explicitly confirm: option A vs B; membership/owner rules and default
grants; refusal without escalation; session durations/bootstrap; guest-route
boundary and initial tenant/RLS controls. Sidra reviews schema, Ahmad reviews the API/guest migration, Sleiman
reviews integration evidence. Record the decision, participants and date here
before runtime work starts. Reviewer suggestions remain proposals until recorded.

## Revisit triggers

External API clients or SSO; more than one backend deployment/origin; owner
recovery not workable for a pilot; session lookup performance measured as a
bottleneck; privileged offline operation; new report or regulatory requirements.
