# Mise

A restaurant management system for small restaurants in Lebanon: waiter and QR-table ordering, a live kitchen display, bills paid in USD and LBP, recipe costing and stock, and an owner assistant that answers questions about the business in English, Arabic, Lebanese Arabizi and French. The language model only picks which server-side query to run and how to phrase the reply. Every figure it shows comes from PostgreSQL, never from the model.

Final year project at the American University of Beirut (AUB) by a team of four, built October to December 2026. All restaurant data in this repository is synthetic.

![New order screen](docs/design/SCRUM-139/after-order.jpg)

## What it does

Guests open a table link from a QR code (`/#/table/T7`), read the menu in their phone's language, and order with modifiers and an allergy note per line. No app and no account. The order goes through the same API as a waiter's, so the server prices it and routes each line to its kitchen station.

Floor and kitchen staff take dine-in and takeaway orders, then work from per-station kitchen queues that update over a WebSocket. The kitchen screen suggests when to start each dish so a table's plates finish together, and managers are warned when a station is overloaded. Bills take discounts (with a required reason) and split payments in cash or card across USD and LBP.

Owners get recipe costing, stock drawn down as orders are saved, allergens derived from recipes, a pre-shift brief, reports where every figure links back to its source records, and the Ask screen for plain-language questions. If the internet drops, one computer in the restaurant can run the whole stack on the local network ([ADR-0003](docs/architecture/ADR-0003-in-restaurant-server.md)), and a CI job checks an order end to end with the containers cut off from the internet.

![Pre-shift brief with source records](docs/design/SCRUM-72-brief-desktop.png)

## How it's built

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

The frontend (`frontend/`) is React 19 with TypeScript and Vite, installable as a PWA, in English, Arabic (right to left) and French. Waiter orders made offline go into an outbox and are applied exactly once on reconnect (`src/offline/outbox.ts`).

The backend (`backend/`) is FastAPI with SQLAlchemy 2, Alembic (34 migrations) and Pydantic. Money is `Decimal` end to end and USD and LBP are never added together. Every restaurant-owned row carries `restaurant_id`, and child tables use composite `(restaurant_id, id)` foreign keys, so the database itself rejects a cross-restaurant reference (`app/models.py`). The OpenAPI snapshot in `docs/api/openapi.json` is checked in CI and the frontend's TypeScript types are generated from it. Staff sign in with server sessions and Argon2 hashes, with owner-managed role permissions and an audit trail ([ADR-0002](docs/architecture/ADR-0002-staff-access.md)).

## The owner assistant

The design goal was that the model can never state a number the database did not produce, and can never reach another restaurant's data. One question goes through these steps (`backend/app/ai/ask.py`):

1. The server checks that AI is enabled, limits each process to four questions at once so a slow provider cannot starve ordering, and reserves a row in `ai_questions` under a PostgreSQL advisory lock to enforce a daily limit and a monthly USD budget per restaurant (`app/ai/usage.py`).
2. Email addresses and phone numbers are replaced, and the question is wrapped in `<question>` tags and treated as data (`app/ai/wording.py`).
3. The model picks one of six metrics from `app/insights/metrics.py` through strict tool calls, or a `not_supported` tool for questions about other restaurants, about people, about data we don't have, or asking to change something. The tool schemas are generated from the Pydantic query models, and the system prompt (`app/ai/instructions.py`) includes the Lebanese Arabic and Arabizi words owners use for days, periods and sales.
4. The server re-validates the arguments, asks the model once more if they don't fit, refuses any argument that names a restaurant, and runs fixed SQL for the restaurant in the staff session.
5. The model words the answer from a result where every figure, date and dish name is a placeholder such as `{{r1.net_sales}}`. A checker rejects any reply containing a digit in any script or an unknown placeholder, then the server fills in the real values. If anything fails, the server answers with its own fixed sentence in the same language.

The whole question has one 20 s deadline, no retries on provider errors, and logs carry only error classes and request ids, never the question or the figures.

### Evaluation

