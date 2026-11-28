# Repeatable fall demo — SCRUM-153

This is an isolated synthetic rehearsal, never a production install. It extends the
existing seed with a worked recipe, modifiers, opening stock and demo roles. It does
not generate the 90-day history owned by SCRUM-155 or enable the AI model. Translation
work remains deferred. Ingredients and allergen labels are illustrative test data.

## Pin and record the build

After this PR merges, record the **green-CI commit on main chosen for 8 Dec**,
the selection date and the approving teammate (optionally also a tag). Include all
accepted sprint work. Until that record exists there is no approved demo build.

| Build record | Value |
|---|---|
| Main commit / optional tag | Pending team selection after merge |
| Green CI run | Pending |
| Selection date / approver | Pending |

Fetch, then switch a clean rehearsal checkout to that recorded full commit:

```powershell
git fetch origin
# Replace APPROVED_MAIN_COMMIT with the recorded full SHA, not a branch name.
git switch --detach APPROVED_MAIN_COMMIT
git rev-parse HEAD
```

Keep that revision with the setup JSON and rehearsal results, and use the same
checkout on POS and kitchen. A local pass is not a release approval.

## Local setup (PostgreSQL already installed)

Create a new empty database owned by your development database role, e.g.
`fall_01_demo`. The effective guards are the `_demo` / `_test` database-name
suffix and the unrelated-tenant/account check. APP_ENV=restaurant is allowed:
the optional production/prod check is not a production-install safeguard. Do not run the ordinary
seed or bootstrap first: this command performs both in one data transaction.

For the README's local-development Compose database, from the repo root:

```powershell
docker compose up -d db
docker compose exec db createdb -U restaurant_app fall_01_demo
```

For a separately installed PostgreSQL, the equivalent is
`createdb -h 127.0.0.1 -U restaurant_app fall_01_demo` (enter its password).
From `backend/`, with the existing project dependencies installed:

```powershell
$env:DATABASE_URL = 'postgresql+psycopg://restaurant_app:local_dev_only@127.0.0.1:5432/fall_01_demo'
$env:APP_ENV = 'development'
$env:STAFF_ALLOWED_ORIGINS = 'http://127.0.0.1:5173'
python -m scripts.demo_setup --migrate
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The URL uses the README's local-only `local_dev_only` placeholder; replace it
with your development database password if different. Never reuse it elsewhere. The setup
prompts for a **new demo-only** password, 12–128 characters, shared by these synthetic
accounts: `demo.owner`, `demo.manager`, `demo.waiter`, `demo.cashier`, `demo.kitchen`.
There is no committed default. An unattended rehearsal may supply `DEMO_PASSWORD`
through its environment; remove that variable afterwards. JSON output never includes
passwords or connection strings. It reports restaurant ID, source revision and links.

From `frontend/`, run `npm ci` and `npm run dev -- --host 127.0.0.1`. Open
`http://127.0.0.1:5173`. Local HTTP is a computer-only preview, not phone/offline proof.

## Add the analytics history — SCRUM-155

On this dedicated rehearsal database, before starting the app, optionally run:

```powershell
python -m scripts.demo_history --seed 42 --end-date 2026-11-26
```

This adds 90 completed business days with labelled synthetic cost rises, a slow
station, a peak sell-out and a give-away week. Use a completed end date appropriate
to the rehearsal. Keep its JSON receipt with the build record; a rerun preserves
existing data and verifies the same dataset. Another seed/window requires a fresh
database. Current stock and passwords are preserved. The initial setup command
above continues to work without loading this optional archive.

See [the history guide](SYNTHETIC_HISTORY.md) for the one-command fresh setup,
held-out seeds, exact planted facts, Compose usage and evaluation limits.

## In-restaurant HTTPS rehearsal

Use [the in-restaurant guide](../../deploy/restaurant/README.md) for certificate
trust and allowed origins, **but do not run its ordinary seed or bootstrap first**.
Demo setup performs both; it refuses an ordinarily seeded database.
Do not edit `deploy/restaurant/.env` for rehearsals. From `deploy/restaurant/`, copy
`.env.example` to a dedicated ignored `.env.fall-01.local`, set
`POSTGRES_DB=fall_01_demo`, a fresh database password and the rehearsal address/origin.

```powershell
Copy-Item .env.example .env.fall-01.local
# Edit .env.fall-01.local with the dedicated rehearsal values before continuing.
docker compose -p mise-fall-01 --env-file .env.fall-01.local up -d --build
$env:DEMO_SOURCE_REVISION = git rev-parse HEAD
docker compose -p mise-fall-01 --env-file .env.fall-01.local run --rm --no-deps -e DEMO_SOURCE_REVISION backend python -m scripts.demo_setup
```

The `.local` suffix matches the existing `.gitignore`; keep it on every rehearsal
env file so database passwords stay untracked. Check with
`git check-ignore .env.fall-01.local .env.fall-02.local` from this directory.

The migration service initializes the schema; POSTGRES_DB creates the empty database
in the new project's volume. Pass the same project and env-file flags on every
`up`, `run`, `exec` and `down`. The backend image tag
`mise-restaurant/backend:local` is shared across projects: rebuild with `--build`
from the approved pinned checkout before starting a kept rehearsal. If another
rehearsal occupies ports 80/443, stop that rehearsal first without deleting volumes.
The backend image may lack Git; passing DEMO_SOURCE_REVISION records the host SHA.
The app's restaurant ID remains the seed's `c8fc168c-b516-5055-8a32-7ab06d0332f6`.
Do not expose or reuse these demo accounts on an internet-facing or real restaurant.

