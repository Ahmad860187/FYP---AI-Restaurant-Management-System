# API contract — menu, orders and kitchen (v1)

Jira: [SCRUM-129](https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-129) · Owner: Ahmad Karnib · Architecture: [ADR-0001](../architecture/ADR-0001-application-stack.md) (Accepted)

Status: **HTTP contract merged in PR #12**. SCRUM-130 implements the original six HTTP routes; implementation notes are in [backend/SCRUM-130-DRAFT.md](../../backend/SCRUM-130-DRAFT.md). SCRUM-48 adds staff authority and SCRUM-21 implements authenticated station WebSocket dispatch.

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
| Menu currency (Sidra, PR #12 review) | **One menu currency per restaurant** (USD in Sprint 1), stored on the restaurant. All menu prices and order totals use it; showing a second currency is a later, explicit feature. | Ahmad, 2026-10-18 |
| Idempotency details (Sidra) | Compare the **validated, normalized** request, not raw bytes. A rejected (422) request does **not** consume its key. Concurrent identical retries all get the one created order. A replay returns the order's **current** state. Stored as `idempotency_key` + `request_hash` columns on `orders`. | Ahmad, 2026-10-18 |
| `display_number` scope (Sidra) | **Per restaurant per business day**, starting at 1, sent as a string. The business day rolls over at **04:00** in the restaurant's timezone (default `Asia/Beirut`) so late services do not restart mid-shift. | Ahmad, 2026-10-18 |
| Allergens on kitchen tickets (Sidra) | **Snapshot** the labels on each order line when the order is placed; the kitchen sees what the guest ordered against. | Ahmad, 2026-10-18 |
| `cancelled` line status (Sidra) | **Not in the contract.** The database drops it too; it returns with a reviewed void/cancel flow (US-071). | Ahmad, 2026-10-18 |
| Money precision (Sidra) | Every amount is exactly **2 decimal places** (matches `NUMERIC(14,2)`), at most 12 whole digits. | Ahmad, 2026-10-18 |
| Item order (Sidra) | `MenuItem.sort_order` orders items within a category. | Ahmad, 2026-10-18 |
| Dine-in vs takeaway body (Theana, PR #12 review) | `POST /orders` takes two body variants discriminated by `channel`: `dine_in` (requires `table_label`) and `takeaway` (rejects it), so generated clients know the rule. | Ahmad, 2026-10-18 |
| Menu translations (SCRUM-116, US-049) | Every category and item carries `translations`: a map from interface language (`en`, `ar`, `fr`) to its translated `name` (and item `description`). **Only translated languages appear**; for any other language, and for a translation whose `description` is null, clients show the original text. The whole map comes with the menu so switching language needs no network. Order lines and kitchen tickets keep the original name. Stored in `menu_category_translations` / `menu_item_translations`. | Ahmad, 2026-10-31 |
| Staff identity and permissions | PostgreSQL server-side sessions in an HttpOnly cookie; session-bound `X-CSRF-Token` plus allowed `Origin` on mutations. Grants are checked live for the restaurant. See [ADR-0002](../architecture/ADR-0002-staff-access.md). | Full team approval confirmed by Theana, 2026-10-31 |
| Guest's stated allergens (SCRUM-39, US-010a) | Each order line may carry `allergen_requirements`: up to **14** labels of 1–50 characters, trimmed after removing invisible characters (every Unicode format character, such as zero-width and bidi controls, and the blank fillers U+034F, U+115F, U+1160, U+2800, U+3164, U+FFA0, U+1D159); a label must keep at least one visible letter, number, punctuation mark or symbol (else 422 `string_too_short`), with no control characters (422 `string_pattern_mismatch`); repeats are dropped by plain lower-casing, the same comparison the frontend uses. Optional, default `[]`; a line without them is hashed exactly as before, so orders queued offline earlier still replay. Kitchen tickets show them until the line is `served`. They are kept apart from the dish's own `allergens` and are **not** checked against them yet; blocking an unsafe dish is SCRUM-40. | Ahmad, 2026-11-15 |
| Modifiers on order lines (SCRUM-39, US-010a AC2) | The menu lists each dish's `modifiers` (`id`, `name`). An order line may send up to **10** `modifier_ids` (repeats dropped); each must be set up for that line's dish, otherwise 422 `modifier_not_found` at `["body","lines",i,"modifier_ids",j]`. The server saves them with a name snapshot and recomputes the line's `allergens` from the recipe: additions add their allergens; a removal drops one only when the dish and every sub-recipe involved are complete (SCRUM-43), so a half-entered recipe never hides an allergen. The guest's `allergen_requirements` stay separate. Modifiers **do not change the price** (no modifier price exists yet). Optional, default `[]`, hashed as before when empty. Stock deduction (SCRUM-44) uses the saved modifiers. | Ahmad, 2026-11-15 |
| Guest order receipt | Read an order using its original unpredictable `Idempotency-Key` in `Order-Receipt-Key`, or a staff session with `orders.read`. Never put receipt keys in URLs/logs. | SCRUM-48, 2026-10-31 |
| Owner questions (SCRUM-65, US-026a, part 1) | A fixed catalog of read-only metric functions, each with a typed parameter schema. A future language model may only pick one and fill its parameters; it never writes SQL and never names the restaurant, which always comes from the session's membership. Figures are exact decimal strings per currency; no data gives `status: "unavailable"`, never a zero. See [Owner questions](#owner-questions-safe-metrics-scrum-65). | Ahmad, 2026-11-21 |

The conventions below are the merged interface. Changes follow the review process below.

## Changing the contract

1. Edit the schemas or routes in `backend/app/`.
2. From `backend/`: `python -m app.contract_export` (rewrites both JSON files).
3. Run `python -m ruff format --check .`, `python -m ruff check .` and `python -m pytest`; commit code and regenerated files together.
4. A breaking change to a merged contract needs its own Jira-linked PR and a note to every consumer (frontend, tests, other owners).

## Conventions

- **Base path** `/api/v1`. Health stays at `/health`.
- **Tenancy:** restaurant resources live under `/restaurants/{restaurant_id}`; session/password routes live under `/staff`. Every restaurant-owned row carries `restaurant_id`, and staff authority requires active membership and current permission grants for that restaurant (ADR-0002).
- **Identifiers** are UUID strings.
- **Timestamps** are timezone-aware RFC 3339 instants, always serialized in **UTC with a `Z` suffix** (e.g. `2026-10-18T12:00:00Z`). Naive datetimes are rejected by the models, so no timestamp can leave the server without a timezone. Business-day logic (e.g. `display_number`) uses the restaurant's timezone.
- **Money** is `{"amount": "12.50", "currency": "USD"}`: an exact decimal **string** with exactly 2 decimals plus an ISO 4217 code (`USD` or `LBP`). The models themselves reject negative, `NaN`, infinite and over-precise amounts. The server computes all prices and totals with `Decimal`; requests never contain prices (request bodies reject unknown fields).
- **Errors** always use one envelope: `{"code": "...", "message": "...", "details": [{"location": [...], "code": "...", "message": "..."}]}`. Clients branch on `code`, never on `message`. Locations are field paths such as `["body", "lines", 0, "quantity"]`; the body-variant tag (`dine_in`/`takeaway`) is not part of them.

### Error codes

| HTTP | `code` | When |
|---|---|---|
| 422 | `validation_error` | Request breaks the schema. **All** schema problems are listed together (e.g. a missing dine-in `table_label`, bad line quantities and a missing `Idempotency-Key` in one response); `details[].code` is the Pydantic error type (e.g. `greater_than_equal`, `missing`, `extra_forbidden`). Only a missing or unknown `channel` stops body checks early, because the variant cannot be chosen. |
| 422 | `menu_item_not_found` | A line references no item of this restaurant. One detail per failing line at `["body", "lines", i, "menu_item_id"]`. |
| 422 | `menu_item_unavailable` | A line references an unavailable item (US-001). Same location rule. |
| 404 | `restaurant_not_found`, `order_not_found`, `station_not_found`, `order_line_not_found`, `not_found` | Resource or route does not exist. |
| 409 | `idempotency_key_reused` | Same `Idempotency-Key` sent with a different body. |
| 409 | `invalid_status_transition` | Kitchen tried to skip or reverse a status. |
| 401 | `authentication_required`, `invalid_credentials` | Missing/expired staff session or invalid login/password. Cookie-less probes return 401 without creating audit rows. |
| 403 | `permission_denied`, `csrf_failed`, `origin_rejected` | Active staff lacks a grant, mutation CSRF token is invalid, or Origin is not explicitly allowed. |
| 409 | `owner_protected`, `login_unavailable` | Attempt to modify a protected owner membership, or enroll an unavailable login. |
| 409 | `stale_version` | Role permissions changed since the displayed version; reload and retry. |
| 429 | `login_throttled` | Ten failed logins per account, or five failed current-password checks per user, in a fifteen-minute window. Login success clears the login counter; no shared host bucket is used. |
| 503 | `audit_unavailable` | Required audit persistence failed; the action is refused. |
| 409 | `price_missing` | No current price exists for the requested menu item. |
| 422 | `discount_reason_unknown` | The discount's `reason_id` is not one of the restaurant's active reasons (US-003a). Located at `["body", "reason_id"]`. |
| 422 | `discount_too_small` | A percentage discount rounds to `0.00` on this bill. |
| 409 | `discount_exceeds_total` | The discount is more than the guest still owes. |
| 409 | `bill_closed` | The bill is already settled (balance is zero); no more payments or discounts. |
| 409 | `payment_exceeds_balance` | A card payment above the balance. Cash may exceed it; the change is recorded. |
| 409 / 404 | `exchange_rate_not_set` | A payment in the bill's other currency (409), or a rate read (404), before any rate is set. |
| 422 | `payment_too_small` | The payment converts to less than one cent in the bill's currency. |
| 422 | `period_in_future` | A metric's period starts after the restaurant's current business day. |

Domain checks (`menu_item_*`) run only after the schema passes, and report **every** failing line so a waiter can fix the whole order at once (US-001: four items in under 45 s). The SCRUM-130 adapter retains request order in details, including repeated items. For mixed failures it uses the first failing line's top-level code; inspect each detail for the full set of reasons. A known item without an open price in the restaurant's menu currency is unavailable for ordering and omitted from the priced menu. The existing database's non-blank dine-in table-label constraint is reported through `validation_error` before writing.

## Endpoints

| Method and path | Purpose | Story |
|---|---|---|
| `GET /api/v1/restaurants/{restaurant_id}/menu` | Menu snapshot: categories, items, prices, availability, allergen labels and translations. No account needed. | US-001, CF-08, US-049 |
| `POST /api/v1/restaurants/{restaurant_id}/orders` | Place an order, from a waiter or a guest's phone at the table. No account needed. Requires `Idempotency-Key`. | US-001, US-019b |
| `GET /api/v1/restaurants/{restaurant_id}/orders/{order_id}` | Read one order: `orders.read` or matching `Order-Receipt-Key`. | |
| `GET /api/v1/restaurants/{restaurant_id}/stations` | Stations a kitchen screen can choose; `kitchen.read`. | US-019 |
| `POST /api/v1/restaurants/{restaurant_id}/orders/{order_id}/table-incidents` | Log one `service_request` or `remake` against today's open dine-in bill. Requires `orders.create`, CSRF/Origin and an `Idempotency-Key`. | SCRUM-105 |
| `GET /api/v1/restaurants/{restaurant_id}/service-alerts` | Checks open dine-in visits and lists today's warnings for the on-duty manager, or for any eligible caller when nobody has clocked in. Requires `orders.read`, `kitchen.read` and `staff.schedule.manage`. | SCRUM-105 |
| `POST /api/v1/restaurants/{restaurant_id}/service-alerts/{alert_id}/action` | Record the suggested action or `other`. Requires the same duty eligibility, grants and CSRF/Origin. The first action is retained. | SCRUM-107 |
| `GET /api/v1/restaurants/{restaurant_id}/stations/load` | Each station's open items against its measured normal level: `learning`, `normal` or `overloaded` with the tables affected and the expected delay; `kitchen.read`. | SCRUM-108 |
| `GET /api/v1/restaurants/{restaurant_id}/stations/{station_id}/queue` | Authoritative open tickets for one station, oldest first; `kitchen.read`. | US-019 |
| `PATCH /api/v1/restaurants/{restaurant_id}/order-lines/{order_line_id}` | One-touch status advance; `kitchen.update` plus CSRF/Origin. | US-019 |
| `PUT /api/v1/restaurants/{restaurant_id}/menu-items/{menu_item_id}/default-prep-time` | Set or clear a dish's default preparation time (`minutes`, 1–240, or `null`). Requires `kitchen.prep_time.manage` plus CSRF/Origin. 404 `menu_item_not_found`. | SCRUM-145 |
| `PUT /api/v1/restaurants/{restaurant_id}/menu-items/{menu_item_id}/availability` | Set `status` to `unavailable` with a `reason` (`sold_out`, `missing_ingredient`, `equipment`, `other`) and optional `note` (up to 140 characters), or `available` to restore the dish. Repeating the same status preserves history. `kitchen.update` plus CSRF/Origin. 404 `menu_item_not_found`. | SCRUM-38 |
| `POST /api/v1/staff/session` | Sign in; allowed Origin required. Returns session metadata and CSRF token, sets session cookie. | US-014 |
| `GET /api/v1/staff/session` | Restore current session and CSRF token. | US-014 |
| `DELETE /api/v1/staff/session` | Sign out; session, CSRF and Origin required. | US-014 |
| `PUT /api/v1/staff/password` | Change own password and revoke all sessions; current password, CSRF and Origin required. | US-014 |
| `GET /api/v1/restaurants/{restaurant_id}/staff/access` | Current member's effective grants. | US-014 |
| `GET /api/v1/restaurants/{restaurant_id}/staff/roles` | List roles; owner only. | US-014 |
| `PUT /api/v1/restaurants/{restaurant_id}/staff/roles/{role_id}/permissions` | Versioned role grant replacement; owner only, CSRF/Origin. | US-014 |
| `GET /api/v1/restaurants/{restaurant_id}/staff/memberships` | List members; owner only. | US-014 |
| `POST /api/v1/restaurants/{restaurant_id}/staff/memberships` | Create staff account and membership; owner only, CSRF/Origin. | US-014 |
| `PATCH /api/v1/restaurants/{restaurant_id}/staff/memberships/{membership_id}` | Change role/active status; owner only, CSRF/Origin. | US-014 |
| `GET /api/v1/restaurants/{restaurant_id}/staff/access-events` | Owner-visible restaurant audit events; paginated with `offset`. | US-014 |
| `PUT /api/v1/restaurants/{restaurant_id}/menu-items/{item_id}/price` | Change future price; `menu.prices.update`, CSRF/Origin. | US-014 |
| `GET /api/v1/restaurants/{restaurant_id}/reports/order-count` | Factual order count; `reports.read`. | US-014 |
| `GET /api/v1/restaurants/{restaurant_id}/bills` | Today's bills (current business day), newest first, with what each owes; `orders.read`. | US-002 |
| `GET /api/v1/restaurants/{restaurant_id}/orders/{order_id}/bill` | One bill: lines, subtotal, discounts and what is owed; `orders.read`. | US-002 |
| `GET /api/v1/restaurants/{restaurant_id}/discount-reasons` | The restaurant's active discount reasons; `discounts.apply`. | US-003a |
| `POST /api/v1/restaurants/{restaurant_id}/orders/{order_id}/payments` | Take a cash or card payment in USD or LBP; `orders.create`, CSRF/Origin and `Idempotency-Key`. Returns the bill with its new balance; it closes only at zero. | US-002a |
| `GET /api/v1/restaurants/{restaurant_id}/exchange-rate` | Current LBP-per-USD rate; `orders.read`. | US-002a |
| `PUT /api/v1/restaurants/{restaurant_id}/exchange-rate` | Set a new rate; `menu.prices.update`, CSRF/Origin. Past payments keep their stored rate. | US-002a |
| `POST /api/v1/restaurants/{restaurant_id}/orders/{order_id}/discounts` | Give a discount (`percent` or `amount`) with a mandatory reason; `discounts.apply`, CSRF/Origin and `Idempotency-Key`. The server computes the amount. | US-003a |
| `GET /api/v1/restaurants/{restaurant_id}/insights/metrics` | Catalog of safe metrics: name, description and JSON Schema of parameters, plus today's business date; `reports.read`. | US-026a |
| `POST /api/v1/restaurants/{restaurant_id}/insights/metrics/query` | Compute one metric with the interpretation it used and its evidence; `reports.read`, CSRF/Origin. Read-only; audited as `reports.read`. | US-026a |
| `GET /api/v1/restaurants/{restaurant_id}/insights/brief` | Completed-day figures, prep, previous-shift warnings and price rises. Accepts the notice's optional `shift_id`. Returns the price window and `price_evidence_brief_id`. Requires `brief.read`, granted to Kitchen, Head Chef and Manager by default. | US-027a |
| `GET /api/v1/restaurants/{restaurant_id}/insights/brief/notice` | A brief notice for the signed-in member's published shift during the hour before it starts; `brief.read`, no-store. | US-027a |
| `GET /api/v1/restaurants/{restaurant_id}/insights/brief/price-evidence` | Pages price rises in the current brief or the original window sent with `brief_id`, `since` and `until`. Historical ranges outside the brief require `reports.read`. Returns `starts_at` and `ends_at`. Reads and access denials are audited. | US-028 |
| `GET /api/v1/restaurants/{restaurant_id}/insights/brief/daily-sales-evidence` | Orders behind one completed-day sales finding and its historical comparison; `reports.read` (order-level sales), no-store, audited. | SCRUM-72 |
| `GET /api/v1/restaurants/{restaurant_id}/insights/brief/demand-evidence` | Matching-weekday counts and paged contributing orders for one forecast daypart. Use the brief’s prep `business_date` and `today` (as `as_of`); `brief.read`, no-store, audited. | SCRUM-72 |
| `GET /api/v1/restaurants/{restaurant_id}/insights/brief/prep-evidence` | Paged orders and stockout exclusions for a brief dish and daypart, using the brief’s reference date and its zero-booking assumption; `brief.read`, no-store, audited. | SCRUM-72 |
| `GET /api/v1/restaurants/{restaurant_id}/insights/daily-findings` | The latest completed business day's findings shared by the brief and Daily suggestions. Requires `reports.read` and returns `Cache-Control: no-store`. | SCRUM-147 |
| `GET /api/v1/restaurants/{restaurant_id}/insights/suggestions/outcomes` | Approval-month report for approved actions, with signed observed margin differences by currency. Defaults to the current business month; `month=YYYY-MM` selects another. `reports.read`, no-store, audited. | SCRUM-149 |
| `GET /api/v1/restaurants/{restaurant_id}/insights/price-changes/{approval_id}/effect/orders` | Paginated counted orders, dates and dish quantities for `window=before` or `after`, with the full quantity for that window. `reports.read`, no-store, audited. | SCRUM-149 |
| `GET /api/v1/restaurants/{restaurant_id}/insights/suggestions` | Up to three actions with an estimated effect, the assumption behind it, supporting figures and source references. The read requires `reports.read`. | SCRUM-148 |
| `POST /api/v1/restaurants/{restaurant_id}/insights/suggestions/{suggestion_id}/decision` | Owners can decide in this release. Managers with `reports.read` can view the list. A price approval also requires `menu.prices.update`. Decisions are append-only and retries return the first decision. Requires a staff session, Origin and CSRF. | SCRUM-148 |
| `GET /api/v1/restaurants/{restaurant_id}/insights/prep-suggestions/evidence` | Orders, booking input and stockout exclusions for a single dish and daypart; `kitchen.read`, no-store, audited. | SCRUM-72 |
| `GET /api/v1/restaurants/{restaurant_id}/staff/payroll/evidence` | Published shifts and clock punches behind one payroll row; `staff.payroll.read`, no-store, audited. | SCRUM-72 |
| `POST /api/v1/restaurants/{restaurant_id}/insights/ask` | Ask in plain language (English, Arabic, Arabizi, French). The model picks one metric and words the answer; the server fills every figure and adds a `basis` sentence (branch, period, filters). `reports.read`, CSRF/Origin; audited as `reports.read`. Returns 200 with `status: "unavailable"` when AI cannot answer. The owner screen is `#/ask` (SCRUM-67). | US-026a |
| `GET /api/v1/restaurants/{restaurant_id}/insights/giveaways` | What was given away in a period, in money and as a share of gross sales, by reason, by service and by item. Discounts only for now; voids, comps and refunds are `not_recorded`. `reports.read`; read-only, `no-store`; audited as `reports.read`. The owner screen is `#/giveaways`. | US-038 |
| `GET /api/v1/restaurants/{restaurant_id}/insights/giveaways/discounts` | The discounts behind a giveaway figure, paged, with the sum of all of them; optional `reason_id` and `service`. `reports.read`; read-only, `no-store`. | US-038 |
| `GET /api/v1/restaurants/{restaurant_id}/insights/giveaways/item-shares` | The line shares behind a giveaway figure by item, paged, with the sum of all of them; optional `menu_item_id` or `unallocated=true`. `reports.read`; read-only, `no-store`; audited. | US-038 |
| `GET /api/v1/restaurants/{restaurant_id}/insights/price-rises` | Ingredient cost rises above the restaurant's tolerance, newest first, each with the dishes affected; `reports.read`. Read-only, `no-store`; audited as `reports.read`. Backend only: no screen calls it yet. | US-036a |
| `GET /api/v1/restaurants/{restaurant_id}/supplier-invoices/ingredients` | List ingredients, base units and the restaurant’s costing currency. Owner only (`staff.manage`). `Cache-Control: no-store`. | SCRUM-72 |
| `POST /api/v1/restaurants/{restaurant_id}/supplier-invoices/preview` | Compare current and proposed ingredient costs without saving. Owner only (`staff.manage`), CSRF/Origin and `Cache-Control: no-store`. | SCRUM-72 |
| `POST /api/v1/restaurants/{restaurant_id}/supplier-invoices` | Confirm a supplier invoice and record its ingredient costs. Owner only (`staff.manage`), CSRF/Origin and `Idempotency-Key`. `Cache-Control: no-store`. | SCRUM-72 |
| `GET /api/v1/restaurants/{restaurant_id}/insights/margin-losers` | Dishes ranked by margin lost between the start and end of the period times dishes sold, with the cost changes behind each; dishes without a known margin listed apart. `reports.read`, no-store, one snapshot; audited as `reports.read`. Backend only: no screen calls it yet. | US-037a |
| `GET /api/v1/restaurants/{restaurant_id}/insights/margin-losers/{menu_item_id}/suggestion` | For a dish on that list: the price that restores its margin, the margin restored, a break-even and the expected effect on demand with its 95% range, from the dish's own price history. `reports.read`, no-store, one snapshot; audited. Never changes a price. Backend only. | US-037b |
| `POST /api/v1/restaurants/{restaurant_id}/insights/margin-losers/{menu_item_id}/suggestion/approve` | The owner approves a price explicitly (the suggestion or another); applied like any price change and recorded for measuring. `menu.prices.update`, CSRF/Origin, no-store. | US-037c |
| `GET /api/v1/restaurants/{restaurant_id}/insights/price-changes/{approval_id}/effect` | Margin per open day before and after an approved price change, with a 95% range; `measuring` until its window is complete. `reports.read`, no-store, one snapshot; audited. | US-037c |

### Daily Suggestions (SCRUM-148)

Daily Suggestions uses the latest published sales findings, recorded margin losses,
upcoming prep targets and active table warnings. The figures describe conditional sales or
margin recovery, ingredient cost per extra portion, or delay above the usual wait. The
business date uses the restaurant's timezone. Declines suppress the action until the
underlying facts change. A conflicting decision or a stale suggestion returns `409`.
Each decision is archived with the owner and the proposal's supporting facts. Staff
follow up on manual actions. For a proposal with `price_change`, the approval request
must include the exact displayed `confirmed_price`. The change uses the shared menu price,
and the decision returns the `price_approval_id` for measuring its effect. The decision,
price and audit events commit together. The API refuses stale confirmations.

### Placing an order

```http
POST /api/v1/restaurants/{restaurant_id}/orders
Idempotency-Key: 6f1c2a3e-8a4b-4c1d-9e2f-0a1b2c3d4e5f

{"channel": "dine_in", "table_label": "T12",
 "lines": [{"menu_item_id": "…", "quantity": 2, "notes": "no onions"},
           {"menu_item_id": "…", "quantity": 1}]}
```

- `channel` selects the body variant: `dine_in` requires `table_label` (1–20 chars); `takeaway` must not send one. Pickup and delivery come later (OP-02).
- `notes` is optional, 1–140 characters.
- Dine-in clients can send `expected_total` with the reviewed `amount` and `currency`. The server computes the order from current menu prices. A mismatch returns **409** `order_price_changed` without creating an order or consuming its key. Refresh the menu and review the updated total before submitting again. A replay of the original order returns the saved prices.
- **201** returns the created `Order` with server prices (`unit_price`, `line_total`, `total`, all in the restaurant's menu currency), each line's `status` (`queued`) and its `display_number`. `total` is the sum of line totals; tax and service charges are not modelled yet.
- **Idempotency** (ADR-0001 H6a): the client creates one UUID per order attempt and reuses it for every retry, including retries from an offline outbox.
  - Same key and same body → **200** with the order's **current** state (line statuses may have moved on), never a duplicate.
  - Same key, different body → **409** `idempotency_key_reused`.
  - "Same body" means the canonical JSON of the **validated** request (including `expected_total` when supplied, with sorted keys), so whitespace and key order never cause a false 409.
  - A request rejected with 422 does **not** consume the key; the client can fix it and retry with the same key.
  - Concurrent retries with one key all receive the single created order (the unique `(restaurant_id, idempotency_key)` makes the second insert fail and the server re-reads).

## Kitchen

**Line status:** `queued → preparing → ready → served`. `PATCH` sends the target status (`preparing`, `ready` or `served`). Repeating the current status returns 200 unchanged, so double taps are safe; any other jump is **409** `invalid_status_transition`. Cancelling and voiding lines are out of scope (they need manager approval and loss tracking, US-071).

**Routing:** each order line goes to the station of its menu item. The queue shows only lines for that station that are not yet `served`. Ticket lines carry the allergen labels **captured when the order was placed**, so a menu edit during service never changes what the kitchen sees for an existing order. They also carry the guest's `allergen_requirements` for that line, which stay on the ticket in every state until the line is served (SCRUM-39). Ticket lines also list the line's `modifiers` in the order chosen, and their `allergens` already include the modifiers' effect.

**Start times (SCRUM-145):** each line not started yet carries `start_at`, when to start it so the order's lines across all stations are ready together. A dish's usual time is the median of its started-to-ready times over the last 30 days. With fewer than 5 of them, the head chef's default for the dish is used (10 minutes when none is set) and `start_time_estimated` is true. The plan is computed on every queue read: a started line is expected ready at its start plus its usual time, a line not started can be ready at the earliest now plus its usual time, the order's target is the latest of those, and each line not started starts at the target minus its usual time. Start times are advice only; any line can be started at any time.

Owners and the default Head Chef role can edit prep-time defaults. Owners can grant `kitchen.prep_time.manage` to a customized role in Staff. The upgrade grants it to existing Head Chef roles with the original grant set. Saved edits are audited.

**Table warnings (SCRUM-105):** an outstanding line is late when its whole minutes past order placement exceed the dish's rounded-up 90th-percentile wait across at least 20 served lines in the past 30 days. For service requests and remakes, staff use **Bills → Table service** to record events against an open dine-in bill, including after food is served. Logging an event only records the incident. Incident thresholds start at one request or zero remakes. After 20 completed dine-in bills with telemetry coverage in the past 30 days, the threshold is the greater of that starting value and the restaurant's 90th-percentile count per bill. A visit is flagged when its count exceeds the threshold.

The current visit runs back from the latest order at a table through overlapping food service and earlier unpaid bills with incidents. The incident count includes every open bill at the table, even if the food on an earlier bill was served before dessert was ordered. Paid and fully discounted bills are closed to new incidents. The visit receives at most one warning, even if another signal later qualifies. If both a wait and an incident qualify, the warning describes the incident. A later party at the same table can receive its own warning after the earlier visit clears.

Polling from the Alerts screen detects warnings under a restaurant/business-day lock. The longest continuously clocked-in eligible manager is designated during overlapping punches. Outstanding warnings are visible to the next designated manager so they can be acted on at handoff. If nobody is clocked in, authorized managers share the alert list and can act. Warnings created in that fallback have no assigned recipient.

**Capped warnings (SCRUM-106):** at most five table warnings per service, with incidents first and waits ordered by excess wait. In the restaurant's timezone, morning runs 04:00–12:00, lunch 12:00–17:00, and evening 17:00–04:00 the next day. Each service includes its start and excludes its end. The Alerts list shows warnings from the whole business day, so it can contain more than five. When at least 3 tables and at least half of the tables with a known wait baseline are waiting longer than normal, a service-wide note covers wait-only warnings. Incident warnings still draw from the same service's cap. The note is currently recorded once per business day and returned only while a slowdown is present. If a later service also slows down, the note still shows the first slowdown's timestamp for that business day. `not_notified` counts visits without their own warning at that check.

**Recording an action (SCRUM-107):** the warning card's suggested action is a button; one tap records it as done, and "Handled another way" records `other`. The record (action, time and the staff account) is stored on the visit's warning and returned with it, so the card then shows what was done and when.

**Station load (SCRUM-108):** a station's normal level is the 90th percentile (an actual count, never a fraction) of how many of its lines were open (arrived, not yet ready) each time a line reached it in the last 30 days. Open items count only lines on orders of the current business day, so an unbumped ticket from an earlier day is not load. With fewer than 50 finished lines in that window the station is `learning` and raises no warning. Above its normal level it is `overloaded`; the expected delay follows Little's law, `(open − normal) × median arrival-to-ready time ÷ normal`, rounded up to whole minutes. The manager's `#/alerts` screen checks every 15 seconds and shows one warning per overloaded station.

### Real-time channel

`WebSocket /ws/v1/restaurants/{restaurant_id}/stations/{station_id}` pushes JSON messages defined in [`kitchen-events.schema.json`](kitchen-events.schema.json), discriminated by `type`:

- `ticket.created`: a new ticket (with its lines) for this station.
- `order_line.status_changed`: one line changed status.

Events are **notifications only**. REST and the database are the source of truth: after connecting or reconnecting, a screen must reload `GET …/stations/{station_id}/queue`, so a missed message never loses an order (ADR-0001 flow rules). Sprint 1 runs one backend process; multi-process broadcasting is a later decision.

SCRUM-21 publishes `ticket.created` only after the order commits, never on an
idempotent replay. Each station's notification contains only that order's lines
for that station; publication reads only the new order rather than its entire
station backlog. The bounded per-connection queue holds 100 notifications; an
overflow or publication failure drops a notification, never a committed order.
SCRUM-37 publishes `order_line.status_changed` after the status transaction commits; the display reconciles over REST.
When a line is started, the same event also goes to every other station with an open
line in that order, because the start moves their start times (SCRUM-145).

The same-origin connection requires the staff session cookie, an explicitly
allowed Origin, active restaurant membership and `kitchen.read`. No receipt key
or token is accepted in its URL. Origin, session, grants and station scope are
checked at handshake and once per second while connected; failed rechecks close
with policy code 1008. The one-second recheck deliberately keeps live revocation
prompt; each screen currently incurs a session last-seen update and grant lookup
per second. Reducing that interval requires accepting a longer revocation window.
Production uses HTTPS/WSS and the secure session cookie. Vite proxies `/ws` during
local development. The station display is delivered separately in SCRUM-36.

## Owner questions: safe metrics (SCRUM-65)

Part 1 is the deterministic layer only: no language model, prompt or key. The body of
`POST …/insights/metrics/query` is discriminated by `metric`:

| `metric` | Extra parameters | Rows |
|---|---|---|
| `sales_summary` | `channel` | One per currency: orders, gross sales, discounts, net sales, average order value. |
| `sales_breakdown` | `by` (`hour` or `weekday`), `channel` | One per hour (restaurant time) or weekday (business day) and currency: orders, net sales; weekdays also count their business days. |
| `top_dishes` | `limit` (1–20, default 5), `channel` | Dishes by quantity sold, with sales per currency (before order discounts). |
| `sold_out_time` | none | Dishes marked sold out: times and hours inside the period. |
| `sales_change` | `compare_to` (a period), `limit` (1–5, default 2), `channel` | Why net sales changed between two periods (SCRUM-143): per currency a total row, then its main contributors by channel, time of day and dish. See below. |
| `operating_change` | `figure` (`food_cost`, `waiting_time`, `waste`), `compare_to`, `limit`, `channel` | Ingredient cost of sold dishes, order-to-served waits, or unavailable waste observations. |

- **Period:** business days, each 04:00 to 04:00 in the restaurant's timezone (`Asia/Beirut`). Give one of `preset` (`today`, `yesterday`, `this_week`, `last_week`, `last_7_days`, `this_month`, `last_month`), `weekday` (the most recent *completed* one; `weeks_back` goes further) or `start_date` with an optional inclusive `end_date` (at most 366 days). With none, the last 7 complete business days are used and `defaults_applied` says so.
- **Interpretation** (AC1, AC2): restaurant id and name (one restaurant is one branch), timezone, the period as dates and UTC instants with a sentence such as `last week = Mon 9 Nov 2026 to Sun 15 Nov 2026 (business days run 04:00 to 04:00 Asia/Beirut)`, the filters, `defaults_applied` and `notes` (e.g. today still in progress).
- **Figures:** each row has `measures` of `{name, value, unit}`; `value` is an exact decimal string and `unit` is `USD`, `LBP` or a count unit. Currencies are never added together. Averages round half up to the cent.
- **No data:** `status: "unavailable"` with `unavailable: {code: "no_data", message}` and no rows, never a zero. When a `channel` filter was set, the message names it (no orders matched it) instead of saying nothing was sold.
- **Evidence:** tables read, record kind, record count, up to 50 record ids, and `recompute`: the same body with the period as explicit dates. This minimal shape will be aligned with the shared finding format of SCRUM-72.
- The model layer never forwards the restaurant name or record ids to the model provider ([ADR-0004](../architecture/ADR-0004-runtime-ai-model.md) Rule 3); they are for the screen and for checking.

### Why a number changed (SCRUM-143)

The owner Ask screen opens source evidence from the total and contributor rows for net sales, recorded ingredient cost and waiting time. The drawer pages current records for both periods by row key.

- **Food cost:** `figure: food_cost` uses historical stock deductions linked to sold order lines and the ingredient unit cost effective at sale. Costs exclude purchasing spend, waste and overhead. Missing sale deductions or price history can make a comparison unavailable, including for synthetic orders generated without stock movements. Source orders include the quantities, unit prices and ledger record IDs behind their cost.
- **Waiting time:** `figure: waiting_time` measures time from order placement to each line’s first recorded served event. Its contributor rows are weighted portions of the difference in mean wait, grouped by station, dish, two-hour band or channel. Each grouping is a separate view of the same change. Source lines carry placement and service times, the measured wait and their weighted portion of the row.
- **Waste:** `figure: waste` returns `unavailable` with an explanation and no figures until SCRUM-47 records actual waste.
- **Ask wording:** Food cost, waiting time and waste comparisons use server-written answers in English, Arabic or French. The comparison tool catalog changes require another official ADR-0004 Rule 6 run before enabling the model.

For `sales_change` specifically:

- **Periods:** `period` is explained; `compare_to` defaults to the same number of business days just before (with `period.weekday`, the same weekday one week earlier), said in `defaults_applied`. Overlap is `422 compare_overlaps`, a comparison after the period `422 compare_after_period`, a future start `422 period_in_future`. Both periods must have the same number of days (`422 compare_length_differs`), except a month or month so far against a whole month, where the longer one is cut to the shorter one's days from the 1st. **Same length of time:** when the period includes today, both periods are counted up to the same time of day (orders placed later on the compared days are left out), so the hours today has not had yet are never a cause; both cases are said in `defaults_applied`. `interpretation.period`, `evidence.recompute` and the evidence page's `period_complete` report the business days actually counted (1–30 October against September), and the "counted up to" note appears only when today was cut at the time it is now. `filters.compared_with` holds its dates (`2026-11-09..2026-11-15`); `evidence.recompute` pins both periods.
- **Split:** per currency, from the same orders as `sales_summary`. Each order's net sales go to its channel, its two-hour band of restaurant time (`20:00-22:00`) and its dishes (line sales before discounts) plus one `Discounts` contributor, so each split adds up exactly to the change. A split is listed only when its largest contributor moving the same way as the total explains at least 40% of the change **and** grew or fell at least 15 points faster than the rest of that split (so a channel with 90% of sales can still be the cause, while one that only moved with everything else is not). Then up to `limit` contributors moving the same way that each stand out the same way, largest first (ties by label), and up to `limit` contributors moving the other way whose size is at least 40% of the change (negative `share_of_change_percent`).
- **Rows:** `Net sales` (`total:USD`: `before`, `after`, `change`, `change_percent` unless `before` is 0), then contributors (`channel:takeaway:USD`, `hour:20:USD`, `dish:<menu item id>:USD`, `discounts:USD`) with `before`, `after`, `change`, `share_of_change_percent` and `points` (change as a percentage of the earlier net sales: "explains 8 of the 12 points"). Changes are signed; percentages round half up.
- **No single cause (AC3):** only the total row, a note and `filters.explained: "no"` (`partly` when currencies differ) when a period has fewer than 5 orders, the change is under 3%, or no split stands out as above. When some splits stand out, only those splits' contributors are listed; the others are left out rather than shown as causes. No orders in either period: `unavailable`.
- **Staff (AC4):** never a split; noted "Staff are never compared or ranked." A station split is a follow-up (it would repeat the Discounts contributor).
- **No invented cause (AC3):** when `explained` is not `yes`, the ask endpoint never lets the model word the answer; the server's fixed sentence says the data does not show a single cause. An explained change is worded by the model from the rows only (no order, dish or restaurant ids).
- **Evidence (AC2):** `POST …/insights/evidence?contributor=<row key>` with the result's `recompute` pages the orders of both periods behind that row (`total:USD` = all), each with `values.period` (`explained` or `compared`), gross, discounts and net, and `values.contributor_amount`: that order's own part of the row (its lines of the dish, its discount, or its net sales), so the row's `before` and `after` add up exactly from its records. Unknown key: `422 evidence_contributor_unknown`; on another metric: `422 evidence_contributor_filter`. The 31-business-day cap applies to each period.
- **Asking:** "why did sales drop", "than last week" choose `sales_change`. Change placeholders carry their sign (`{{r1.change}}` = `-150.00 USD`); a reply with a sign or bare number is rejected. Fixed sentence: *Mon 16 Nov 2026 to Sun 22 Nov 2026 compared with Mon 9 Nov 2026 to Sun 15 Nov 2026: net sales went from 1200.00 USD to 1050.00 USD (-150.00 USD, -12.50%). Main contributors by channel: Takeaway -100.00 USD (66.67% of the change); by time of day: 20:00-22:00 -80.00 USD (53.33%); by dish: Burger -60.00 USD (40.00%).* A contributor moving the other way follows its split (", moving the other way Dine-in -80.00 USD (-400.00%)"), and a share above 100% adds "A share above 100% means other parts moved the other way." Without a cause: "…; the data does not show a single cause for the change."
- **Checked by** planting five known causes in synthetic orders (lost takeaway orders, an evening rush, a lost dish, a discount surge, lost evening takeaway chicken): the planted contributor tops its split 7 of 7 times.

### Asking in plain language (SCRUM-65 part 2, ADR-0004)

**Scope.** The endpoint is SCRUM-65 part 2. The owner screen is `#/ask` (SCRUM-67): it sends only `{"question"}` (the server detects the language), shows `text` as sent, the `basis` and interpretation, the figure rows, and a translated explanation for every `unavailable_reason`, `not_supported_reason` and `no_data` result. The backend covers SCRUM-66 AC3 (a question the data cannot answer gets no number, and the answer names what is missing; see **Missing data** below; the screen shows that sentence), and answers in Arabic, English or French for SCRUM-67 AC4, including fixed responses, and covers part of SCRUM-144 (AC2: Arabizi questions are answered in Arabic). Voice notes and asking the owner to confirm an unclear question (SCRUM-144 AC1, AC3) are not done.

**AI is off by default** (`AI_ENABLED=false`). Turn it on only after the ADR-0004 Rule 6 quality test (60 team-written questions, run by hand against the real model) has passed; that test is not part of this endpoint's PR.

`POST …/insights/ask` with `{"question": "…"}` (1–500 characters). Claude Haiku 5.5 (`claude-haiku-5-5`) is called from the backend only, at most twice per question:

1. **Choose:** the model gets the question (phone numbers and emails removed), the catalog above, today's business date, the timezone and the currency. It picks one metric and its parameters, or says the question is not supported (outside the catalog, personal data, another restaurant or branch, or a change request). It never sees the restaurant's id or name; the server runs the metric for the session's restaurant. A question about another restaurant or branch is answered `not_supported` (`other_restaurant`), never with this restaurant's figures; arguments the catalog rejects give `not_understood`.
2. **Word:** the model gets the aggregated rows (dish names, hours, weekdays, figures) and writes 1–3 sentences that refer to the period and every figure through placeholders such as `{{period}}`, `{{r1.net_sales}}` and, for a filter holding a number such as the top-dishes limit, `{{filter.limit}}`. The server fills them in. The reply is rejected, and the server's fixed sentence used instead (`worded_by: "server"`), when it has an unknown placeholder, any number (any script) outside placeholders (not even one equal to a filter value or typed in the question), a placeholder joined to a digit, a separator, a sign or another placeholder, or an invisible format character.

The response is `AskAnswer`: `status` (`answered`, `not_supported`, `unavailable`), `text`, `language` (the language of `text`: English, Arabic (including Arabizi), or French, including fixed replies), `worded_by` (`model` or `server`), the reason when not answered, `missing`, `basis` and `result`. `basis` is set on every answered response, whoever worded the text: the server's sentence naming the branch, the period as dates with how it was read, the filters and any default used (AC1, AC2), also for a period that has not started yet. `result` is the full metric result with its interpretation, rows and evidence for the chart and table.

**Missing data** (SCRUM-66 AC3). With `not_supported_reason: not_in_catalog` the model also picks, from a fixed list, the kind of data the question needs; free text from the model is never kept or shown, and an unknown or absent kind becomes `other`. The answer then carries `missing: {kind, recorded}` and its fixed sentence names that data, with no figure. `recorded: true` means the system records the data but questions about it cannot be answered yet: `food_cost` (ingredients, recipes, ingredient cost changes), `stock` (stock movements), `payments` (payment methods and tips), `discount_reasons` (discounts by reason), `kitchen_times` (kitchen status history). `recorded: false` means no table holds it: `guest_feedback`, `reservations`, `labour` (staff hours, labour cost, payroll), `delivery_platforms`, `weather_events`, `competitor_prices`, `marketing`, and `other`, which keeps the general sentence. `missing` is null for every other reason. A metric with no rows is different: the answer is `answered` with `result.status: unavailable` (`no_data`) and a message saying what is missing for that period, never a zero.

**Unavailable** (HTTP 200, `status: "unavailable"`, a fixed sentence and `unavailable_reason`): `disabled` (AI is off, no key, or `ANTHROPIC_CUSTOM_HEADERS` is set in the backend environment), `daily_limit` (50 questions per restaurant per business day, 04:00 to 04:00), `budget` (this month's recorded AI cost reached the server cap, or the provider's spend limit), `timeout` (20 s per question), `no_connection`, `rate_limited` (the provider is busy, or 4 questions are already being answered by this server), `refused`, `service_error`. There are no retries. Ordering, kitchen, payments and sign-in never import or wait for the AI code, and at most 4 questions use request workers at once.

**Settings** (backend environment only, never `VITE_`): `AI_ENABLED` (default `false`), `AI_MODEL_API_KEY` (a product-workspace key, passed to the client explicitly, never logged or returned), `AI_SERVER_BUDGET_USD` (default `15.00`; keep it below the provider workspace's spend limit), `AI_DAILY_QUESTIONS` (default `50`). Each question is recorded in `ai_questions` (restaurant, business date, outcome, metric, model calls, tokens, cost in USD) without its text. Tests use a fake model; CI never calls the real one.

## Giveaways report (SCRUM-93)

`GET …/insights/giveaways` shows, per currency, what the restaurant gave away in a period next to its gross sales.

- **Period:** the metric period fields as query parameters (`preset`, `weekday` + `weeks_back`, or `start_date` + `end_date`), with the same rules and errors. With none, the last 7 complete business days are used and `defaults_applied` says so. At most **31 business days**, the most `sales_summary` evidence opens, so every figure can be traced to its records; a longer period gets 422 `period_too_long` (the same for `…/giveaways/discounts`). For a longer view, read consecutive periods.
- **Categories:** always four, in this order: `discounts`, `voids`, `comps`, `refunds`. Only discounts are recorded today, so the other three have `status: "not_recorded"` with `amount: null`, never a zero. `total_given_away` is therefore discounts only, and `notes` says so.
- **Figures:** exact decimal strings. `gross_sales` is order lines before discounts, paid or not. `share_of_sales_percent` is of gross sales, rounded half up to 0.01. A discount counts on the business day of its order, so `gross_sales`, `orders` and the discount total equal the `sales_summary` metric for the same period.
- **By reason:** `reason_id`, the reason's name today as `reason_label`, amount, share, and how many discounts and orders. Largest amount first. A renamed reason stays one row, so the row and its evidence (`reason_id`) always count the same discounts; each evidence record keeps the label recorded when it was applied.
- **By service:** always three rows, `morning`, `lunch`, `evening`, zeros included, so they add up to the total. A discount counts in the service of its order's time (`created_at`) in the restaurant's timezone: morning 04:00 to 12:00, lunch 12:00 to 17:00, evening 17:00 to 04:00, each start inclusive and end exclusive (`app/service_periods.py`). 00:00 to 03:59 is the evening of the previous business day, which is the order's business date.
- **By item:** a discount is on the whole order, so each discount is split over its order's lines in proportion to line value (`unit_price × quantity`, before discounts), in cents (the scale of every amount, USD and LBP): each share is the floor of its exact part, and the cents left over go one each to the largest remainders, ties to the earlier line (added first, then by id). Shares add up to the discount exactly; a share of 0.00 is not listed. A discount on an order whose lines are worth nothing (or that has no lines) goes to a last row with `menu_item_id: null` and `item_label: "Not allocated"`, so the rows still add up to the total. One row per `menu_item_id` under the dish's name today; `lines` counts the order lines that received a share. Largest amount first, then name.
- **One snapshot:** each response is read from one database snapshot (`REPEATABLE READ`), so an order or discount saved during the request cannot make gross sales, the discount totals, the record count and the records disagree.
- **No orders in the period:** `currencies` is empty and `notes` says there are no orders.
- **Evidence (AC2):** `GET …/insights/giveaways/discounts` lists the discounts counted for the same period, by order time and then when applied, optionally for one `reason_id` and/or one `service` (each record says its `service`), with `offset` and `limit` (1 to 100, default 50). `totals` is the sum of every matching discount, not only the page, and equals the reported figure. Each record gives the order (`order_id`, `business_date`, `display_number`, `channel`), the reason, `kind`, `percent`, `amount` and when it was applied. `gross_sales` and `orders`, which every share is calculated from, are the `sales_summary` metric for the same period; open their records with `POST …/insights/evidence` for `sales_summary`.
- **Item evidence (AC2):** `GET …/insights/giveaways/item-shares` lists the line shares behind `by_item` for the same period: for one `menu_item_id`, for `unallocated=true` (the `Not allocated` row; both together is 422 `invalid_filter`), or all of them. By order time, then when the discount was applied, then line order, with `offset` and `limit` as above. Each record gives the order, `order_item_id` (null when not allocated), the dish, `quantity`, `line_value`, `order_value`, `discount_amount`, its `share`, the currency and the recorded reason label. `totals` is the sum of every matching share and equals the item figure.

**Covers part of US-038.** Not done: voids, comps and refunds (no records exist). The breakdown by employee is left out on purpose: no figure is shown per employee and who applied a discount is not returned, until SCRUM-95 defines how to state such figures fairly (product rule: no employee ranking). The owner screen `#/giveaways` shows every category (missing ones as not recorded, never zero), the share of gross sales per currency, the reasons, the services and the items, and opens the records behind the total, any reason, service or item for the same period, with their sum next to the figure.

## Ingredient price rises (SCRUM-88)

`GET …/insights/price-rises` returns one finding per recorded ingredient cost change (`ingredient_cost_changes`, SCRUM-42) whose rise is above `restaurants.price_rise_tolerance_percent` (default `5.00`).

- **Period:** the metric period fields as query parameters (`preset`, `weekday` + `weeks_back`, or `start_date` + `end_date`), with the same rules and errors. With none, the last 7 complete business days are used and `defaults_applied` says so; use `preset=today` to include today's changes.
- **Rule:** exact, `(new - old) × 100 > tolerance × old`. A rise equal to the tolerance and a fall are not reported; a rise from a zero cost is reported with `rise_percent: null`.
- **Finding:** `kind` (`ingredient_price_rise`), `source_id` (the cost-change record, as evidence), the ingredient, `old_unit_cost` and `new_unit_cost` as exact decimal strings per `base_unit`, `currency`, `rise_percent` (rounded up to 0.01, so it never shows as equal to the tolerance), `changed_at` and `dishes` (`menu_item_id`, `name`).
- **Dishes** are those whose recipe uses the ingredient now, directly or through a sub-recipe. The tolerance is also today's. Neither is a snapshot from the time of the change.
- An empty `findings` list means no recorded rise was above the tolerance in the period.

A finding with a linked confirmed invoice line includes `supplier` and `invoice`. The line shows the supplier, invoice date and reference when available, the original quantity and unit cost, and the exact rate converted to the ingredient’s base unit. Other recorded cost changes have `supplier: null` and omit `invoice`. The pre-shift brief applies the same tolerance rule to its count, latest three findings and `brief/price-evidence`, and each of those records also carries the same `rise_percent` and `dishes` as a finding here, so the brief shows how much an ingredient rose and which dishes it hits (SCRUM-88).

### Source records for payroll, preparation and daily sales (SCRUM-72)

- **Payroll.** Open any payroll row with its `member_id`, `start_date` and `end_date`. The report and drawer use the same local-calendar boundaries and interval clipping. Each record includes the original and counted timestamps and exact counted microseconds. Sum counted microseconds separately for shifts and punches, then divide by 1,000,000 and round down to obtain the response's whole seconds. Open punches have no counted time. Every read is scoped to one employee in the authorized restaurant and writes one payroll audit event.
- **Preparation.** Open a daypart for a dish with the original `business_date`, `item_id`, `part`, `bookings` and `as_of` (the plan's `today`). The order page covers the included weekdays and shows the dish quantity and channel on each order, including dine-in orders with zero portions of that dish. Each excluded date includes an overlapping stockout record. The estimate rounds up the larger of median total portions and the booking estimate plus median takeaway portions. The booking estimate uses manually entered tables times historical dine-in portions per dine-in order. Three comparable dates and recorded dish history are required to show a quantity.
- **Daily sales.** The on-demand brief shows up to three unusual hours from the previous completed business day in the restaurant's currency. An evidence request's `business_date` and `hour` pin the target hour and the same hour across eight preceding matching weekdays. Rows include gross, discount and net values. The estimated normal is the median of the eight daily sums. The response includes the comparison bounds and lists missing days instead of emitting a figure when there is insufficient history. A recorded day with no order in that hour contributes zero. The comparison shows deviation and leaves cause attribution to SCRUM-143.

Each evidence response reads from a single database snapshot. `offset` starts at 0 and `limit` accepts 1–100 (default 50). The drawers show when the displayed figure differs from the recomputed evidence. Later changes may alter results across requests.

### Confirming a supplier invoice (SCRUM-72)

`POST …/supplier-invoices` takes `supplier`, `invoice_date`, `currency`, optional `supplier_reference`, and a list of `lines`. Each line supplies one ingredient, its invoice unit, quantity and unit cost. The server records the invoice and updates the ingredient’s base-unit cost in one transaction. The source line preserves the original amount. The recorded base-unit cost is rounded to six decimal places.

`POST …/supplier-invoices/preview` takes the same body and returns the current and proposed six-decimal costs per base unit in invoice order. `large_increase` is true when the current cost is positive and the proposed cost is more than double. The preview leaves the invoice and ingredient costs unchanged.

- **201** returns the invoice ID. **200** returns the same ID on a replay with the same `Idempotency-Key` and body.
- **409** `idempotency_key_reused` for a key used with a different body, `invoice_already_confirmed` for a reused supplier invoice number, `older_invoice` if a newer invoice sets one of the costs, or `invoice_cost_unavailable` if a cost cannot be recorded.
- **422** `invoice_currency`, `future_invoice_date`, or `invoice_unit` for a different costing currency, a future invoice date, or an incompatible unit.

### Pre-shift brief (SCRUM-68)

The brief's View evidence controls open records in place, without reselecting
the date. Sales and sold-out history send the original `evidence.recompute`
body to the evidence endpoint. Ingredient price rises use
`GET .../insights/brief/price-evidence` with the brief's `business_date`,
`price_rises_since` as `since`, `price_rises_until` as `until`, and
`price_evidence_brief_id` as `brief_id`. The server checks those exact bounds
against the brief issued to this staff member in the current session. The response
lists qualifying rises latest first with recorded costs and any linked supplier
invoice source.
The default page size is 50, maximum 100; offsets must be 0–2147483647.
Each page uses a consistent database snapshot after authorization and records
an `evidence:brief_prices` audit entry. This is cost-change history, not invoice
evidence. Figures and records are current reads, not saved historical snapshots;
the screen warns when recomputed rows or counts differ from the original brief.

`GET /restaurants/{restaurant_id}/insights/brief` requires `brief.read` and
returns yesterday's completed business-day sales, sold-out history and the latest
three recorded ingredient price rises above the tolerance with their total count.
Price rises run up to now from the start of yesterday or, if earlier, from the start of
the business day of the restaurant's previous service (the last published shift,
anyone's), at most 31 days back
(`price_rises_since`, `price_rises_until`). A rise confirmed earlier today, or after
the last shift before days without one, is in the next brief (SCRUM-88 AC1). `brief.read` (SCRUM-88, migration
`0040`) opens the brief and its operational evidence pages. It is granted to
Kitchen, Head Chef and Manager roles and to every role that could already read reports.
Sales, sold-out and daily-sales records behind the brief require `reports.read`.
The screen shows the corresponding actions when `can_open_sales_records` is true.
The price-evidence drawer labels the window in the restaurant's timezone. Money stays
in exact strings and separate currencies; input gaps are listed explicitly.

The brief and Daily suggestions use the same hourly sales findings. A finding's
`cause` gives the largest supported contributor and the date of the same-hour
comparison. In `brief/daily-sales-evidence`, the order amounts under `cause_amount`
reconcile that contributor across the two named dates.
The response is `no-store`. Each report reads a database snapshot started after
authorization and audits successful access.

By default, the brief uses the member's active published shift or, between
shifts, their next published shift. A notice links to its announced shift via
the optional `shift_id` query parameter. The endpoint returns `404` if that shift
has ended, has been removed, or belongs to another member. Estimates use the
business date on which the selected shift starts.
The forecast is the median of recorded matching weekday order counts rounded up,
with the underlying dates, counts and orders. Prep uses the existing portion
estimates with zero booked tables assumed and shows the contributing orders and
recorded stockouts for excluded dates. Both evidence requests reuse the brief's
business date and reference date when paging or retrying. Warnings and recorded
actions come from the last completed shift that ended by the selected shift's
start. When no shift is selected, the cutoff is the current time. Each warning
includes its source order and order-item ID. A service-wide slowdown includes
the ID and counts of its saved note. That note stores aggregate counts for the
first slowdown check of the day.
The app polls for a brief notice while the workspace is visible and shows a
direct link during the hour before the member's next shift.

## Dishes losing the most margin (SCRUM-90)

`GET …/insights/margin-losers` answers "where do I look first?" (US-037a AC1).

- **Period:** the metric period query parameters, with the same rules and errors (default: the last 7 complete business days, said in `defaults_applied`), plus `limit` (1–50, default 10) for the ranked list.
- **Margin** of a dish is its menu price minus its recipe cost (SCRUM-41). It is compared at `compared_from` (the start of the period) and `compared_to` (the end of the period, or now if it has not ended), both with **today's recipe**, so only ingredient cost changes (rebuilt exactly from `ingredient_cost_changes`) and menu price changes (`menu_item_prices` history) inside that window move it. A change after a past period is never blamed on it. Both are read as in effect just before each instant, so a price or cost change starting exactly at the end (the next business day's 04:00) belongs to the next day.
- **Rank:** `margin_lost = margin_lost_per_dish × units_sold`, highest first, where `units_sold` counts the order lines on the period's business days. `ranked_count` is the number of losing dishes before `limit`. Dishes that sold none or lost no margin are not listed.
- **Evidence:** each ranked dish has `price_at_start`, `price_at_end`, `cost_at_start`, `cost_at_end` and `cost_changes`: the cost-change records (`source_id`, ingredient, old and new cost, `changed_at`) between `compared_from` and `compared_to` of ingredients it uses, directly or through a sub-recipe.
- **`unranked`:** dishes whose margin cannot be computed, never ranked and never shown as zero, most sold first, with the first `reason` that applies: `no_recipe`, `recipe_incomplete` (the dish recipe or a sub-recipe is not marked complete), `no_price` (no menu price at `compared_to`) or `new_since_start` (priced only after `compared_from`).
- Money is in the menu currency as exact decimal strings. A dish's cost is rounded half up to 0.000001 (the precision of ingredient costs) and every other figure is exact from it, so `margin_lost_per_dish × units_sold` always equals `margin_lost`; round for display only. Menu prices are never changed; suggesting a price is SCRUM-91.

### Suggested price (SCRUM-91)

`GET …/insights/margin-losers/{menu_item_id}/suggestion` takes the same period query parameters as the list (without `limit`) and answers for one dish (US-037b AC2). The dish must be on the margin-losers list for that period, else 404 `dish_not_on_list`. Because a suggestion is about **today's** price, it then compares the start of the period with **now**: if the margin has recovered since, `status` is `margin_recovered` and the suggestion fields and `demand` are null; if it cannot be computed today, 404 `margin_unknown_now`.

- **Suggested price** = `current_price + margin_lost_per_dish`, rounded up to the cent: the margin the dish had when the period started. `margin_restored_per_dish` = suggested − current; `margin_restored_for_period` = that × `units_sold`.
- **`break_even_drop_percent`:** the share of dishes that can be lost at the suggested price before total margin falls below today's, `(new margin − margin now) / new margin`. Exact, no estimate; null when today's margin is not positive.
- **`demand`:** estimated only from the dish's own recorded menu price changes (`menu_item_prices`). For each change, average dishes per open day (a day with any order) in up to 28 business days before and after, stopping at the next change and before today, gives an arc elasticity; the 95% range comes from the day-to-day spread. A change needs 7 open days on each side and some sales before it. `basis` lists every change used. Without one, `status` is `not_enough_history` and no figure is given. An arc projection only exists between a fall to zero and a rise from nothing (`elasticity × arc price change` in [−2, 2)); when the point estimate or either bound falls outside it, `status` is `out_of_range`, with the elasticity and its `basis` but no figure, and the break-even is still given. Seasons or events are not separated out.
- Nothing is changed: no automatic or demand-based repricing (CF-04). Approving a price and measuring it is SCRUM-92.

### Approving a price and measuring it (SCRUM-92)

No price changes from a suggestion without the owner's explicit approval (US-037c AC3).

- **Approve:** `POST …/margin-losers/{menu_item_id}/suggestion/approve` with `period` (the list the suggestion came from), `seen_price` (the price the owner saw), `price` (the price approved: the suggestion, or another) and `measure_days` (7–56, default 14). The price is changed through the same code as `PUT …/menu-items/{item_id}/price`, so open POS and QR menus refresh and it is audited as `menu.prices.update`; a `price_change_approvals` row (migration `0036`) keeps the old, new and suggested price, the dish's recipe cost at that moment (`cost_per_dish`, frozen), the period, who and when. 409 `price_changed` if the price is no longer `seen_price` (checked before, against the recomputed suggestion, and again under the row lock, so a price changed meanwhile is never overwritten), 409 `margin_recovered`, 422 `price_unchanged`, and 404 as for the suggestion.
- **Measure:** `GET …/price-changes/{approval_id}/effect`. The `measure_days` business days before the day the price took effect and the same number after it (the change day is left out). Until the after window is complete, `status` is `measuring` and no figure is shown. Then margin per open day = dishes sold that day × (price − `cost_per_dish`), so later ingredient changes never move a result. The old price must have held through the whole before window and the approved price through the whole after window; another price in effect (a manual edit or a later approval; saving the same amount again is not a change) gives `price_changed` and no figure: the change, the verdict and both windows' `margin_per_day` are null, while the sales counts stay. `margin_change_per_day` is after − before with a 95% range from the day-to-day spread; `verdict` is `gain`, `loss` or `uncertain` (the range includes zero), never a firm number when uncertain. Fewer than 7 open days on a side, or no complete recipe, gives `not_enough_days`.
- **Outcome evidence (SCRUM-149).** Approval months use the restaurant's business dates. Each currency total sums completed comparisons, including losses. Manual follow-up stays unavailable until execution is recorded. The drawer shows the open days, sold quantities, average margin per open day, menu prices, and frozen recipe cost. The expected margin multiplies the unrounded before-window margin per open day by the after-window open days. The observed margin uses the recorded after-window quantities at the approved price and frozen cost. The signed difference subtracts the cent-rounded expected margin from the cent-rounded observed margin. Orders and quantities are paginated for both windows, and days with other orders in the approval currency count as open. The report withholds the amount when the confidence range includes zero, another price was in effect, total orders per open day or other-dish quantities shifted substantially, or there was a shared one-day sales spike. Guests switching from the repriced dish to other dishes can also make the comparison uncertain. Both outcome and evidence reads are audited. Other changes may have contributed to an observed difference.
- Seasons, events or other menu changes are not separated out. Approving several suggestions at once and the one-tap daily list are SCRUM-148, which can reuse this record.

## Impact on other tickets

- **SCRUM-128 (database, PR #13):** UUID primary keys; `restaurant_id` on every restaurant-owned table; `NUMERIC(14,2)` prices; one menu currency on `restaurants`; `menu_categories` and item `sort_order`; a station per menu item; order lines snapshot name, unit price and allergen labels; `display_number` unique per restaurant per business day; `idempotency_key NOT NULL` + `request_hash` on `orders` with a unique `(restaurant_id, idempotency_key)`; line status CHECK without `cancelled`.
- **SCRUM-130 (backend):** the HTTP implementation reports every failing line and uses the shared models/error envelope, PostgreSQL transactions, authoritative prices and persisted idempotency. See the linked implementation notes for verification and limits.
- **SCRUM-131 (frontend, merged in PR #9):** raise the per-line cap from 20 to 99; keep lines separate in what is sent; send `channel` with `table_label` only for dine-in; treat money as strings; send an `Idempotency-Key`. Generate TypeScript types from `openapi.json` with openapi-typescript (ADR-0001) in a frontend PR.
- **SCRUM-132 (end-to-end):** exercise menu → order → station queue → status changes through these routes.

## Not covered yet

Arabic menu content (UI translation is frontend i18n) · modifier groups, modifier prices and modifier set-up endpoints · tax, service charge · voids, refunds and above-limit authorisation (US-003b–d) · split bills (US-002b) · refunds · pickup and delivery · order cancellation and voids · offline kitchen dispatch (H6b, deferred) · general business-endpoint pagination and rate limits. Staff sessions and permissions are covered by ADR-0002; financial permission keys exist, while their business workflows remain future work.


## Explicit staff-recorded tips (SCRUM-150)

`POST /orders/{id}/payments` accepts optional `tip` (default `0.00`) in the tendered currency.
`amount` includes the tip. The server reserves `tip` before applying the remaining amount to
sales and computing cash change: 40 USD received, 5 USD tip, 30 USD owed gives 5 USD change.
Unspecified cash surplus remains change. Card overpayment excluding the tip is rejected.

A positive tip may be recorded on a settled bill, without reopening it. An ordinary zero-tip
payment on a settled bill remains rejected. The payment row stores the tip, actor, method,
currency and exchange-rate snapshot. `Payment.tip` and `Bill.tip_total` expose tips separately;
`paid`, `total`, discounts and balance exclude them. `tip_total` converts each tip at its recorded
rate, not today's rate. The payment and any tip share one idempotency key; zero-tip hashes remain
compatible with old queued requests. The existing `orders.create` grant and CSRF controls apply.

Migration 0018 adds tips to payments and permits zero bill credit only for a positive tip.
Downgrade refuses when recorded tips exist rather than discarding their financial history.
Staff distribution, guest-phone tipping (SCRUM-58), refunds and aggregate tip reporting are outside
this implementation. Card entries record a payment; they do not authorize a bank card.
# Inspecting metric evidence (SCRUM-72)

`POST /restaurants/{restaurant_id}/insights/evidence?offset=0&limit=50`
accepts the metric query body, including a finding's `evidence.recompute` value.
Requires `reports.read`, staff session, CSRF token and allowed Origin. The server
derives contributors from that restaurant's metric query; arbitrary source IDs
are not accepted. Pages include exact source values, fresh aggregate rows,
assumptions and a next offset. Limits are 1–100; offsets are non-negative.
Each request uses one repeatable-read database snapshot, while later requests
reflect later changes. Pin explicit business dates when paging. No source data
returns `unavailable` with a reason and no figures. Successful access is audited;
responses explicitly set `Cache-Control: no-store`.
See [the screen and acceptance scope](../design/SCRUM-72.md).

Evidence requests are capped at 31 inclusive business days. Each page recomputes
the bounded period, then selects at most 100 projected records. This caps time range,
not row count. Top-dish drill-down accepts `menu_item_id` for a returned ranked dish;
the comparison metrics accept `contributor` (a returned row key, see SCRUM-143 above).
Orders include restaurant-local `created_at` and `bucket_key`; sold-out records
include tenant-joined `dish_name`, clipped `counted_from`/`counted_until` and exact
`counted_hours` (sum then round once to two decimals). The UI compares source IDs
and counts, not elapsed live hours; these are current records, not saved snapshots.

## Recipe and modifier configuration

The **Recipes & modifiers** staff workspace uses `GET /restaurants/{restaurant_id}/menu/configuration`
to load the restaurant's dishes, ingredients, recipes and modifier impacts. The two write routes are
`PUT /restaurants/{restaurant_id}/menu/configuration/recipes/{recipe_id}` and
`PUT /restaurants/{restaurant_id}/menu/configuration/modifiers/{modifier_id}`.
All require `menu.recipes.manage`. Owners and the default Manager and Head Chef roles
have the grant. The upgrade preserves permissions on existing custom roles, including
existing roles named Head Chef. Owners can grant access to those roles explicitly.

Successful saves record the editor, old and new entry versions, and any changes to the
published or modifier-specific dish allergen set in the staff audit log.
Staff writes use the existing session, Origin and CSRF checks.

Provide a new UUID and `version: 0` to create an entry. For an edit, send its returned version
and all components or effects. The response is the updated configuration. A stale version
returns 409 `configuration_changed`. A recipe with `menu_item_id: null` is a standalone
sub-recipe. A modifier is retired by setting `is_active: false`; past order snapshots
remain available. When editing a draft recipe the menu keeps its existing allergen labels and
adds known ones until the full recipe is confirmed.