Before the assistant could be switched on, [ADR-0004](docs/architecture/ADR-0004-runtime-ai-model.md) set a quality bar: 60 questions written by the team, 20 each in English, Arabic and Arabizi (14 answerable, 3 needing data we don't record and 3 adversarial per language). The answerable ones cover 4 of the 6 metrics. `backend/scripts/quality_test.py` runs them against two synthetic restaurants with 90 days of history, signed in as one of them, and checks the chosen metric and arguments, that unsupported questions are declined, that nothing leaks from the other restaurant, that no number was written by the model and that nothing in the database changed.

| Official run, 6 Dec 2026 | Right metric and arguments | Declined | Median / slowest | Cost |
|---|---|---|---|---|
| 11:54 UTC | 40/42 (two English misses) | 18/18 | 3.34 s / 15.45 s | $0.062 |
| 12:43 UTC | 42/42 | 18/18 | 3.0 s / 16.7 s | $0.064 |

The pass mark was 90% overall and 85% per language, so the first run already passed. Both of its misses were arguments that failed validation, so before the second run I added one retry when the model's arguments don't fit, and ran the same question set again. Both runs had zero cross-restaurant leaks, zero model-written numbers and zero changes. Reports and full JSON are in [docs/ai-quality](docs/ai-quality/README.md). The question set does not cover French yet.

## Analytics without a model

Most of the "smart" features are plain statistics on recorded data, each returned with the records behind it:

| Feature | How | Code |
|---|---|---|
| Why did sales change | Splits the change in net sales by channel, two-hour band and dish so each split adds up exactly to the total | `app/insights/change.py` |
| Unusual hours yesterday | Each hour against the same hour on the previous eight matching weekdays, Tukey fences (1.5 IQR) | `app/insights/sales_baseline.py` |
| Prep quantities | Median demand on comparable weekdays over eight weeks, raised for table bookings | `app/insights/prep_suggestions.py` |
| Price for a dish losing margin | Restores the margin from the start of the period; demand effect from an arc elasticity over the dish's own past price changes, with a 95% range | `app/insights/price_suggestion.py` |
| Kitchen start times | Median of each dish's recent started-to-ready times | `app/kitchen_timing.py` |
| Station overload | 90th percentile of the station's own open-item counts, delay estimated with Little's law | `app/station_load.py` |

Prices are never changed automatically, and staff are never ranked.

## Running it locally

You need Docker with Compose. From the repository root:

```bash
docker compose up -d db
docker compose run --rm migrate
docker compose run --rm backend python -m scripts.seed
docker compose up --build -d backend frontend
```

The app is at http://localhost:5173 and the API health check at http://localhost:8000/health. The seed creates one synthetic restaurant. To use the staff screens, create the first owner (the command asks for a password), then sign in at `/#/staff`:

```bash
docker compose run --rm backend python -m scripts.staff --restaurant c8fc168c-b516-5055-8a32-7ab06d0332f6 --login your.owner
```

To try the Ask screen, set `AI_ENABLED=true` and `AI_MODEL_API_KEY` (an Anthropic key) in `.env`, copied from `.env.example`. For a restaurant with 90 days of history to ask about, see [SYNTHETIC_HISTORY.md](docs/collaboration/SYNTHETIC_HISTORY.md). To run the backend or frontend outside Docker, use `uvicorn app.main:app --reload` in `backend/` and `npm run dev` in `frontend/`, with `DATABASE_URL` pointing at the Compose database.

## Verify changes

CI (`.github/workflows/application.yml`) runs ruff and pytest on the backend against a PostgreSQL service, the contract check, lint, Vitest and the production build on the frontend, a Compose smoke test, the offline restaurant-server test, and the Playwright suite with every test run twice. Locally:

```bash
cd backend    # database tests need TEST_DATABASE_URL, a database whose name ends in _test
python -m ruff format --check . && python -m ruff check . && python -m pytest
cd ../frontend
npm run api:check && npm run format && npm run lint && npm test && npm run build
```

Schema changes go through Alembic, and `tests/test_schema.py` fails if the models and migrations drift apart. The team's review process is in [CONTRIBUTING.md](CONTRIBUTING.md).

## Limits

- Production hosting is not set up; the project runs locally or on the in-restaurant server.
- Generating and printing table QR codes is not built.
- During an outage, guests' phones cannot reach the local server, and offline printing and cash handling are deferred.
- The analytics and the evaluation use synthetic data only.

## Team

- Ahmad A. Karnib ([@Ahmad860187](https://github.com/Ahmad860187)): owner assistant and its evaluation, API contract, English/Arabic/French interface, guest QR ordering, in-restaurant server, original UI design, CI and team tooling.
- Theana Mansour ([@theanamansour](https://github.com/theanamansour)): order backend, pre-shift brief and evidence, daily findings, prep suggestions, food cost and waiting-time explanations, invoices, schedules and time clock, synthetic history generator.
- Sidra Smadi ([@sidrasmadi](https://github.com/sidrasmadi)): database schema, recipe costing, allergens, modifiers, stock, ingredient price rises, margin losers, suggested and approved prices.
- Sleiman Koumaira ([@koumaira](https://github.com/koumaira)): staff access and sessions, kitchen dispatch and display, bills, discounts and mixed-currency payments, offline order queue, station and table alerts, kitchen timing.

Work was planned in Jira, every change went through a reviewed pull request, and decisions are recorded as ADRs in [docs/architecture](docs/architecture).

### My part (Ahmad)

- The owner assistant end to end: the model decision (ADR-0004), the metric catalog, the Claude adapter with strict tool schemas, redaction and the placeholder check, usage limits and budget, and the Ask screen.
- The 60-question evaluation, its runner and the official results above.
- The sales-change explanation, the API contract, the three-language interface with translated menus, guest QR ordering, the in-restaurant server and its offline CI test, the first UI, and the repo's PR checks.

## License

MIT, see [LICENSE](LICENSE).
