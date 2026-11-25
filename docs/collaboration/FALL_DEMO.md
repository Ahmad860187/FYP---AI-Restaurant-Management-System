# Repeatable fall demo — SCRUM-153

This is an isolated synthetic rehearsal, never a production install. It extends the
existing seed with a worked recipe, modifiers, opening stock and demo roles. It does
not generate the 90-day history owned by SCRUM-155 or enable the AI model. Translation
work remains deferred. Ingredients and allergen labels are illustrative test data.

## Pin and record the build

The baseline is main `d038109d868b97567d7585c438a4d0abfaf3c6f8` (guest ordering #49).
The locally tested setup candidate is `b054f21ddfc97cbe173cda6a02b4e77f13f6f59b`.
It is a rehearsal candidate awaiting independent review and remote CI, not an
approved release. To reproduce exactly after fetching this PR's branch:

```powershell
git switch --detach b054f21ddfc97cbe173cda6a02b4e77f13f6f59b
```

Use the exact reviewed commit of this SCRUM-153 PR, not a moving main branch. Keep
the checkout's revision with the setup JSON and rehearsal result:

```powershell
git rev-parse HEAD
```

Before the actual event, designate an approved, green-CI commit and keep that same
checkout on the POS and kitchen server. A local pass is not a release approval.

## Local setup (PostgreSQL already installed)

Create a new empty database owned by your development database role, e.g.
`fall_01_demo`. The script refuses names without `_demo` / `_test`, production mode,
unrelated tenants, and existing accounts it did not create. Do not run the ordinary
seed or bootstrap first: this command performs both in one data transaction.

From `backend/`, with the existing project dependencies installed:

```powershell
$env:DATABASE_URL = 'postgresql+psycopg://restaurant_app@127.0.0.1:5432/fall_01_demo'
$env:APP_ENV = 'development'
$env:STAFF_ALLOWED_ORIGINS = 'http://127.0.0.1:5173'
python -m scripts.demo_setup --migrate
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Use your local database authentication; the URL above has no password. The setup
prompts for a **new demo-only** password, 12–128 characters, shared by these synthetic
accounts: `demo.owner`, `demo.manager`, `demo.waiter`, `demo.cashier`, `demo.kitchen`.
There is no committed default. An unattended rehearsal may supply `DEMO_PASSWORD`
through its environment; remove that variable afterwards. JSON output never includes
passwords or connection strings. It reports restaurant ID, source revision and links.

From `frontend/`, run `npm ci` and `npm run dev -- --host 127.0.0.1`. Open
`http://127.0.0.1:5173`. Local HTTP is a computer-only preview, not phone/offline proof.

## In-restaurant HTTPS rehearsal

Follow [the accepted in-restaurant setup](../../deploy/restaurant/README.md), including
certificate trust and allowed origins. Use a **new Compose project** and put
`POSTGRES_DB=fall_01_demo` in its dedicated, uncommitted `.env`. Supply a fresh database
password and the actual rehearsal address/origin there. From `deploy/restaurant/`:

```powershell
docker compose -p mise-fall-01 up -d --build
docker compose -p mise-fall-01 run --rm --no-deps backend python -m scripts.demo_setup
```

The existing migration service initializes the schema. The backend image may lack
Git; set `DEMO_SOURCE_REVISION` to the host's recorded revision and pass it with
`docker compose … run -e DEMO_SOURCE_REVISION …` if the JSON says `unknown`.
The app's restaurant ID remains the seed's `c8fc168c-b516-5055-8a32-7ab06d0332f6`.
Do not expose or reuse these demo accounts on an internet-facing or real restaurant.

## Reset for another rehearsal

Rerunning setup preserves passwords, sold stock, orders and payments; it is **not**
a destructive reset. Start another empty database, e.g. `fall_02_demo`, and point the
local backend at it. For Compose, stop only the old rehearsal project with
`docker compose -p mise-fall-01 down` (no volume deletion), then use a separate `.env`
with `POSTGRES_DB=fall_02_demo` and project `mise-fall-02`. Different projects get new
database and certificate volumes; trust the new certificate on rehearsal devices.
Keep the old rehearsal available for comparison. Never reset a shared database.

## What should change

| Area | Existing seed | With demo setup |
|---|---|---|
| Menu / kitchen | Eight dishes, five stations, sample T12 order | Preserved |
| Recipe | None | Chicken plate: 250g chicken, one flatbread, 40g of a 500g sauce batch containing 100g tahini |
| Modifiers | None | No bread, No sauce, Extra halloumi (50g); prices unchanged |
| Opening stock | None | Chicken 10000g, bread 100 pieces, tahini 2000g, halloumi 2000g |
| Staff | No default accounts | Owner plus Manager, Waiter, Cashier and Kitchen, using existing default permissions |
| Tables | Free-text label | T1 / T2 guest links and sample T12; no new table registry |

The sample order predates recipe setup and is not deducted retrospectively. Opening
stock is the balance at rehearsal start. New orders use normal stock deduction.
Manager retains the existing operational-only default: sensitive reports/discounts
need explicit owner grants; setup does not silently broaden role permissions.

## Rehearsal checks — record tester, date, build, device and result

1. On staff devices connected to the intended Wi-Fi, sign in as waiter and kitchen;
   open the Grill station. Confirm the same HTTPS origin on each device.
2. Turn `https://<rehearsal-address>/#/table/T1` and `/T2` into QR codes or open those
   exact links. Confirm the displayed table. Local guest links work only on devices
   that trust the private certificate; ordinary guest phones need the separate
   internet-facing site described by ADR-0003. Do not claim that gap is solved here.
3. On T1, order one chicken with No bread and Extra halloumi. Confirm Grill shows
   both modifiers and Milk/Sesame, with no Wheat. This is a synthetic demonstration,
   not a dietary assurance. Verify the bill remains 16.50 USD.
4. Expected stock afterwards: chicken 9750g, bread 100 pieces, tahini 1992g, halloumi
   1950g. Retrying the same order key must not deduct twice. A new Send is a new order.
5. Settle with the cashier. Tips and change stay separate. Each Send has its own bill
   until ADR-0005 and its implementation are accepted; do not imply a shared table bill.
6. Run the existing staff-only outage rehearsal. Card authorization, cloud AI and
   offline printing/cash are not claimed. Keep the server and Wi-Fi powered.
7. Have a teammate repeat setup on a fresh database and perform steps 1–5 unaided.
   Save their result alongside the setup JSON, without credentials.

Automated PostgreSQL setup/retry/permissions and order-to-queue checks provide code
evidence. Real devices, actual QR scanning, LAN timing and independent teammate reset
remain **pending until a person records those checks**; SCRUM-153 is not Done merely
because this setup PR merges.

## Local verification — 25 Nov 2026

- Fresh database → all migrations → setup → second setup: passed; output changed
  from `created: true` to `created: false`, without printing the password.
- Full PostgreSQL backend suite: **400 passed, 0 skipped**, including six setup tests.
- Frontend: **140 tests passed**; lint, format, API check and production build passed.
  Root process checks: **31 passed**. Ruff format/check and whitespace checks passed.
- Installed Edge, real local API and dedicated PostgreSQL demo database: a 390px
  guest order with No bread / Extra halloumi reached the 1440px Grill queue with
  Milk/Sesame and the correct table. These were browser windows, not physical devices.
- [Guest modifier preview](../design/SCRUM-153-modifiers.png) and
  [actual kitchen ticket](../design/SCRUM-153-kitchen.png) use synthetic data only.
- Local Node 25.9 differs from the declared Node 24 range; CI must verify the declared
  runtime. Docker container startup/outage checks and real-device/teammate rehearsal
  were not run locally for this change. The existing backend's recorded-tip downgrade
  guard requires a fresh test database for repeated full-suite runs; it was preserved.
