# AI Restaurant Management System — Final Year Project

A research-led final-year project exploring a cloud-based restaurant management and intelligent decision-support product, with a potential commercial continuation.

## State of implementation

The application follows [ADR-0001](docs/architecture/ADR-0001-application-stack.md):
React/TypeScript, FastAPI and PostgreSQL. The frontend reads the seeded menu from the
API and submits dine-in or takeaway orders to the database. The core schema, migrations
and synthetic seed data are described in the [schema notes](docs/architecture/ordering-schema.md).
Staff authentication and owner-managed permissions are implemented in SCRUM-48;
see [setup and limits](docs/design/SCRUM-48/PLAN.md). Runtime AI for owner questions
follows [ADR-0004](docs/architecture/ADR-0004-runtime-ai-model.md). Claude Haiku 5.5,
called only by the backend, picks one read-only metric and words the answer; the server
computes every figure. It is off unless `AI_ENABLED=true` and a key are set. It passed the
official Rule 6 quality test on 6 Dec 2026 ([results](docs/ai-quality/README.md)).
Production hosting is not implemented.

- **Product direction:** [Working project brief](docs/PROJECT_BRIEF.md), derived from the September 2026 Product Vision and Market Analysis.
- **Work tracking:** [Jira SCRUM project](https://fyp-ai-restaurant-manager.atlassian.net/jira/software/projects/SCRUM/boards/1), with existing backlog and four current workflow statuses.
- **How we work (start here):** [team workflow](docs/collaboration/WORKFLOW.md) — ticket ownership, development, teammate review, summaries, Slack threads and merge rules.
- **Agent rules:** [AGENTS.md](AGENTS.md), imported by [CLAUDE.md](CLAUDE.md).
- **Setup for each teammate:** [development tools and team access](docs/collaboration/SETUP.md); [contributing in short](CONTRIBUTING.md).
- **Project context:** [canonical locations and common pitfalls](docs/collaboration/PROJECT_CONTEXT.md).
- **Architecture research and decisions:** [decision protocol](docs/architecture/DECISION_PROTOCOL.md) and [ADR template](docs/architecture/ADR_TEMPLATE.md).
- **Startup discovery:** [product validation process](docs/product/DISCOVERY_LOOP.md).
- **Known identifier discrepancies:** [traceability notes](docs/TRACEABILITY.md).

## Sprint planning and routine Jira progress

The team prepares a **PROPOSED** plan using the [sprint planning protocol](docs/collaboration/SPRINT_PLANNING.md). The Product Owner orders the backlog and the team agrees on scope, owners and reviewers before recording the plan in Jira. Ticket owners keep status current; teammates review code and approve changes on GitHub before merging. CI checks and Slack notifications support the process.

## First working slice

The first Jira foundation tasks (SCRUM-126 to SCRUM-132) cover architecture selection and a vertical slice: menu retrieval, order creation, storage, a basic frontend and a reproducible integration demonstration. Each task retains its existing Jira assignee. A Jira item being present does not imply an approved technology or a completed implementation.

## Run the application foundation

For the repeatable synthetic fall rehearsal (recipes, stock, modifiers and staff
roles), use [the SCRUM-153 setup and reset guide](docs/collaboration/FALL_DEMO.md).

The frontend loads the synthetic restaurant menu from FastAPI. At `/#/menu` or
`/#/orders/new`, add items, review the order and place it; the receipt is returned by
the backend. Staff can sign in at `/#/staff` and view station tickets at
`/#/kitchen`. See the
[Sprint 1 demo and verification guide](docs/collaboration/SPRINT1_DEMO.md) and the
[original SCRUM-131 design record](docs/design/SCRUM-131/README.md).

### Option 1: Docker Compose

Install Docker with Compose, then run from the repository root. Migrate and seed
before opening the frontend; `up` alone does not initialize the database:

```bash
docker compose up -d db
docker compose run --rm migrate
docker compose run --rm backend python -m scripts.seed
docker compose up --build -d backend frontend
```

Open the frontend at http://localhost:5173 and the backend health response at
http://localhost:8000/health. The frontend's `/api` requests are proxied to
FastAPI. Copy `.env.example` to `.env` only if you need to override the
development defaults. Never put real credentials in either file.

### Option 2: Run with local tools

Requirements: Node.js 24 LTS, Python 3.11–3.14 and a migrated/seeded PostgreSQL
database (see the Docker commands above). Set `DATABASE_URL` for the local backend
to point to that database.

In one terminal:

```bash
cd backend
python -m venv .venv
# PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -e ".[dev]"
uvicorn app.main:app --reload
```

In a second terminal:

```bash
cd frontend
npm ci
npm run dev
```

For local development, the Vite server proxies `/api` to `http://127.0.0.1:8000`;
set `API_PROXY_TARGET` if your backend runs elsewhere. Keep
`VITE_API_BASE_URL=/api/v1` unless you intentionally configure another API path.

## Database

PostgreSQL 18 runs in Docker Compose; the schema is created by Alembic migrations in
`backend/alembic/versions`, never by hand. All seed data is synthetic.

With Docker only (from the repository root):

```bash
docker compose up -d db
docker compose run --rm migrate
docker compose run --rm backend python -m scripts.seed
docker compose up --build -d backend frontend
```

With a local Python environment (`backend/.venv` as above) and the database from `docker compose up -d db`:

```bash
cd backend
DATABASE_URL=postgresql+psycopg://restaurant_app:local_dev_only@127.0.0.1:5432/restaurant_dev \
  APP_DB_PASSWORD=runtime_dev_only python -m scripts.migrate_database
export DATABASE_URL=postgresql+psycopg://restaurant_runtime:runtime_dev_only@127.0.0.1:5432/restaurant_dev
python -m scripts.seed        # load the demo restaurant; safe to run repeatedly
```

After the stack is running, verify the menu, one new order, its retry safety and
the persisted order items:

```bash
docker compose exec -T backend python -m scripts.smoke_sprint1
```

This creates one synthetic order each run in your local development database.
For the UI walkthrough and limitations, use the [Sprint 1 demo guide](docs/collaboration/SPRINT1_DEMO.md).

Use `127.0.0.1` rather than `localhost`: on some Windows machines `localhost` tries IPv6 first
and stalls before connecting. The password is a local-development placeholder; override it in
`.env` if you like and never reuse it anywhere real.

To change the schema, edit `backend/app/models.py`, run
`alembic revision --autogenerate -m "short description"`, review the generated file by hand and
commit both. `tests/test_schema.py` fails if the models and migrations drift apart.

## Staff permissions

Open `/#/staff` for sign-in and owner-managed role permissions. Staff accounts are
not seeded with a default password. After migrating, create the initial owner with
`docker compose run --rm backend python -m scripts.staff --restaurant c8fc168c-b516-5055-8a32-7ab06d0332f6 --login your.owner`;
the command prompts for a password. Existing owners are never replaced by bootstrap.
See the [staff runbook](docs/design/SCRUM-48/PLAN.md) for password recovery, the
sensitive-action scope, guest receipt authorization and deployment requirements.
Set explicit STAFF_ALLOWED_ORIGINS and non-development APP_ENV when deploying.

## Kitchen display

Open `/#/kitchen` after staff sign-in, then select a station. Tickets update live;
large buttons advance items from queued to cooking, ready and served. Notes and
allergen snapshots stay visible. A failed refresh or offline connection pauses
actions. The initial live broadcaster supports one backend process, per ADR-0001.
See [kitchen acceptance and device checks](docs/collaboration/KITCHEN_WORKFLOW.md).

## Guest menu from a table code

A table's QR code holds the link `<site>/#/table/<label>`, for example `/#/table/T7`
or `/#/table/Terrace%202` (labels up to 20 characters). Guests read the current menu
with no app, account or sign-in, in the phone's language where a translation exists.
The page downloads only the menu, never the staff, kitchen or waiter ordering screens.

With a table in the link, guests also order from the phone (SCRUM-55): add available
dishes, choose modifiers and state an allergy per line, review, then **Send order**.
The order goes through the same public order API as a waiter's dine-in order, so the
server prices it, sends each line to its kitchen station and lists it on the bills
screen under that table. A retry after a lost answer reuses the order's Idempotency-Key,
so it is applied once. Guests have no offline queue: without a connection they are
told the order was not sent and to ask their server. Generating and printing the codes
is not built.

## In-restaurant server

[ADR-0003](docs/architecture/ADR-0003-in-restaurant-server.md) (accepted, SCRUM-111) runs
the whole system on one computer in the restaurant, so order capture and kitchen dispatch
continue on the local network when the internet is down. Setup, device certificates and
limits: [deploy/restaurant](deploy/restaurant/README.md). CI job `restaurant-offline` proves
the server side with the internet cut; real staff devices are not tested yet. Staff devices
only: guests' phones, and printing and cash during an outage (SCRUM-112), are not covered.

## Verify changes

Connection loss, elapsed-time indicators and action limits are documented in
[Connection status (SCRUM-113)](docs/collaboration/OFFLINE_STATUS.md).

Backend (the schema tests need PostgreSQL; they are **skipped** without `TEST_DATABASE_URL`
locally and fail in CI, which provides its own PostgreSQL service):

```bash
cd backend
# PowerShell: $env:TEST_DATABASE_URL = "postgresql+psycopg://restaurant_app:local_dev_only@127.0.0.1:5432/restaurant_test"
export TEST_DATABASE_URL=postgresql+psycopg://restaurant_app:local_dev_only@127.0.0.1:5432/restaurant_test
python -m ruff format --check .
python -m ruff check .
python -m pytest
```

The tests create `restaurant_test` if needed and drop/recreate its schema; they refuse any
database whose name does not end in `_test`.

Frontend (after any API contract change, regenerate the types with `npm run api:types` and commit them):

```bash
cd frontend
npm run api:check   # generated src/api/schema.d.ts matches docs/api/openapi.json
npm run format
npm run lint
npm test
npm run build
```

Browser end-to-end tests require a migrated, seeded backend on port 8000 and an
isolated synthetic restaurant with no existing owner. From the repository root,
bootstrap the synthetic E2E owner once (the password is entered interactively):

```bash
docker compose run --rm backend python -m scripts.staff --restaurant c8fc168c-b516-5055-8a32-7ab06d0332f6 --login e2e.owner
```

From `frontend/`, set E2E_STAFF_PASSWORD to that password in the current shell
without committing it. PowerShell uses `$env:E2E_STAFF_PASSWORD`; bash uses
`export E2E_STAFF_PASSWORD`. Then run:

```bash
npx playwright install chromium   # once; or set E2E_BROWSER_CHANNEL=msedge to use installed Edge
npm run e2e
```

Playwright starts the Vite dev server itself, or reuses one already on port 5173, and
builds the app for `vite preview` on port 4173. Each run
places one synthetic dine-in order in the development database, then checks the receipt and
both authenticated kitchen station queues. A second test signs in as the owner,
changes a role permission, reloads to verify persistence and restores the original
grant. CI generates an ephemeral password and runs both tests twice (`browser-e2e`), keeping
the screenshots and trace as an artifact when it fails. The guest test opens
`/#/table/T7` on a phone set to Arabic, with Slow 4G and a 4× slower CPU, and requires
the first dish within three seconds on the production build. With E2E_BASE_URL set,
it times only a build named by E2E_BUILD_URL.

The existing governance tests remain available from the repository root:

```bash
python -m unittest discover -s tests -v
```

## Contribution

Start from an assigned Jira task, follow the [team workflow](docs/collaboration/WORKFLOW.md), develop on a focused branch and submit a Jira-linked PR. A teammate reviews the code and acceptance criteria before approving; merge only after review conversations are resolved and CI passes. See [CONTRIBUTING.md](CONTRIBUTING.md) for the checklist.
