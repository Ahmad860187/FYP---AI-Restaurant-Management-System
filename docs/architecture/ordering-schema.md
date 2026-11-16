# Core ordering schema (SCRUM-128)

Jira: [SCRUM-128](https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-128).
Follows [ADR-0001](ADR-0001-application-stack.md) (SQLAlchemy 2.1, Alembic, PostgreSQL 18) and
implements the storage side of the merged API contract ([docs/api/README.md](../api/README.md),
SCRUM-129). Source of truth: [`backend/app/models.py`](../../backend/app/models.py) and the
migration in [`backend/alembic/versions`](../../backend/alembic/versions). This page explains the
choices; request/response shapes belong to the contract.

```mermaid
erDiagram
    restaurants ||--o{ kitchen_stations : has
    restaurants ||--o{ menu_categories : has
    restaurants ||--o{ orders : has
    restaurants ||--o{ order_number_counters : "numbers per business day"
    menu_categories ||--o{ menu_items : groups
    kitchen_stations ||--o{ menu_items : "default route"
    menu_items ||--o{ menu_item_prices : "price history"
    menu_items ||--o{ menu_item_unavailability : "unavailable periods"
    orders ||--|{ order_items : contains
    menu_items ||--o{ order_items : "ordered as"
    kitchen_stations ||--o{ order_items : "routed to"
    order_items ||--o{ order_item_status_events : "status history"
```

## Design rules

| Rule | How it is enforced |
|---|---|
| Tenant isolation (ADR-0001) | Every restaurant-owned table has `restaurant_id`. Children reference parents with **composite** `(restaurant_id, id)` foreign keys, so the database rejects, for example, a menu item in another restaurant's category or an order item pointing at another restaurant's menu item. Queries must still filter by `restaurant_id`. Row-level security is deferred. |
| Exact money | `NUMERIC(14, 2)` plus a `USD`/`LBP` code. No floats. |
| One menu currency per restaurant | `restaurants.menu_currency` (default `USD`). FK `orders (restaurant_id, currency) → restaurants (id, menu_currency)`, so an order can only use its restaurant's currency. Consequence: a restaurant cannot switch currency once it has orders. Order items must match their order's currency (FK on `(restaurant_id, order_id, currency)`). |
| Menu structure | `menu_categories` (`name`, `sort_order`) and `menu_items.category_id` / `sort_order`. Allergen labels are `menu_items.allergens text[]`: restaurant-entered, not verified claims. |
| Price history | `menu_item_prices` rows are closed by setting `valid_to`, never edited in place. A partial unique index allows only one open price per item and currency. |
| Dish availability (SCRUM-38) | `menu_items.is_available` is what the menu shows and what order creation checks (it locks the dish rows it reads), so one change stops every channel at once. `app.availability.mark_unavailable` / `restore` change the flag and open or close a `menu_item_unavailability` period in the same transaction: reason (`sold_out`, `missing_ingredient`, `equipment`, `other`), optional note (≤ 140), who and when. A partial unique index allows one open period per dish; a second tap keeps the first period. `sold_out` periods are the run-outs the Prep and Waste Assistant reads. |
| Order snapshots | `order_items` copies `item_name`, `unit_price`, `currency`, `station_id` **and `allergens`** at order time, so later menu edits do not rewrite past orders or kitchen tickets. |
| Channel and table | `orders.channel` is `dine_in` or `takeaway`. CHECK: dine-in requires a non-blank `table_label` (≤ 20 chars); takeaway must have none. |
| Line limits | `quantity BETWEEN 1 AND 99`; `notes` NULL or 1–140 characters. |
| Stated allergens (SCRUM-39) | `order_items.allergen_requirements varchar(50)[]` (default `{}`, migration 0015): allergens the guest stated for the line, kept apart from the dish's `allergens` snapshot. CHECKs: no NULL element, at most 14 labels; labels are `varchar(50)`. |
| Chosen modifiers (SCRUM-39) | `order_item_modifiers` (migration 0019): one row per modifier chosen on a line, PK `(restaurant_id, order_item_id, modifier_id)`, with `position` (0–9, unique per line: the order chosen) and a `name` snapshot. FKs to `order_items` and `modifiers` are `RESTRICT`, so a modifier that was ordered cannot be deleted. The line's `allergens` snapshot is computed with these modifiers applied (`app.modifiers.allergens_with_modifiers`); stock deduction reads them (`app.stock`). |
| Safe retries (H6a) | `orders.idempotency_key` is NOT NULL and unique per restaurant. `orders.request_hash` (lower-case SHA-256 hex) is the hash of the validated, normalized request, so the service can tell a retry (same hash → 200 with the order) from a reused key (different hash → 409 `idempotency_key_reused`). The exact normalization is SCRUM-130's, per the contract. |
| Display numbers | `orders.business_date` + `display_number`, unique per restaurant and business day. The business day rolls over at **04:00** in `restaurants.timezone` (default `Asia/Beirut`). Allocate with `app.order_numbers.allocate_display_number()` inside the order's transaction: it bumps `order_number_counters` in one `INSERT … ON CONFLICT DO UPDATE … RETURNING`, so concurrent orders get distinct numbers and a rolled-back order releases its number. |
| Kitchen status | `order_items.status` is the current state (`queued`, `preparing`, `ready`, `served`) with `status_changed_at`. `order_item_status_events` is the append-only history; `from_status` is NULL for the first event. `cancelled` is deliberately absent until a reviewed void/cancel flow (US-071). |
| Financial records | Deleting orders, order items or status events is blocked (`ON DELETE RESTRICT`) until a reviewed void flow exists. |
| Identifiers | UUID primary keys generated by PostgreSQL (`gen_random_uuid()`); status events use a bigint identity. |

