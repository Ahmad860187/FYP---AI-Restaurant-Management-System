# ADR-0001: Application architecture and technology stack

Status: Accepted
Date: 2026-10-16 (accepted 2026-10-18 after team review)
Decision owner: Sidra Smadi
Jira: SCRUM-126 (https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-126)
Reviewers: Ahmad Karnib, Sleiman Koumaira, Theana Mansour (all have GitHub write access as of 2026-10-17)

> Accepted for the initial implementation: Option A (React/TypeScript PWA, FastAPI, SQLAlchemy/Alembic and PostgreSQL). H6b remains a known unmet requirement and is explicitly deferred to a future ADR on an in-restaurant server and synchronization model.

## Context and user need

Sprint 1 (goal: "Establish a runnable, testable foundation for the real system and prove a minimal menu-to-order path") cannot start SCRUM-127 (skeleton), SCRUM-129 (API contract), SCRUM-130 (backend), SCRUM-131 (frontend) or SCRUM-132 (end-to-end) until the stack is chosen.

SCRUM-126 acceptance criteria:
- The chosen technologies and versions are documented. → [Proposed versions](#proposed-versions)
- A simple component/data-flow diagram is available. → [Component and data flow](#component-and-data-flow)
- The repository structure and local environments are agreed. → [Repository structure](#repository-structure), [Local environment strategy](#local-environment-strategy) and [Human approval](#human-approval)
- The team has reviewed the decisions and unresolved risks are listed. → [Risks and unresolved questions](#risks-and-unresolved-questions) and [Human approval](#human-approval)

Sources: Jira SCRUM-126 to SCRUM-132 (read 2026-10-16; no comments on any of them), [AGENTS.md](https://github.com/Ahmad860187/FYP---AI-Restaurant-Management-System/blob/0da47fce86a08ca3f61c45df1bd25daa7e4665ac/AGENTS.md) (team rules at the time; the product constraints now live in [WORKFLOW.md](../collaboration/WORKFLOW.md#8-product-constraints)), [PROJECT_BRIEF.md](../PROJECT_BRIEF.md) and the decision owner's stated project requirements.

Product Vision and Market Analysis (September 2026), sections cited in Ahmad's [PR #2 review](https://github.com/Ahmad860187/FYP---AI-Restaurant-Management-System/pull/2#pullrequestreview-5559194834) of 2026-10-17. The ADR author has not independently re-read the report, so the page references are as given by that review:
- **Section 9.4, CF-10** (printed p.42 / PDF p.43): bounded offline scope covers order capture, kitchen dispatch, printing and cash payment. Globally dependent actions are refused. Reconciliation conflicts go to a named person.
- **US-001** (printed p.46 / PDF p.47): confirmed items reach the correct station within **3 seconds**; unavailable items cannot be added; a trained user enters and confirms four items in **under 45 seconds**.
- **US-019** (printed p.47 / PDF p.48): station-specific routing, legibility, and clear allergen/modifier display.
- **Section 12.7** (printed p.55 / PDF p.56): no automatic repricing, employee rankings, unconsented guest profiles or unapproved consequential actions.

These sections inform the architecture. The preliminary feature register does **not** automatically expand Sprint 1 scope. The "stakeholder prototype" named in SCRUM-126/129/131 is still unavailable (see Unknowns).

## Decision criteria

Criteria were proposed and approved by the decision owner **before** options were scored (DECISION_PROTOCOL.md steps 3–4).

### Hard requirements (pass/fail)

| # | Requirement | How it is checked | Source |
|---|---|---|---|
| H1 | Exact money handling for USD and LBP | Decimal types in database, backend and API; no binary floating point for money | AGENTS.md, brief |
| H2 | Per-restaurant data isolation is possible | Every restaurant-owned row can carry `restaurant_id`; database-enforced isolation (PostgreSQL row-level security) can be added later | AGENTS.md |
| H3 | Arabic/English with right-to-left layout | Frontend supports translation and RTL | Brief |
| H4 | Guests order without installing an app or creating an account | Runs in a mobile browser / installable PWA | AGENTS.md, brief |
| H5 | Kitchen screens update live | Server push (WebSocket or Server-Sent Events), no manual refresh | Decision owner, brief |
| H6a | **First slice (Sprint 1):** offline order capture | Orders can be captured without internet and are submitted later exactly once (queued, retried, de-duplicated); card authorization is never silently queued offline | Brief, CF-10 |
| H6b | **Full product (CF-10):** offline kitchen dispatch, printing and cash payment; globally dependent actions refused; conflicts routed to a named person | ADR names the mechanism and its limits | CF-10 (Section 9.4) |
| H7 | Python-friendly AI/analytics later | Python can be used in the backend or as a separate service | Decision owner |
| H8 | Zero paid services for now | Open source, runs locally; CI on a free tier | Decision owner, AGENTS.md |
| H9 | Reproducible setup | Clone → start from README → migrate from an empty database; no committed secrets | SCRUM-127, SCRUM-128 |

### Weighted preferences (score 1–5; weights total 100)

| Weight | Criterion | Rationale |
|---|---|---|
| 20 | Deliverability this semester (learning curve, documentation, built-in features, team experience) | Four students, one-week sprints; the largest practical risk |
| 20 | Data correctness (transactions, constraints, migration tooling) | Orders and money must not be wrong |
| 15 | Real-time and offline fit | Core to kitchen workflows and Lebanese connectivity |
| 10 | Ease of adding Python AI/analytics | Product differentiator, but later than Sprint 1 |
| 10 | Frontend/backend contract safety (typed API, generated client) | SCRUM-129 and SCRUM-131 depend on it |
| 10 | Security support (auth, roles, tenant isolation) | Guest, employee and financial data |
| 10 | Operational simplicity (fewer languages, services and moving parts) | Small team; fewer things to break |
| 5 | Ecosystem maturity and lock-in risk | All options are mainstream |

### Unknowns

- **Team skills.** Asked in Slack #all-fyp-resto on 2026-10-16; no answers are recorded here. Deliverability scores below assume equal familiarity. Every reviewer who has responded so far (see Human approval) supports Option A.
- **Stakeholder prototype.** Referenced by SCRUM-126/129/131 but not located; asked in Slack. It may contain UI or workflow constraints.
- **Whether the stack meets the kitchen timing targets.** US-001 sets 3 seconds to the correct station and under 45 seconds for four items. Nothing has been measured yet, so this ADR claims neither; a spike is recommended (see Evidence).
- **Whether an in-restaurant server is acceptable** (cost, hardware, setup) for offline kitchen dispatch (H6b).
- **Hosting.** Deferred (see Consequences).

## Options considered

All three options pass the hard gates only with the **same frontend approach**: a React + TypeScript PWA. H3 (RTL), H4 (no install) and H6 (offline capture) are frontend properties. Options B and C therefore differ mainly in the backend.

### Option A — React/TypeScript PWA + FastAPI + PostgreSQL (decision owner's proposal)

Frontend: React, TypeScript, Vite, vite-plugin-pwa, TanStack Query, i18next. Backend: Python FastAPI with Pydantic, SQLAlchemy 2 and Alembic. PostgreSQL. Tests: pytest, Vitest, Playwright. Docker Compose for local development, GitHub Actions for CI, an OpenAPI contract with a generated TypeScript client (openapi-typescript).

- **Benefits:** FastAPI produces an OpenAPI document from typed Pydantic models, so the frontend client can be generated rather than hand-written. Native WebSocket support (via Starlette). Python is already in place for later analytics and forecasting. SQLAlchemy and Alembic support PostgreSQL `NUMERIC`, check constraints, partial indexes and hand-written SQL (needed for row-level security later). Pydantic v2 serializes `Decimal` as a JSON string by default, which keeps money exact over the API.
- **Disadvantages:** Ships no admin screens, authentication or permissions; the team assembles these. Two languages (TypeScript and Python). SQLAlchemy 2 has a learning curve.
- **Operational cost:** zero locally. Three containers (frontend dev server, backend, PostgreSQL).
- **Failure modes:** inconsistent query patterns, e.g. a forgotten `restaurant_id` filter (mitigation: one shared query helper plus review; RLS later); async/sync database-session mix-ups; contract drift if the generated client is not regenerated in CI.

### Option B — React/TypeScript PWA + NestJS + Prisma + PostgreSQL

- **Benefits:** One language end to end; types can be shared directly. NestJS provides structure (modules, dependency injection) and WebSocket gateways. Prisma has a readable schema file and migrations, and supports `Decimal`.
- **Disadvantages:** Python AI/analytics would need a **second backend service** later, i.e. two backend languages after all. Prisma's schema language does not cover every PostgreSQL feature (check constraints and RLS policies need hand-edited SQL migrations). On 2026-10-16, npm's `latest` tag for the `prisma` CLI pointed to a release candidate (8.0.0-rc.23) while `@prisma/client` `latest` was 7.10.1, so versions need careful pinning. NestJS decorators and dependency injection are a lot of concepts for a short sprint.
- **Operational cost:** zero locally now; a separate Python service later adds a container, deployment and inter-service API.
- **Failure modes:** the Prisma client and migrations drift from raw-SQL constraints; RLS needs per-transaction session variables, which takes extra work with Prisma's connection handling.

### Option C (simpler baseline) — Django + Django REST Framework + PostgreSQL

The backend is Django with DRF. The frontend is still the React PWA (H4–H6). Django templates alone would not provide offline capture.

- **Benefits:** "Batteries included": built-in admin screens (useful immediately for menu and station management), authentication, permissions, ORM, `DecimalField`, `CheckConstraint` and migrations. Very mature and well documented. Python is in place for AI.
- **Disadvantages:** Live kitchen updates need **Django Channels** (an extra package, ASGI setup, and a channel layer such as Redis when running more than one process). OpenAPI generation needs an add-on (e.g. drf-spectacular). Django 6.1 requires Python ≥ 3.12, so contributors on older Python (the decision owner's machine has 3.11.9) must use Docker or upgrade.
- **Operational cost:** zero locally; possibly an extra Redis container once real-time runs on multiple processes.
- **Failure modes:** two API styles (DRF views and Channels consumers); Django's synchronous ORM inside async consumers needs care.

### Defer option

Delaying the decision is **not** recommended: every other Sprint 1 ticket is blocked on it, and all three options are reversible enough at this stage, with no production data or users yet.

## Evaluation

### Hard gates

| Gate | A | B | C |
|---|---|---|---|
| H1 money | Pass (NUMERIC + Decimal + string JSON) | Pass (Decimal) | Pass (DecimalField) |
| H2 isolation | Pass | Pass (RLS harder) | Pass |
| H3 RTL | Pass (React frontend) | Pass | Pass (React frontend) |
| H4 no install | Pass (PWA) | Pass | Pass |
| H5 live kitchen | Pass (native WebSocket) | Pass (gateways) | Pass (needs Channels) |
| H6a offline order capture (first slice) | Pass (PWA outbox + idempotency key) | Pass | Pass |
| H6b full CF-10 offline (kitchen dispatch, printing, cash) | **Deferred — not met** by the cloud-only design | **Deferred — not met** | **Deferred — not met** |
| H7 Python later | Pass | Pass (separate service) | Pass |
| H8 zero cost | Pass | Pass | Pass |
| H9 reproducible | Pass | Pass | Pass |

**Offline limitation (applies to every option).** A browser PWA can keep working without internet: it can show the cached menu and queue new orders in local storage (IndexedDB) for later sync. It **cannot deliver orders to a kitchen screen while the cloud backend is unreachable**, because the two devices only talk through the server. Kitchen dispatch during an outage needs a local server on the restaurant network, or another local channel such as a directly attached printer. That is a separate decision (see Revisit triggers). For Sprint 1, offline means **order capture with a queued, retried, de-duplicated submission**; offline kitchen dispatch is out of scope.

**H6b is a known gap, not a pass.** Product Vision CF-10 requires offline kitchen dispatch, printing and cash payment. No option meets this with a cloud-only deployment. The team accepted the stack **for the first slice (H6a)** and explicitly deferred H6b to a future ADR on an in-restaurant server and sync model (see Human approval). The deferral must not be read as the requirement being satisfied, and the product must not claim CF-10 offline support until that ADR is implemented.

### Weighted scores

Scores are the author's judgement from the documented features above, not from measured benchmarks. No prototype comparison was run.

| Criterion (weight) | A | B | C |
|---|---|---|---|
| Deliverability (20) | 3 | 3 | 4 |
| Data correctness (20) | 4 | 3 | 4 |
| Real-time and offline fit (15) | 4 | 4 | 3 |
| Python AI later (10) | 5 | 2 | 5 |
| Contract safety (10) | 5 | 4 | 3 |
| Security support (10) | 3 | 3 | 4 |
| Operational simplicity (10) | 3 | 4 | 3 |
| Maturity / lock-in (5) | 4 | 4 | 5 |
| **Weighted total (out of 500)** | **380** | **330** | **380** |

**A and C tie.** C wins on built-in admin, authentication and maturity. A wins on the generated API contract and simpler real-time. B scores lowest mainly because Python AI would need a second backend later.

**Sensitivity.** Team skills could change the result:
- If the team is more comfortable with FastAPI/plain Python than Django (A deliverability 4): A = 400, C = 380.
- If the team knows Django well (C deliverability 5): C = 400.
- If the team is TypeScript-only (B deliverability 5): B = 370, still below A and C, because of the later Python service.

## Recommendation

**Option A (React/TypeScript PWA + FastAPI + PostgreSQL), with medium-low confidence.**

Why A over C despite the tie:
1. **SCRUM-129/131 need a reliable contract this sprint.** FastAPI's OpenAPI output plus a generated TypeScript client directly supports Ahmad's contract work and reduces frontend/backend mismatches.
2. **Live kitchen updates are core.** A supports WebSockets without extra packages or a channel-layer service.
3. **Lighter framework.** A has less framework-specific machinery to learn for a small first slice (health, menu, order).

What we give up: Django's free admin screens and built-in authentication. Menu management and login become our own work in later sprints.

If later team-skills evidence shows strong Django experience and little FastAPI/SQLAlchemy experience, use the revisit process below rather than silently changing this accepted decision. Option C remains a sound alternative if the decision is formally reopened.

### Proposed versions

Checked against the npm registry, PyPI, nodejs.org and endoflife.date on 2026-10-16. SCRUM-127 should pin exact versions in lock files and may take later patch releases.

| Component | Version | Notes |
|---|---|---|
| Node.js | 24.22.0 (LTS "Krypton") | Frontend tooling only |
| TypeScript | **6.0.3** | Latest is 7.0.2, but typescript-eslint 8.71.2 declares `typescript >=4.8.4 <6.1.0`; move to 7 once linting supports it |
| React | 19.3.1 | |
| Vite | 8.3.4 | |
| vite-plugin-pwa | 2.0.0 | Service worker and manifest |
| @tanstack/react-query | 5.104.3 | Server-state caching |
| i18next / react-i18next | 26.4.7 / 17.0.20 | Arabic/English; RTL via `dir` and CSS logical properties |
| openapi-typescript | 7.13.0 | Generated client types |
| Vitest | 5.0.5 | Frontend unit tests |
| @playwright/test | 1.64.1 | End-to-end tests (SCRUM-132) |
| Python | 3.13 (container image) | 3.15.0 was just released; 3.13.16 is mature. Local ≥ 3.11 works for SQLAlchemy 2.1 |
| FastAPI | 0.143.3 | Pre-1.0 version numbers; pin exact |
| Pydantic | 2.14.1 | |
| Uvicorn | 0.54.0 | ASGI server |
| SQLAlchemy | 2.1.4 | Requires Python ≥ 3.11 |
| Alembic | 1.20.0 | Migrations |
| psycopg | 3.3.6 | PostgreSQL driver |
| pytest | 9.1.1 | Backend tests |
| PostgreSQL | 18 (18.6) | Supported until 2030-11-14 |
| Docker / Compose | Docker Desktop (decision owner has Docker 28.4.0) | Free for personal and education use per Docker's licence terms |
| GitHub Actions | GitHub-hosted runners | Free plan: 2,000 minutes/month for private repositories |

Reference versions for rejected options (recorded for review, not to be installed): @nestjs/core 12.1.3, @prisma/client 7.10.1, Django 6.1.2, djangorestframework 3.18.3, channels 4.3.2.

## Component and data flow

```mermaid
flowchart LR
    subgraph Browser["Browser / PWA (React + TypeScript)"]
        Guest["Guest ordering view<br/>(no install, no account)"]
        Staff["Waiter / cashier view"]
        Kitchen["Kitchen station view"]
        Outbox[("IndexedDB outbox<br/>queued orders")]
    end

    subgraph Backend["Backend (FastAPI)"]
        REST["REST API<br/>/menu, /orders"]
        WS["WebSocket<br/>/ws/kitchen/{station}"]
        Domain["Order and menu services<br/>(validation, prices, restaurant_id scoping)"]
    end

    DB[("PostgreSQL<br/>menu, prices, orders,<br/>order items, status history")]

    Guest -- "GET menu / POST order (HTTPS, JSON)" --> REST
    Staff -- "POST order" --> REST
    Staff -. "offline: queue, retry later" .-> Outbox
    Outbox -. "sync with idempotency key" .-> REST
    REST --> Domain
    Domain -- "SQL (SQLAlchemy)" --> DB
    Domain -- "new item / status change event" --> WS
    WS -- "push" --> Kitchen
    Kitchen -- "PATCH item status (one touch)" --> REST
    Kitchen -- "reload snapshot after reconnect" --> REST
```

Flow rules:
- **The REST API and the database are the source of truth.** WebSocket messages are notifications only. After reconnecting, a kitchen screen reloads its current orders over REST, so missed messages do not lose orders.
- **Queued offline orders carry a client-generated idempotency key,** so a retried submission cannot create a duplicate order. SCRUM-128/129 should reserve a field for it.
- **Prices and totals are computed on the server** with `Decimal`. The client never does money arithmetic with floats. Money travels as decimal strings plus an ISO 4217 currency code.
- **Sprint 1 runs one backend process.** Broadcasting across several processes (e.g. PostgreSQL `LISTEN/NOTIFY`, no extra service needed) is a later change.

## Repository structure

```
/                      governance files stay where they are (AGENTS.md, CLAUDE.md, scripts/, tests/)
├── frontend/          React + Vite PWA (SCRUM-127, SCRUM-131)
│   ├── src/
│   └── tests/
├── backend/           FastAPI application (SCRUM-127, SCRUM-130)
│   ├── app/           routers, services, models, schemas
│   ├── alembic/       migrations (SCRUM-128)
│   ├── scripts/       seed script (SCRUM-128)
│   └── tests/
├── docs/
│   ├── architecture/  ADRs
│   └── api/           API contract, e.g. openapi.yaml (SCRUM-129)
├── docker-compose.yml PostgreSQL + backend (+ frontend) for local development
├── .env.example       placeholder values only
└── .gitignore         must exclude .env, __pycache__, node_modules, build output
```

A single repository is proposed: four people, one product, and atomic PRs across contract, backend and frontend.

## Local environment strategy

- `docker compose up` starts PostgreSQL 18 and the backend. The frontend may run in Compose or with a local Node.js; SCRUM-127 decides. Node.js is **not** currently installed on the decision owner's machine.
- Configuration comes from environment variables. `.env.example` is committed with placeholders such as `DATABASE_URL=postgresql+psycopg://app_user:CHANGE_ME@localhost:5432/restaurant_dev`. Each developer copies it to `.env`, which is git-ignored and never committed.
- Development data comes only from a synthetic, idempotent seed script. No real restaurant, guest or employee data.
- Environments now: **local** and **CI** (GitHub Actions starts a PostgreSQL service container for tests). No staging or production yet.

## Security, privacy and product consequences

- **Tenant separation (decided by the decision owner for Sprint 1):** every restaurant-owned table gets a `restaurant_id` column, and every query filters by it. Seed data creates one demo restaurant. Foreign keys should stop cross-restaurant references (e.g. an order item pointing to another restaurant's menu item).
  - *Risk:* a query that forgets the filter could leak another restaurant's data. *Mitigation:* a shared query helper and review checks.
  - PostgreSQL row-level security is deferred (see Revisit triggers).
- **Authentication and roles** are not part of Sprint 1. They need their own ADR before any real restaurant uses the system.
- **Money:** `NUMERIC` columns with an explicit currency code; no floats. Exchange-rate storage and rounding rules for LBP are open questions for a later ticket.
- **Offline:** Sprint 1 supports queued order capture only (H6a). Card payments are never queued offline. Offline kitchen dispatch, printing and cash (CF-10, H6b) are not provided (see the limitation above), and the product must not claim them.
- **Product boundaries (Section 12.7):** the architecture adds no automatic repricing, employee ranking or unconsented guest profiling. Consequential actions stay behind human approval.
- **Lock-in:** all components are open source and self-hostable. No vendor service is used.
- **Rollback:** before Sprint 1 code exists, switching to Option C costs only this ADR. After SCRUM-127/128/130 merge, switching would mean rewriting the backend and migrations. The frontend and database design would carry over.

## Consequences

- SCRUM-127 scaffolds `frontend/` and `backend/` with the versions above, plus formatting/lint commands (to be named in SCRUM-127, e.g. ruff for Python and ESLint/Prettier for TypeScript). AGENTS.md must then be amended with the real test commands.
- SCRUM-128 uses SQLAlchemy models and Alembic migrations against PostgreSQL, with `restaurant_id` on restaurant-owned tables and a field for an order idempotency key. US-001/US-019 (station routing, unavailable items blocked, modifier/allergen display) inform field choices. Full allergen modelling is not added to Sprint 1 scope by this ADR.
- SCRUM-129 stores the contract as OpenAPI in `docs/api/`. **Open question for Ahmad:** contract-first (hand-written YAML that the backend must match, checked in CI) or code-first (generated from FastAPI and committed). Contract-first fits SCRUM-129's "stored in the repository in an agreed format".
- **Deployment and hosting are deferred** to a later ADR. Sprint 1 targets local Docker Compose and GitHub Actions CI only, consistent with zero paid services.

## Risks and unresolved questions

| Risk / question | Impact | Owner / next step |
|---|---|---|
| Team skills unknown; recommendation could flip to C | Slower delivery | Slack poll answers → update this ADR before approval |
| Stakeholder prototype not located | UI/flow mismatch | Team to share location |
| SCRUM-127 skeleton (PR #3) still a draft as of 2026-10-18; Theana's GitHub access was resolved on 2026-10-17 | Blocks SCRUM-128/130/132 | Theana to finish PR #3 after this ADR is approved |
| CF-10 offline kitchen dispatch, printing and cash (H6b) not met by the cloud-only design | Overclaiming the product; hidden local-server/deployment dependency | Team explicitly accepts the deferral; separate ADR on an in-restaurant server |
| Forgotten `restaurant_id` filter leaks data | Privacy | Query helper, review checklist; RLS later |
| TypeScript 7 / lint incompatibility | Broken tooling | Pin TS 6.0.3 |
| Pre-1.0 FastAPI version numbers | Upgrade churn | Pin exact versions; Dependabot later |
| Contract-first vs code-first not decided | Contract drift | Ahmad (SCRUM-129) |
| LBP rounding and exchange-rate rules | Money errors | Later ticket |
| US-001 targets (3 s to station; 4 items in under 45 s) not yet measured | Unverified performance claims | WebSocket spike in SCRUM-127/130; measure in SCRUM-132 |
| Sprint ends 2026-10-18; ADR approval is on the critical path | Sprint slip | Fast review requested |

## Evidence and experiments

- Package versions: npm registry (`/latest` and dist-tags), PyPI JSON API, nodejs.org `dist/index.json`, endoflife.date (Python, PostgreSQL), queried 2026-10-16.
- typescript-eslint 8.71.2 `peerDependencies.typescript`: `>=4.8.4 <6.1.0` (npm registry, 2026-10-16).
- GitHub Actions free quota: GitHub Docs, "GitHub Actions billing", read 2026-10-16.
- Docker Desktop licence: docs.docker.com/subscription/desktop-license, read 2026-10-16.
- Local tooling observed on the decision owner's machine: Python 3.11.9, Docker 28.4.0; Node.js and psql not installed.
- **Not done:** no prototype spike, no performance benchmark and no measured comparison between options. Feature claims rely on each project's documented capabilities. A small spike (one WebSocket kitchen update end to end) is recommended in SCRUM-127/130 to confirm H5 and to time it against the US-001 target of 3 seconds to the correct station.

## Human approval

**Accepted on 2026-10-18.** The team selected Option A for the initial implementation and explicitly accepted that H6b is deferred, not satisfied. Sprint 1 covers H6a queued offline order capture only; full offline kitchen dispatch, printing and cash handling require a later ADR.

Recorded evidence:

| Who | Decision | Date | Link |
|---|---|---|---|
| Theana Mansour | Approves Option A (PR comment) | 2026-10-16 | [comment](https://github.com/Ahmad860187/FYP---AI-Restaurant-Management-System/pull/2#issuecomment-6224947166) |
| Sleiman Koumaira | Approves Option A (GitHub approval) | 2026-10-17 | [review](https://github.com/Ahmad860187/FYP---AI-Restaurant-Management-System/pull/2#pullrequestreview-5559191681) |
| Ahmad Karnib | Explicitly delegated the selection in his active project session; Option A and the H6b deferral were selected under that authorization | 2026-10-18 | [decision record](https://github.com/Ahmad860187/FYP---AI-Restaurant-Management-System/pull/2#issuecomment-6249857464) |
| Ahmad Karnib, Sidra Smadi, Sleiman Koumaira and Theana Mansour | Accepted Option A and the H6b deferral in the private project group chat; reported by Theana when requesting this follow-up PR. The private conversation is not committed to the public repository. | 2026-10-18 | Decision-owner confirmation is required through approval or an explicit comment on the follow-up PR |

Sidra Smadi remains the decision owner. Her approval or explicit confirming comment on the follow-up PR is the repository-visible confirmation of the private group-chat decision. The normal protected-branch approval and latest-commit rules still apply; merging the earlier proposal alone did not constitute this acceptance record.

## Revisit triggers

- Team-skills poll shows strong Django and weak FastAPI experience → reconsider Option C before approval.
- Login or a second real restaurant is introduced → decide on PostgreSQL row-level security.
- A pilot restaurant needs kitchen dispatch during internet outages → ADR for an in-restaurant server and sync model.
- More than one backend process is needed → choose a broadcast mechanism (PostgreSQL LISTEN/NOTIFY vs Redis).
- typescript-eslint supports TypeScript 7 → upgrade.
- Measured kitchen latency misses the US-001 targets (3 s to station; four items in under 45 s) → revisit the real-time design.
- Hosting is needed for a demo or pilot → hosting ADR (cost, region, data protection).
