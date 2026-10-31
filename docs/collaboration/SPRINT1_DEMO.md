# SCRUM-132 — Sprint 1 menu-to-order demo and verification

This is the original Sprint 1 walkthrough. Its implementation limits describe
that milestone; see [README.md](../../README.md) for current staff and kitchen features.

This walkthrough uses only the synthetic `Demo Restaurant` seed. Run it against a
local development stack, never a real restaurant or shared production database.

## Clean local setup

Use Docker Compose from the repository root:

```bash
docker compose up -d db
docker compose run --rm backend alembic upgrade head
docker compose run --rm backend python -m scripts.seed
docker compose up --build -d backend frontend
```

Open `http://localhost:8000/health` (expect `status: ok`) and
`http://localhost:5173/#/menu`. The frontend calls the backend through the
Vite `/api` proxy. The seed's restaurant UUID is
`c8fc168c-b516-5055-8a32-7ab06d0332f6`.

## Repeatable API + database smoke check

```bash
docker compose exec -T backend python -m scripts.smoke_sprint1
```

Expected output starts with `PASS: menu -> order #... -> API replay -> database rows`.
The check refuses non-local API/database hosts and requires a database name
ending in `_dev`. It loads the menu, creates a dine-in order for table T12 with a hummus
and a `No onions` chicken line, retrieves and replays it with the same
idempotency key, then queries PostgreSQL for the order and its two routed
items. The expected server total is USD 23.00. Each run creates one new
synthetic order; no data is deleted.

If the smoke check fails, inspect `docker compose logs backend` and confirm
the migration and seed steps completed. It must be run inside the backend
container, which has the same `DATABASE_URL` as the API.

## UI walkthrough

1. Open `http://localhost:5173/#/menu`. Confirm eight seeded dishes load,
   including the unavailable Pistachio cloud (its Add button is disabled).
   Search for Hummus and clear the search.
2. Add Hummus & warm pita twice. The draft subtotal should show `USD 13.00`.
   Leave Dine in selected and table T12 entered.
3. Select **Review order**, then **Place order**. The app should show a saved
   order number and `USD 13.00`, then clear the draft. This is a persisted
   order, not a preview or payment.
4. Optionally select Takeaway, add one menu item and place another order.
   The request should not contain a table label.
5. To inspect the saved order, use the order ID printed by the smoke check
   with `GET /api/v1/restaurants/{restaurant_id}/orders/{order_id}`, or run
   the smoke check again and inspect its own database assertions. The UI
   currently displays the saved receipt but does not expose order history.

## Automated checks

From `frontend/`, run `npm ci`, `npm run format`, `npm run lint`, `npm test`
and `npm run build`. The frontend tests mock the API and cover menu loading,
filters, unavailable items, order submission and retry with one idempotency
key. They do not replace the live-stack smoke check above.

The backend's own tests and migration checks are described in the root
README. Record observed commands and results in the SCRUM-132 PR.

## Known limits and Sprint 2 handoff

- Synthetic seeded data only; the displayed allergen labels are illustrative,
  not verified dietary advice. Authentication and real restaurant selection
  are not implemented.
- The draft is held in memory and lost on refresh. Offline order capture,
  synchronization, full offline kitchen dispatch, printing and cash flows
  are not claimed here; ADR-0001 defers the H6b work.
- The kitchen page is a placeholder. The backend exposes station queues and
  status transitions, but this frontend does not display them. Live updates,
  measured station timing targets and the 45-second order-entry target have
  not been validated by this walkthrough.
- Kitchen notes are per line (SCRUM-131 follow-up, PR #16). Adding a dish
  increments its line without a note; once a line has a note, adding the same
  dish starts a separate line, as the contract allows.
- The server is authoritative for prices and the final total. Taxes, service
  charges, payment and refunds are outside this slice.

Sleiman should run the clean setup, smoke check and UI walkthrough on his
machine, record the observed results, then open a Jira-linked PR for an
teammate review. A passing local test alone does not mark SCRUM-132
Done or authorize merging.