## Decisions and where they were made

| Topic | Decision | Source |
|---|---|---|
| Menu currency, idempotency details, display-number scope, allergen snapshots, dropping `cancelled`, item sort order | As implemented above | Contract decision table in [docs/api/README.md](../api/README.md) (Ahmad, 2026-10-18, answering Sidra's PR #12 review) |
| Quantity 1–99, notes 1–140, table label ≤ 20, dine-in requires a table, takeaway rejects one | As implemented above | Same, and `backend/app/schemas/orders.py` |
| Orders cannot be hard-deleted; order currency tied to the restaurant in the database | As implemented above | Ahmad's PR #13 review suggestions, adopted by Sidra |

## Still open (not modelled)

| Question | Owner | Current state |
|---|---|---|
| Allowed status transitions (`queued → preparing → ready → served`) | SCRUM-130 | The contract defines them; the database checks only the values. The service must enforce transitions and write a status event with every change (no trigger). |
| Validating `restaurants.timezone` names | Later | Not checked by the database; an unknown name makes number allocation fail loudly. |
| Arabic/English menu text | Later ticket | Not modelled. |
| LBP rounding and exchange rates | SCRUM-22 | Modelled for payments: see "Payments" below. Menu prices stay in the one menu currency. |
| Who changed a status (staff identity) | Auth ADR | Not modelled until authentication exists. |
| Kitchen endpoint and button for marking a dish unavailable | API contract (Ahmad) | Service and storage exist (SCRUM-38); the HTTP endpoint (`kitchen.update` permission) and kitchen screen need a contract addition. |
| Overlapping price periods | Later, if needed | Only the "one open price" rule is enforced; full non-overlap needs an exclusion constraint (`btree_gist`). |

## Discounts (SCRUM-24)

- `discount_reasons` is the restaurant's short list of reasons. Reasons are retired with `active = false`, never deleted, because past discounts point at them.
- `order_discounts` is append-only. Each row stores the reason (id and a label snapshot), `kind` (`percent` or `amount`), the `percent` when given, the `amount` actually taken off in the order's currency, who gave it (`applied_by`) and an `idempotency_key` + `request_hash` so a retried request applies once.
- The server computes percentage amounts from the subtotal (round half up to the cent) and refuses a discount larger than what is still owed.

## Payments (SCRUM-22)

- `exchange_rates` holds the restaurant's LBP-per-USD rate with history (`valid_from`/`valid_to`, at most one open row), like menu prices. `set_by` records who set it (NULL only for the seeded rate).
- `payments` is append-only. A row stores `method` (`cash`/`card`), what was handed over (`tendered` in `currency`), the `exchange_rate` used when that currency is not the bill's (NULL otherwise, enforced by a CHECK), what the bill was credited (`applied`, in the order's currency), and cash `change_given` in the tendered currency (always 0 for card).
- Conversion: LBP→USD is `tendered / rate`, USD→LBP is `tendered × rate`, rounded half up to the cent. A cash payment above the balance credits exactly the balance and records the change; a card payment above the balance is refused. A bill is `closed` only when its balance is exactly zero.
- Payments and discounts lock the order row, so concurrent actions on one bill are applied one at a time.

## Seed data

`python -m scripts.seed` loads one synthetic restaurant (USD, Asia/Beirut): five stations, five
categories, and the eight menu items from `frontend/src/data/sampleMenu.ts` with their USD
prices and illustrative allergen labels (Pistachio cloud unavailable, with an open `sold_out` period). It also loads one dine-in
sample order for table **T12** with three lines at different kitchen statuses, including a
"No onions" note on the chicken. Fixed UUIDs make re-runs a no-op, including the display number.
There is no real restaurant, guest or employee data.
