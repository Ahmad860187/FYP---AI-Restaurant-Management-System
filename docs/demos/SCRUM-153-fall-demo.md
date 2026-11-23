# SCRUM-153 — Fall demo setup and reset

This is a **synthetic, repeatable development demo**, not a production deployment.
The exact source build is pinned by the git commit you select after checks pass; do
not call a branch name a known-good build. Fill in that commit SHA in the demo
run sheet before the presentation.

## 1. Start from a verified commit

```bash
git fetch origin
git checkout <verified-commit-sha>
git status --short
```

Use an isolated Compose project and database, so resetting the demo cannot
delete the team's normal development database. Run from the repository root:

```bash
export POSTGRES_DB=restaurant_fall_demo
export APP_ENV=development
docker compose -p fyp-fall-demo up -d db
docker compose -p fyp-fall-demo run --rm backend alembic upgrade head
docker compose -p fyp-fall-demo run --rm -e DEMO_SEED_ACK=synthetic-only backend python -m scripts.seed_fall_demo
docker compose -p fyp-fall-demo up -d --build backend frontend
```

On Windows PowerShell use `$env:POSTGRES_DB = "restaurant_fall_demo"` and
`$env:APP_ENV = "development"` instead of `export`.

Use `http://localhost:5173` (POS) and `http://localhost:8000/health`
(health check). Stop another development stack first if ports 5432, 8000
or 5173 are already used. Never use real customer, payment or staff data.

### What gets seeded

- Synthetic restaurant, five kitchen stations, eight dishes, USD prices,
  category/menu translations and an unavailable dessert from the existing seed.
- One mixed-status sample order at T12, a demo exchange rate and discount reasons.
- A complete Lemon herb chicken recipe containing chicken and onion.
- Two working modifiers: **No onions** removes onion; **Extra halloumi**
  adds 50 g of halloumi (including its Milk allergen).
- Opening deliveries of chicken, onion and halloumi, each recorded once.
- Table QR **URLs** for T7 and T12, described below. The database currently
  has no table entity to seed; the server uses table labels on orders.

The `seed_fall_demo` command is idempotent, checks the database name and
`APP_ENV`, and requires an explicit acknowledgement. Rerunning it does not
reset balances, delete orders, replace staff or add stock a second time.

### Demo staff and roles

**No default credentials** are committed or automatically created. Set up a
fresh owner interactively, choosing a unique 12–128 character password:

```bash
docker compose -p fyp-fall-demo run --rm backend python -m scripts.staff --restaurant c8fc168c-b516-5055-8a32-7ab06d0332f6 --login demo.owner
```

This bootstraps the Manager, Waiter, Cashier and Kitchen roles. In `/#/staff`,
sign in as the owner, create separate demo staff accounts and assign roles using
the staff UI. **Never use actual team or restaurant passwords.**

## 2. Reset safely between demonstrations

**Destructive: only the isolated `fyp-fall-demo` Compose project's volumes
are removed.** Confirm `docker compose -p fyp-fall-demo ps` shows the intended
services first. Never run `down -v` without that explicit project name.

```bash
docker compose -p fyp-fall-demo ps
docker compose -p fyp-fall-demo down -v
docker compose -p fyp-fall-demo up -d db
docker compose -p fyp-fall-demo run --rm backend alembic upgrade head
docker compose -p fyp-fall-demo run --rm -e DEMO_SEED_ACK=synthetic-only backend python -m scripts.seed_fall_demo
docker compose -p fyp-fall-demo up -d --build backend frontend
```

Create a new demo owner again after the reset. All sample orders and stock
changes performed during the prior run are intentionally discarded.

## 3. Dry run with a teammate

Record **date, operator, verified git SHA and outcome** in the presentation run
sheet. A teammate who did not set up the environment should perform this:

1. Health returns OK; browse to `/#/orders/new` and confirm the synthetic menu.
2. Choose T12, send a dine-in order (with allergy requirement if relevant),
   verify the review dialog's quantities and the kitchen queue/live update.
3. Advance the ticket through kitchen statuses; check `/#/bills`, tip,
   discount, payment and receipt. Check both English and the default app flow;
   additional translation work is out of scope for this task.
4. Verify the chicken's **No onions** and **Extra halloumi** modifiers.
   Confirm recipe-driven costs/allergens and stock effect from the actual API.
5. Open `/#/table/T7` and `/#/table/T12` in a separate guest browser.
   The current main branch serves a read-only guest menu; phone ordering is in
   SCRUM-55 and must not be claimed until it merges and passes tests.
6. Reset exactly as above, repeat steps 1–2, and verify the original sample
   order and opening stock are restored (and the prior practice order is gone).

### Physical network / QR check (must be completed at the venue)

A localhost URL or `192.168.x.x` address on the presenter's laptop is **not**
a working QR link for other phones unless reachable on the intended network.
For staff devices, follow [the HTTPS in-restaurant install guide](../../deploy/restaurant/README.md):
check HTTPS trust, staff login, kitchen WebSockets, and order submission on both
actual POS and kitchen devices. Test by unplugging the router's WAN link.
Record each device, browser, URL/IP, and pass/fail.

**Guests are different:** ADR-0003 covers only staff devices using the local
certificate authority. Do not invite guests to trust that CA. Guest phones
need a separate internet-facing, trusted HTTPS host; the guest hosting/QR
print setup has not been approved or deployed. A localhost guest link is only
a browser demonstration, not proof that table QR ordering works on phones.

## Demo run sheet (fill during the rehearsal)

| Check | Result / evidence |
| --- | --- |
| Verified main/build commit SHA | NOT YET VERIFIED |
| Fresh Compose + migration + seed | NOT YET RUN |
| Owner/roles and safe passwords | NOT YET RUN |
| POS → kitchen → bills/payment | NOT YET RUN |
| Modifier and stock checks | NOT YET RUN |
| Reset and teammate repeat | NOT YET RUN |
| Device HTTPS/Wi-Fi/WAN check | NOT YET RUN |
| Guest QR/browser check | NOT YET RUN |

Stop and fix failures before recording the commit as *known good*. Do not copy
credentials, payment details or real staff/guest information into the run sheet.
