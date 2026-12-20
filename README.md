# Mise

A restaurant management system for small restaurants in Lebanon: waiter and QR-table ordering, a live kitchen display, bills paid in USD and LBP, recipe costing and stock, and an owner assistant that answers questions about the business in English, Arabic, Lebanese Arabizi and French. The language model only picks which server-side query to run and how to phrase the reply. Every figure it shows comes from PostgreSQL, never from the model.

Final year project at the American University of Beirut (AUB) by a team of four, built October to December 2026. All restaurant data in this repository is synthetic.

![New order screen](docs/design/SCRUM-139/after-order.jpg)

## What it does

**Guests** open a table link from a QR code (`/#/table/T7`), read the menu in their phone's language, and order with modifiers and an allergy note per line. No app and no account. The order goes through the same API as a waiter's, so the server prices it and routes each line to its kitchen station.

**Floor and kitchen staff** take dine-in and takeaway orders, then work from per-station kitchen queues that update over a WebSocket. Items move from queued to preparing, ready and served with one tap. The kitchen screen suggests when to start each dish so a table's plates finish together, and managers get warnings when a station is overloaded or a table's visit is going badly. Bills take discounts (with a required reason) and split payments in cash or card across USD and LBP.

**Owners and managers** get recipe costing from ingredient prices, stock that is drawn down when an order is saved, allergens derived from recipes, a pre-shift brief, reports where every figure links back to its source records, a list of dishes losing margin with a suggested price that someone has to approve, and the Ask screen for plain-language questions.

**When the internet drops**, a single computer in the restaurant can run the whole stack on the local network so ordering and kitchen dispatch keep working ([ADR-0003](docs/architecture/ADR-0003-in-restaurant-server.md), [deploy/restaurant](deploy/restaurant/README.md)). A CI job runs an order end to end over HTTPS with the container network cut off from the internet.

![Pre-shift brief with source records](docs/design/SCRUM-72-brief-desktop.png)

## Architecture

```mermaid
flowchart LR
    subgraph Devices["Browsers (React PWA)"]
        G["Guest phone<br/>QR table menu"]
        W["Waiter / POS"]
        K["Kitchen display"]
        O["Owner: brief, reports, Ask"]
    end

    Devices -->|"REST /api/v1"| API["FastAPI backend"]
    K <-->|"WebSocket per station"| API
    API --> DB[("PostgreSQL 18<br/>Alembic migrations")]
    API -->|"owner questions only<br/>strict tool calls"| LLM["Claude Haiku 5.5"]
    SCH["Daily findings scheduler<br/>(asyncio task in the API process)"] --> DB
```

- **Frontend** (`frontend/`): React 19, TypeScript, Vite, installable PWA. English, Arabic (right to left) and French through i18next. Hash routing so the app works from any static host and from a printed QR link. Waiter orders made offline go into an outbox and are applied exactly once on reconnect (`src/offline/outbox.ts`).
- **Backend** (`backend/`): FastAPI, SQLAlchemy 2, Alembic (34 migrations), Pydantic. Money is `Decimal` end to end and USD and LBP are never added together. Every restaurant-owned row carries `restaurant_id`, and child tables use composite `(restaurant_id, id)` foreign keys so the database itself rejects a cross-restaurant reference (`app/models.py`).
- **API contract**: code-first OpenAPI snapshot in `docs/api/openapi.json`. CI fails if it is stale, and the frontend's TypeScript types are generated from it (`npm run api:check`).
- **Staff access**: opaque server sessions, Argon2 password hashes, owner-managed role permissions and an audit trail of sensitive actions ([ADR-0002](docs/architecture/ADR-0002-staff-access.md)).

## The owner assistant

The design goal was that the model can never state a number the database did not produce, and can never reach another restaurant's data. The flow for one question (`backend/app/ai/ask.py`):

1. **Gate.** AI is off unless `AI_ENABLED=true` and a key are set. At most four questions run at once per process so a slow provider cannot starve ordering and the kitchen. Each question reserves a row in `ai_questions` under a PostgreSQL advisory lock, which enforces a per-restaurant daily limit and a monthly USD budget (`app/ai/usage.py`).
2. **Redact.** Email addresses and phone numbers are replaced before anything is sent, and the question is wrapped in `<question>` tags and treated as data (`app/ai/wording.py`).
3. **Choose a metric (model call 1).** The model gets a strict tool for each of the six metrics in `app/insights/metrics.py` (`sales_summary`, `sales_breakdown`, `top_dishes`, `sold_out_time`, `sales_change`, `operating_change`) plus a `not_supported` tool for questions about other restaurants, about people, about data we don't have, or asking to change something. Tool schemas are generated from the Pydantic query models and rewritten to fit strict tool use (`strict_schema` in `app/ai/anthropic_model.py`). The system prompt (`app/ai/instructions.py`) includes the Lebanese Arabic and Arabizi words owners actually use for days, periods, channels and sales.
4. **Validate and run.** The server re-validates the arguments with Pydantic, asks once more if they don't fit, refuses any argument that names a restaurant, and runs fixed SQL for the restaurant taken from the staff session.
5. **Word the answer (model call 2).** The model sees the result with every figure, date, hour and dish name replaced by a placeholder such as `{{r1.net_sales}}`. A checker rejects any reply that contains a digit in any script or an unknown placeholder, then the server fills in the real values. If the reply is rejected, times out or the call fails, the server answers with its own fixed sentence in the same language. A sales change the data cannot fully explain is never sent to the model, so it cannot invent a cause.

