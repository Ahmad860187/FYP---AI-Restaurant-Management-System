# In-restaurant server

SCRUM-111 · [ADR-0003](../../docs/architecture/ADR-0003-in-restaurant-server.md) (**Proposed**:
do not install this in a real restaurant until the team accepts the ADR).

One small computer in the restaurant runs the whole system: database, API and app. Tablets,
phones and the kitchen screens open it over the restaurant's Wi-Fi. When the internet goes
down, nothing they use needs it, so **taking orders and sending them to the kitchen carry on**.

What this does **not** cover yet: printing and cash during an outage (SCRUM-112), a copy of
the data in the cloud, backups and remote access for the owner. Actions that need a single
global state (card authorisation, loyalty) must be refused while offline (CF-10).

## What you need

- An always-on computer with 4 GB of RAM or more and Docker Engine with Compose v2,
  wired to the restaurant's router. A small UPS keeps it running through short power cuts.
- A fixed local address for it: reserve one in the router (DHCP reservation), e.g. `192.168.1.20`.
- The internet once, to download the images during installation and for updates.

## Install

```bash
cd deploy/restaurant
cp .env.example .env          # then fill in every value
docker compose up -d --build  # starts db, runs migrations, backend, then the HTTPS front door
```

First time only, create the restaurant data and its owner (synthetic demo data for now):

```bash
docker compose run --rm --no-deps backend python -m scripts.seed
docker compose run --rm --no-deps backend python -m scripts.staff --restaurant <restaurant id> --login <owner login>
```

The owner sets their own password at the prompt; no default password exists.

## Trust the restaurant's certificate on each device (once)

The app must run on HTTPS: browsers only allow its offline features (service worker) and the
safe-retry keys for orders (`crypto.randomUUID`) on secure pages. Caddy issues the certificate
from the restaurant's own authority, offline. Copy its root certificate:

```bash
docker compose cp web:/data/caddy/pki/authorities/local/root.crt ./restaurant-root.crt
```

Install `restaurant-root.crt` as a trusted **CA certificate** on every device:

- **Android:** Settings → Security → Encryption & credentials → Install a certificate → CA
  certificate (menu names vary by phone).
- **iPhone / iPad:** open the file, install the profile in Settings, then turn it on under
  General → About → Certificate Trust Settings.
- **Windows:** open the file → Install Certificate → Local Machine → Trusted Root
  Certification Authorities.
- **macOS:** add it to the System keychain in Keychain Access and set it to Always Trust.

Then open `https://192.168.1.20` (your address) and add the app to the home screen.
Keep the `caddy-data` volume: deleting it creates a new authority that every device must trust again.

## Check that an outage does not stop service

CI runs `restaurant-offline` on every pull request. It starts this stack on a Docker network with
no route to the internet (`compose.outage.yml`), proves the internet is unreachable, then signs
in, opens every station screen over `wss://`, places an order and checks that the kitchen
receives it live and lists it (`outage_check.py`).

In the restaurant: unplug the router's internet cable, place an order on a tablet and watch it
appear on the station screen.

## Good to know

- Only ports 80 and 443 are open on the network. The database and API are reachable only
  through Caddy.
- The backend runs one process on purpose: kitchen notifications are delivered in memory.
- If the server itself is down, devices keep unsent orders in their outbox and send them once,
  with the same key, when it is back (SCRUM-114). The kitchen sees them only then.
- Updating: `git pull`, then `docker compose up -d --build` while the internet is available.
