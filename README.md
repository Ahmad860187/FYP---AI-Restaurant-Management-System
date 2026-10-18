# AI Restaurant Management System — Final Year Project

A research-led final-year project exploring a cloud-based restaurant management and intelligent decision-support product, with a potential commercial continuation.

## State of implementation

This branch contains the first application foundation aligned with
[ADR-0001](docs/architecture/ADR-0001-application-stack.md):
a React/TypeScript menu and draft-order preview, a FastAPI service with a health endpoint, and
the core ordering database schema with migrations and synthetic seed data
([schema notes](docs/architecture/ordering-schema.md)). The menu/order API, authentication,
hosting and runtime AI features are not yet implemented.

- **Product direction:** [Working project brief](docs/PROJECT_BRIEF.md), derived from the September 2026 Product Vision and Market Analysis.
- **Work tracking:** [Jira SCRUM project](https://fyp-ai-restaurant-manager.atlassian.net/jira/software/projects/SCRUM/boards/1), with existing backlog and four current workflow statuses.
- **Agent rules:** [AGENTS.md](AGENTS.md), imported by [CLAUDE.md](CLAUDE.md).
- **Human workflow:** [CONTRIBUTING.md](CONTRIBUTING.md) and [collaborator setup](docs/collaboration/SETUP.md).
- **Shared session context:** [project context and refresh checklist](docs/collaboration/PROJECT_CONTEXT.md), with [dated setup verification](docs/collaboration/SETUP_VERIFICATION.md).
- **Architecture research and decisions:** [decision protocol](docs/architecture/DECISION_PROTOCOL.md) and [ADR template](docs/architecture/ADR_TEMPLATE.md).
- **Startup discovery:** [product validation process](docs/product/DISCOVERY_LOOP.md).
- **Known identifier discrepancies:** [traceability notes](docs/TRACEABILITY.md).
- **Review notifications and teammate fix requests:** [GitHub review → Slack handoff protocol](docs/collaboration/REVIEW_HANDOFF.md).
- **AI review / auto-merge candidate (disabled):** [controlled rollout and activation checklist](docs/collaboration/AI_REVIEW_ROLLOUT.md). This is not active until human-reviewed and explicitly enabled; current human branch approval remains enforced.

## Sprint planning and routine Jira progress

The team's [AI-assisted sprint planning protocol](docs/collaboration/SPRINT_PLANNING.md) explains how agents prepare dependency-aware Sprint 2+ proposals while the human Product Owner and team approve priorities, capacity, and scope. The shared [agent rules](AGENTS.md#routine-jira-status-updates-after-team-approval) permit narrowly scoped owner-initiated routine Jira transitions once approved; **Done**, merges and scope changes remain human decisions.

## First working slice

The first Jira foundation tasks (SCRUM-126 to SCRUM-132) cover architecture selection and a vertical slice: menu retrieval, order creation, storage, a basic frontend and a reproducible integration demonstration. Each task retains its existing Jira assignee. A Jira item being present does not imply an approved technology or a completed implementation.

## Run the application foundation

The original frontend design for SCRUM-131 is available as an interactive sample-data preview. See the [design, screenshots and review limitations](docs/design/SCRUM-131/README.md). Start the frontend below and open `/#/menu`, `/#/orders/new` or `/#/kitchen`. No live order is submitted by this draft.

### Option 1: Docker Compose

Install Docker with Compose, then run from the repository root:

```bash
docker compose up --build
```

Open the frontend at http://localhost:5173 and the backend health response at
http://localhost:8000/health. Copy `.env.example` to `.env` only if you need to
override the development defaults. Never put real credentials in either file.

### Option 2: Run with local tools

Requirements: Node.js 24 LTS and Python 3.11–3.14.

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

## Database

PostgreSQL 18 runs in Docker Compose; the schema is created by Alembic migrations in
`backend/alembic/versions`, never by hand. All seed data is synthetic.

With Docker only (from the repository root):

```bash
docker compose up -d db
docker compose run --rm backend alembic upgrade head
docker compose run --rm backend python -m scripts.seed
docker compose up backend
```

With a local Python environment (`backend/.venv` as above) and the database from `docker compose up -d db`:

```bash
cd backend
# PowerShell: $env:DATABASE_URL = "postgresql+psycopg://restaurant_app:local_dev_only@127.0.0.1:5432/restaurant_dev"
export DATABASE_URL=postgresql+psycopg://restaurant_app:local_dev_only@127.0.0.1:5432/restaurant_dev
alembic upgrade head          # create or update the schema
python -m scripts.seed        # load the demo restaurant; safe to run repeatedly
alembic downgrade base        # drop the schema again, if you need a clean start
```

Use `127.0.0.1` rather than `localhost`: on some Windows machines `localhost` tries IPv6 first
and stalls before connecting. The password is a local-development placeholder; override it in
`.env` if you like and never reuse it anywhere real.

To change the schema, edit `backend/app/models.py`, run
`alembic revision --autogenerate -m "short description"`, review the generated file by hand and
commit both. `tests/test_schema.py` fails if the models and migrations drift apart.

## Verify changes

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

Frontend:

```bash
cd frontend
npm run format
npm run lint
npm test
npm run build
```

The existing governance tests remain available from the repository root:

```bash
python -m unittest discover -s tests -v
```

## Contribution

Start from a specific Jira task, follow the common agent instructions, develop on a focused branch, submit a Jira-linked PR, and obtain an independent human review. Do not merge this governance foundation until the team agrees on it.