Every call has one deadline for the whole question (20 s), no retries on provider errors, at most 1,024 output tokens, and logs that carry only error classes and request ids, never the question or the figures.

### Evaluation

[ADR-0004](docs/architecture/ADR-0004-runtime-ai-model.md) set a quality bar before the assistant could be switched on: 60 questions written by the team, 20 each in English, Arabic and Arabizi (14 answerable, 3 needing data we don't record, 3 adversarial per language). `backend/scripts/quality_test.py` runs them against two synthetic restaurants with 90 days of generated history (seeds 42 and 73), signed in as one of them. It scores the chosen metric and arguments and checks that unsupported questions are declined, that nothing leaks from the other restaurant, that no number in an answer was written by the model, and that nothing in the database changed.

Official runs on 6 Dec 2026 with `claude-haiku-5-5` (reports and full JSON in [docs/ai-quality](docs/ai-quality/README.md)):

| Run | Right metric and arguments (pass mark 90%, 85% per language) | Declined unsupported / adversarial | Median / slowest answer | Cost |
|---|---|---|---|---|
| 11:54 UTC | 40/42 (EN 12/14, AR 14/14, Arabizi 14/14) | 18/18 | 3.34 s / 15.45 s | $0.062 for 97 calls |
| 12:43 UTC, after adding one retry on rejected arguments | 42/42 | 18/18 | 3.0 s / 16.7 s | $0.064 for 100 calls |

Both runs had zero cross-restaurant leaks, zero model-written numbers and zero changes. The question set does not cover French yet.

## Analytics without a model

Most of the "smart" features are plain statistics on recorded data, each returned with the records behind it:

| Feature | How | Code |
|---|---|---|
| Why did sales change | Splits the change in net sales by channel, two-hour band and dish (discounts as their own part) so each split adds up exactly to the total | `app/insights/change.py` |
| Unusual hours in yesterday's sales | Each hour against the same hour on the previous eight matching weekdays, Tukey fences (1.5 IQR) with a minimum band of 25% of the median | `app/insights/sales_baseline.py`, `daily_findings.py` |
| Prep quantities | Median demand on comparable weekdays over eight weeks, per service period, raised for table bookings | `app/insights/prep_suggestions.py` |
| Suggested price for a dish losing margin | Restores the margin the dish had at the start of the period; expected demand effect from an arc elasticity over the dish's own past price changes, with a 95% range, or "not enough history" | `app/insights/price_suggestion.py`, `margin_losers.py` |
| Measured effect of an approved price | Margin per open day before and after, with the recipe cost frozen at approval | `app/insights/price_effect.py` |
| Kitchen start times | Median of each dish's recent started-to-ready times so a table's dishes finish together | `app/kitchen_timing.py` |
| Station overload | 90th percentile of the station's own open-item counts over 30 days, delay estimated with Little's law | `app/station_load.py` |

Prices are never changed automatically, and staff are never ranked.

## Running it locally

You need Docker with Compose. From the repository root:

```bash
docker compose up -d db
docker compose run --rm migrate
docker compose run --rm backend python -m scripts.seed
docker compose up --build -d backend frontend
```

The app is at http://localhost:5173 and the API health check at http://localhost:8000/health. The seed creates one synthetic restaurant with an eight-dish menu. To use the staff screens (kitchen, bills, brief, Ask), create the first owner; the command asks for a password:

```bash
docker compose run --rm backend python -m scripts.staff --restaurant c8fc168c-b516-5055-8a32-7ab06d0332f6 --login your.owner
```

Then sign in at `/#/staff`. Copy `.env.example` to `.env` only to override the development defaults. To try the Ask screen, set `AI_ENABLED=true` and `AI_MODEL_API_KEY` (an Anthropic API key) in `.env`, and optionally `AI_DAILY_QUESTIONS` and `AI_SERVER_BUDGET_USD`. For a restaurant with 90 days of history to ask about, see [SYNTHETIC_HISTORY.md](docs/collaboration/SYNTHETIC_HISTORY.md).

Without Docker for the app itself (Python 3.11 to 3.14, Node 24, and the database from `docker compose up -d db`, migrated and seeded as above):

```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
export DATABASE_URL=postgresql+psycopg://restaurant_runtime:runtime_dev_only@127.0.0.1:5432/restaurant_dev
uvicorn app.main:app --reload
```

```bash
cd frontend
npm ci
npm run dev    # proxies /api to http://127.0.0.1:8000; set API_PROXY_TARGET to change it
```

Use `127.0.0.1` rather than `localhost`; on some Windows machines `localhost` tries IPv6 first and stalls.

## Verify changes

```bash
# Backend: ruff and pytest. Database tests need TEST_DATABASE_URL (name must end in _test)
# and are skipped without it; CI runs them against a PostgreSQL service.
cd backend
export TEST_DATABASE_URL=postgresql+psycopg://restaurant_app:local_dev_only@127.0.0.1:5432/restaurant_test
python -m ruff format --check . && python -m ruff check . && python -m pytest

# Frontend: contract types, formatting, lint, Vitest and the production build
cd frontend
npm run api:check && npm run format && npm run lint && npm test && npm run build

# Browser tests (Playwright) against a running, seeded backend, after bootstrapping
# an owner called e2e.owner with scripts.staff as above
npx playwright install chromium
E2E_STAFF_PASSWORD=... npm run e2e
```

Schema changes go through Alembic: edit `backend/app/models.py`, run `alembic revision --autogenerate -m "short description"`, review the generated file by hand and commit both. `tests/test_schema.py` fails if the models and migrations drift apart. After an API change, run `python -m app.contract_export` in `backend/` and `npm run api:types` in `frontend/`. With the Compose stack running, `docker compose exec -T backend python -m scripts.smoke_sprint1` places one order and checks it end to end.

CI (`.github/workflows/application.yml`) runs all of the above plus a Compose smoke test, the offline restaurant-server test and the Playwright suite twice in a row. Playwright covers ordering through to the kitchen queue, staff permissions, guest QR ordering (including a phone set to Arabic on slow 4G with a 4x slower CPU, which must show the first dish within three seconds), allergies, the shift brief, evidence drawers, the Ask screen and offline behaviour.

## Project structure

```
backend/
  app/
    ai/            owner assistant: model adapter, prompts, wording checks, usage and budget
    insights/      metric catalog and the analytics above (no model calls)
    routers/       HTTP and WebSocket endpoints
    models.py      SQLAlchemy schema
  alembic/         migrations
  scripts/         seed, staff bootstrap, synthetic history generator, AI quality test
  tests/           pytest suite
frontend/
  src/components/  screens (POS, guest menu, kitchen, bills, brief, Ask, staff, reports)
  src/i18n/        English, Arabic and French strings
  src/offline/     offline order outbox
  e2e/             Playwright tests
deploy/restaurant/ single-computer install for outages (Caddy with a local CA, Compose)
docs/              ADRs, API contract, AI evaluation results, design notes, team workflow
```

## Limits

- Production hosting is not set up; the project runs locally or on the in-restaurant server.
- Generating and printing table QR codes is not built.
- During an outage, guests' phones cannot reach the local server, and printing and cash handling offline are deferred.
- The analytics and the evaluation use synthetic data only.

## Team

| Member | Main areas |
|---|---|
| Ahmad A. Karnib ([@Ahmad860187](https://github.com/Ahmad860187)) | Owner assistant and its evaluation, API contract, English/Arabic/French interface, guest QR menu and ordering, in-restaurant server, original UI design, CI and team tooling |
| Theana Mansour ([@theanamansour](https://github.com/theanamansour)) | Order backend, pre-shift brief and evidence, daily findings and suggestions, prep suggestions, food cost and waiting-time explanations, invoices, schedules and time clock, synthetic history generator |
| Sidra Smadi ([@sidrasmadi](https://github.com/sidrasmadi)) | Database schema, recipe costing, allergens, modifiers, stock, ingredient price rises, margin losers, suggested and approved prices, giveaways report |
| Sleiman Koumaira ([@koumaira](https://github.com/koumaira)) | Staff access and sessions, kitchen dispatch and display, bills, discounts and mixed-currency payments, offline order queue, station and table alerts, kitchen timing |

Work was planned in Jira, every change went through a reviewed pull request, and decisions are recorded as ADRs in [docs/architecture](docs/architecture). The team's process is in [docs/collaboration/WORKFLOW.md](docs/collaboration/WORKFLOW.md).

### My part (Ahmad)

I designed and built the owner assistant end to end: the decision record for which model to use and how to constrain it (ADR-0004), the metric catalog it chooses from, the Claude adapter with strict tool schemas, redaction and the placeholder check, the usage limits and budget, the Ask screen, and the 60-question evaluation with its runner and official results. I also wrote the sales-change explanation, the API contract, the three-language interface with translated menus, guest QR menu and ordering, the in-restaurant server design and its offline CI test, the first version of the UI, and the repository's PR checks and Slack notifications.

## License

MIT, see [LICENSE](LICENSE).