## Reset for another rehearsal

Rerunning setup preserves passwords, sold stock, cost history, orders and payments; it is **not**
a destructive reset. Start another empty database, e.g. `fall_02_demo`, and point the
local backend at it. For Compose, stop only the old rehearsal project with
`docker compose -p mise-fall-01 --env-file .env.fall-01.local down` (no volume deletion),
then copy `.env.example` to `.env.fall-02.local`, set `POSTGRES_DB=fall_02_demo` and its
rehearsal values, and run `docker compose -p mise-fall-02 --env-file .env.fall-02.local up -d --build`.
Use those exact flags for the second project's setup `run` as above. For local
PostgreSQL create it with `createdb -h 127.0.0.1 -U restaurant_app fall_02_demo`;
for the README's Compose database use `docker compose exec db createdb -U restaurant_app fall_02_demo`.
Change DATABASE_URL before repeating local setup. Different projects get new
database and certificate volumes; trust the new certificate on rehearsal devices.
Keep the old rehearsal available for comparison. Never reset a shared database.

## What should change

| Area | Existing seed | With demo setup |
|---|---|---|
| Menu / kitchen | Eight dishes, five stations, sample T12 order | Preserved |
| Recipe | None | Chicken plate: 250g chicken, one flatbread, 40g of a 500g sauce batch containing 100g tahini |
| Modifiers | None | No bread, No sauce, Extra halloumi (50g); prices unchanged |
| Opening stock | None | Chicken 10000g, bread 100 pieces, tahini 2000g, halloumi 2000g |
| Cost history | None | Chicken 0.012000 → 0.014400 USD/g (+20%); flatbread 0.300000 → 0.306000 USD/piece (+2%) |
| Staff | No default accounts | Owner plus Manager, Waiter, Cashier and Kitchen, using existing default permissions |
| Tables | Free-text label | T1 / T2 guest links and sample T12; no new table registry |

The two synthetic cost changes go through `change_ingredient_cost` after recipe
setup, attributed to `demo.owner`. They are dated within the previous completed
business day using the shared period resolver, so a fresh setup immediately gives
the pre-shift brief price-rise records. Sign in as `demo.owner` and open
`/#/brief` to inspect them. Against a 5% tolerance, the chicken rise
qualifies and the flatbread rise does not. Current main's brief lists all positive
rises; tolerance-aware brief filtering belongs to SCRUM-88 (#56), not this setup.
No supplier/invoice is invented. Menu selling prices stay unchanged.

Reruns keep these dates and any subsequent cost edits/history; they do not move
events into each new day's brief. Use a fresh demo database when rehearsing on a
later business day or upgrading an older rehearsal that predates these fixtures.
The setup JSON explicitly says when an existing password is preserved and a newly
supplied password is ignored.

The sample order predates recipe setup and is not deducted retrospectively. Opening
stock is the balance at rehearsal start. The old T12 sample line predates derived
allergens too: it has no allergens, while new chicken tickets show Sesame/Wheat
(or Milk/Sesame with No bread / Extra halloumi). Use a newly placed order to
demonstrate allergens; the old ticket is preserved as historical data. New orders use normal stock deduction.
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
   1950g. Verify using the read-only query below. Idempotent retry/no double deduction
   is covered by the automated API test; a new Send is a new order.

   From `deploy/restaurant/`, inspect the four demo balances (same query before/after):

   ```powershell
   docker compose -p mise-fall-01 --env-file .env.fall-01.local exec db psql -U restaurant_app -d fall_01_demo -c "SELECT i.name, i.base_unit, SUM(m.quantity) AS stock FROM ingredients i JOIN stock_movements m ON m.ingredient_id=i.id AND m.restaurant_id=i.restaurant_id WHERE i.restaurant_id='c8fc168c-b516-5055-8a32-7ab06d0332f6' AND i.name IN ('Demo chicken','Demo flatbread','Demo tahini','Demo halloumi') GROUP BY i.name,i.base_unit ORDER BY i.name;"
   ```

   For the README local database, use `docker compose exec db psql` from the repo
   root with the same `-U`, `-d` and `-c` arguments.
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

## Local verification — 27 Nov 2026

- Fresh database → all migrations → setup → second setup: passed; output changed
  from `created: true` to `created: false`, without printing the password.
- Full PostgreSQL backend suite: **735 passed, 0 skipped**, including 14 setup tests.
  The setup tests verify exact cost history, preservation of subsequent price edits,
  immediate visibility in the authenticated brief, and cleanup of their test data.
- Frontend: **152 tests passed**; lint, format, API check and production build passed.
  Root process checks: **31 passed**. Ruff format/check and whitespace checks passed.
- Earlier browser evidence (25 Nov, not repeated for this revision): installed Edge,
  real local API and a dedicated PostgreSQL demo database showed a 390px
  guest order with No bread / Extra halloumi reached the 1440px Grill queue with
  Milk/Sesame and the correct table. These were browser windows, not physical devices.
- [Guest modifier preview](../design/SCRUM-153-modifiers.png) and
  [actual kitchen ticket](../design/SCRUM-153-kitchen.png) use synthetic data only.
- Local Node 25.9 differs from the declared Node 24 range; CI must verify the declared
  runtime. Docker container startup/outage checks and real-device/teammate rehearsal
  were not run locally for this change. The existing backend's recorded-tip downgrade
  guard requires a fresh test database for repeated full-suite runs; it was preserved.
