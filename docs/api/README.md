# API contract — menu, orders and kitchen (v1)

Jira: [SCRUM-129](https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-129) · Owner: Ahmad Karnib · Architecture: [ADR-0001](../architecture/ADR-0001-application-stack.md) (Accepted)

Status: **proposed in the SCRUM-129 PR**; binding only after independent human review and merge. Routes exist and validate requests, but every route returns `501 not_implemented` until SCRUM-130 implements its behaviour.

## Files

| File | What it is |
|---|---|
| [`openapi.json`](openapi.json) | Generated OpenAPI 3.1 document for all HTTP routes. **Do not edit by hand.** |
| [`kitchen-events.schema.json`](kitchen-events.schema.json) | Generated JSON Schema for kitchen WebSocket messages (OpenAPI cannot describe WebSockets). |
| `backend/app/schemas/`, `backend/app/routers/`, `backend/app/errors.py` | The source of truth the files above are generated from. |

## Decisions recorded here

| Decision | Choice | Who / when |
|---|---|---|
| Contract approach (open question in ADR-0001) | **Code-first with a committed snapshot.** Pydantic schemas and route signatures are the contract; `docs/api/*.json` is generated from them and committed; `backend/tests/test_contract_snapshot.py` fails CI when they drift. Chosen over hand-written YAML because FastAPI never reproduces hand-written YAML exactly, so conformance would need extra tooling and two copies kept in sync. | Ahmad, 2026-10-18 |
| Repeated items and quantities (open between PR #9 and PR #10) | **Lines stay separate as sent**; the same menu item may appear on several lines (e.g. different notes). Quantity is an integer **1–99** per line (typo guard); **1–50 lines** per order. The UI may group identical lines for display only. | Ahmad, 2026-10-18 |

Everything else below is a proposal within ADR-0001 for reviewers to challenge.

## Changing the contract

1. Edit the schemas or routes in `backend/app/`.
2. From `backend/`: `python -m app.contract_export` (rewrites both JSON files).
3. Run `python -m ruff format --check .`, `python -m ruff check .` and `python -m pytest`; commit code and regenerated files together.
4. A breaking change to a merged contract needs its own Jira-linked PR and a note to every consumer (frontend, tests, other owners).

## Conventions

- **Base path** `/api/v1`. Health stays at `/health`.
- **Tenancy:** every resource lives under `/restaurants/{restaurant_id}` (ADR-0001: every restaurant-owned row carries `restaurant_id`, every query filters by it). Authentication and roles are out of scope until their own ADR; then the server must check the caller may access that restaurant.
- **Identifiers** are UUID strings. **Timestamps** are RFC 3339 with timezone (UTC).
- **Money** is `{"amount": "12.50", "currency": "USD"}`: an exact decimal **string** plus an ISO 4217 code (`USD` or `LBP`). The server computes all prices and totals with `Decimal`; requests never contain prices (request bodies reject unknown fields).
- **Errors** always use one envelope: `{"code": "...", "message": "...", "details": [{"location": [...], "code": "...", "message": "..."}]}`. Clients branch on `code`, never on `message`.

### Error codes

| HTTP | `code` | When |
|---|---|---|
| 422 | `validation_error` | Request breaks the schema. **All** schema problems are listed together; `details[].code` is the Pydantic error type (e.g. `greater_than_equal`, `missing`, `extra_forbidden`). |
| 422 | `menu_item_not_found` | A line references no item of this restaurant. One detail per failing line at `["body", "lines", i, "menu_item_id"]`. |
| 422 | `menu_item_unavailable` | A line references an unavailable item (US-001). Same location rule. |
| 404 | `restaurant_not_found`, `order_not_found`, `station_not_found`, `order_line_not_found`, `not_found` | Resource or route does not exist. |
| 409 | `idempotency_key_reused` | Same `Idempotency-Key` sent with a different body. |
| 409 | `invalid_status_transition` | Kitchen tried to skip or reverse a status. |
| 501 | `not_implemented` | Contract route not built yet. |

Domain checks (`menu_item_*`) run only after the schema passes, and report **every** failing line so a waiter can fix the whole order at once (US-001: four items in under 45 s).

## Endpoints

| Method and path | Purpose | Story |
|---|---|---|
| `GET /api/v1/restaurants/{restaurant_id}/menu` | Menu snapshot: categories, items, prices, availability, allergen labels. No account needed. | US-001, CF-08 |
| `POST /api/v1/restaurants/{restaurant_id}/orders` | Place an order. Requires `Idempotency-Key`. | US-001 |
| `GET /api/v1/restaurants/{restaurant_id}/orders/{order_id}` | Read one order. | |
| `GET /api/v1/restaurants/{restaurant_id}/stations` | Stations a kitchen screen can choose. | US-019 |
| `GET /api/v1/restaurants/{restaurant_id}/stations/{station_id}/queue` | Authoritative open tickets for one station, oldest first. | US-019 |
| `PATCH /api/v1/restaurants/{restaurant_id}/order-lines/{order_line_id}` | One-touch status advance. | US-019 |

### Placing an order

```http
POST /api/v1/restaurants/{restaurant_id}/orders
Idempotency-Key: 6f1c2a3e-8a4b-4c1d-9e2f-0a1b2c3d4e5f

{"channel": "dine_in", "table_label": "T12",
 "lines": [{"menu_item_id": "…", "quantity": 2, "notes": "no onions"},
           {"menu_item_id": "…", "quantity": 1}]}
```

- `channel` is `dine_in` (requires `table_label`, 1–20 chars) or `takeaway`. Pickup and delivery come later (OP-02).
- `notes` is optional, 1–140 characters.
- **201** returns the created `Order` with server prices (`unit_price`, `line_total`, `total`), each line's `status` (`queued`) and a short `display_number` for staff screens. `total` is the sum of line totals; tax and service charges are not modelled yet.
- **Idempotency** (ADR-0001 H6a): the client creates one UUID per order attempt and reuses it for every retry, including retries from an offline outbox. Same key and same body → **200** with the original order, never a duplicate. Same key, different body → **409** `idempotency_key_reused`. The server stores the key with a hash of the body, scoped to the restaurant.

## Kitchen

**Line status:** `queued → preparing → ready → served`. `PATCH` sends the target status (`preparing`, `ready` or `served`). Repeating the current status returns 200 unchanged, so double taps are safe; any other jump is **409** `invalid_status_transition`. Cancelling and voiding lines are out of scope (they need manager approval and loss tracking, US-071).

**Routing:** each order line goes to the station of its menu item. The queue shows only lines for that station that are not yet `served`.

### Real-time channel

`WebSocket /ws/v1/restaurants/{restaurant_id}/stations/{station_id}` pushes JSON messages defined in [`kitchen-events.schema.json`](kitchen-events.schema.json), discriminated by `type`:

- `ticket.created`: a new ticket (with its lines) for this station.
- `order_line.status_changed`: one line changed status.

Events are **notifications only**. REST and the database are the source of truth: after connecting or reconnecting, a screen must reload `GET …/stations/{station_id}/queue`, so a missed message never loses an order (ADR-0001 flow rules). Sprint 1 runs one backend process; multi-process broadcasting is a later decision. The WebSocket route itself is not part of this PR.

## Impact on other tickets

- **SCRUM-128 (database):** UUID primary keys; `restaurant_id` on every restaurant-owned table; `NUMERIC` prices with currency; a station per menu item; order lines keep a name and unit-price snapshot; a per-restaurant `display_number`; an idempotency table storing (restaurant, key, body hash, order).
- **SCRUM-130 (backend):** implement the routes. Map `app.order_validation` results to the codes above. Note that the contract reports every failing line, while the draft validator stops at the first one.
- **SCRUM-131 / PR #9 (frontend):** raise the per-line cap from 20 to 99; keep lines separate in what is sent; treat money as strings; send an `Idempotency-Key`. Generate TypeScript types from `openapi.json` with openapi-typescript (ADR-0001) in a frontend PR.
- **SCRUM-132 (end-to-end):** exercise menu → order → station queue → status changes through these routes.

## Not covered yet

Authentication and roles (needs an ADR) · Arabic menu content (UI translation is frontend i18n) · modifiers and modifier groups · tax, service charge, discounts · LBP rounding and exchange rates · payments · pickup and delivery · order cancellation and voids · offline kitchen dispatch (H6b, deferred) · pagination and rate limits.
