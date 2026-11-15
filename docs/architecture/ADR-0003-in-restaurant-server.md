# ADR-0003: In-restaurant server for order capture and kitchen dispatch during an outage

Status: Proposed. Not accepted until the team records its decision below.
Date: 2026-11-15
Decision owner: Ahmad Karnib
Jira: [SCRUM-111](https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-111) (US-047a)
Reviewers: Sidra Smadi (architecture, database), Sleiman Koumaira (integration, testing), Theana Mansour (backend)

## Authorization and context

On 2026-11-15 Ahmad asked his assistant to carry out SCRUM-111 in full. That covers
writing this proposal and the bounded proof of concept on its branch
(`deploy/restaurant/`, CI job `restaurant-offline`). It does not stand in for the team
decision ADR-0001 requires, and it does not allow merging before that decision.

ADR-0001 accepted the stack for queued offline order capture (H6a). It deferred H6b:
"offline kitchen dispatch, printing and cash payment". No cloud-only design meets H6b,
and the product may not claim it until an ADR on an in-restaurant server and sync model
is implemented. This is that ADR, for **order capture and kitchen dispatch on staff
devices only**. Printing and cash during an outage are SCRUM-112. Guests' own phones are
out of scope (see G5).

## Context and user need

- **SCRUM-111 AC1:** "Given connectivity is lost, when staff keep working, then order
  capture and kitchen dispatch continue on the local network."
- **Product Vision CF-10 / LB-01:** offline operation is limited to order capture, kitchen
  dispatch, printing and cash payment. Actions that need one global state (loyalty
  redemption, card authorisation) are refused while offline, and the user is told at the
  moment they try.
- **Today:** a device that loses the server keeps orders in its outbox and sends each
  exactly once when it is back (SCRUM-114, H6a). The kitchen receives nothing until then,
  so service stops if the server is on the internet and the internet is down.

## Decision criteria

Hard requirements (an option failing any of these is out):

1. **G1 – Works with no internet path.** Placing an order and seeing it on the right
   station screen work over the restaurant's network alone.
2. **G2 – Secure pages on every device.** Browsers give service workers and
   `crypto.randomUUID` (which creates our Idempotency-Keys, `App.tsx`,
   `domain/attempts.ts`) only to secure contexts: HTTPS, or `localhost` on the device itself.
   A tablet opening `http://192.168.x.x` gets neither.
3. **G3 – One copy of the truth for orders.** CF-10 accepts offline work "but allows two
   copies of the truth"; an option must not create conflicting order records, numbers or
   line statuses.
4. **G4 – Team rules.** No paid service, deployment or new integration without team
   approval. Money stays exact and server-computed; every row stays scoped by `restaurant_id`.
5. **G5 – Guests never install anything.** Product rule: guests order without installing
   an app or creating an account. An option must not ask a guest's phone to trust a
   certificate or join a special network. Guest self-ordering during an outage is not
   required (CF-10 limits offline work to staff operations; the guest banner already says
   "To order, ask your server").

Weighted preferences: setup effort for a restaurant (high: owners will not run complex
IT), reuse of the accepted stack (high: four students, one term), recovery after a power
cut (medium), hardware cost (medium), path to a cloud copy later (medium).

Unknowns: how many restaurants accept a small computer on site (ADR-0001 listed this
as an open question), device trust setup on real staff phones, and Lebanese hardware prices.

## Options considered

### Option A – The restaurant's own server is the system (recommended)

The accepted stack (PostgreSQL, FastAPI, the built PWA) runs with Docker Compose on one
always-on computer in the restaurant. Caddy serves everything on one HTTPS address with
certificates from its own local authority, which issues and renews them with no
internet. Every staff device talks only to this computer.

- G1 pass: nothing in order capture or dispatch leaves the building.
- G2 pass: HTTPS on the local address, once each device trusts the restaurant's root
  certificate.
- G3 pass: one database, one writer. No sync, so no conflicts, and display numbers stay
  unique per business day.
- G5 pass by keeping guests off this server: a guest's phone cannot trust the private
  certificate, and on mobile data it cannot reach a local address at all. The guest menu
  and guest ordering (SCRUM-54, SCRUM-55) need an internet-facing site, which is not
  decided yet. During an outage guests order through staff.
- Cost: one small computer, ideally on a UPS. Failure mode: if that computer stops, the
  kitchen stops receiving orders. Devices still keep unsent orders in their outbox
  (SCRUM-114) and send them once when it returns.
- Gives up for now: a cloud copy, and the guest menu and guest ordering from this server.
  Remote owner access, multi-branch views, guest pages, off-site backup and cloud AI need
  a later ADR on an internet-facing site and replication.

### Option B – Cloud server as the truth, plus a local failover server with two-way sync

- G1 pass while the local server works. G3 at risk: two writers during an outage need
  conflict rules for orders, line statuses, payments and per-day display numbers, and a
  named person to resolve them (CF-10). Staff sessions and menu changes must be copied too.
- Highest effort: failover detection, split-brain protection, replay of both directions.
  Not feasible this term without dropping G3.
- G5 pass, and guests on mobile data could still reach the cloud during the restaurant's
  outage. But their orders would not reach the local kitchen until sync, so this does not
  help dispatch.

### Option C – Devices talk to each other directly (WebRTC), no server

- G1 only after pairing: browsers need a signalling channel, which needs a server or a
  manual exchange (e.g. QR codes) each time a device restarts. No shared durable store,
  and the kitchen screen holds the truth while it is on. G3 at risk when two screens
  disagree. G5: guests are not part of it. Rejected as fragile for a busy service.

### Simpler baseline – defer (stay cloud-only)

Order capture keeps queuing on devices (H6a). The kitchen works from paper or shouting
until the internet returns. Zero cost and effort, but it fails SCRUM-111 AC1 and CF-10.
G5 is unaffected: guests keep the internet path whenever it works.
Preferable only if the team decides restaurants will not accept on-site hardware.

## Evidence and experiments

- **Proof of concept (this branch):** `deploy/restaurant/compose.yml`, `Caddyfile`,
  `web.Dockerfile`; CI job `restaurant-offline` runs the stack on a Docker network marked
  `internal` (no route outside the host, `compose.outage.yml`). `outage_check.py` then
  (1) confirms public addresses are unreachable, (2) loads the app page and service worker
  over HTTPS verified against the restaurant's root certificate, (3) signs in with a
  Secure `__Host-` cookie, (4) opens every station screen over `wss://`, (5) places an
  order and (6) checks that a station receives `ticket.created` live and lists the order.
  The result is the CI run on the SCRUM-111 pull request. It proves the **server side**:
  a script talks to the server, not a browser.
- **Secure contexts:** MDN, "Secure contexts" and "Crypto: randomUUID() method"
  (developer.mozilla.org, read 2026-11-15): service workers and `randomUUID` are secure-context only.
- **Offline certificates:** Caddy documentation, "Automatic HTTPS → Local HTTPS" and the
  `tls internal` directive (caddyserver.com/docs): a local authority issues and renews
  short-lived certificates without an external CA; devices must trust its root.
- **Network isolation in the test:** Docker documentation, Compose `networks.internal`
  (docs.docker.com): an internal network has no external connectivity.
- **In-repo constraints:** kitchen notifications are delivered in process
  (`app/kitchen_live.py`), so the server runs one backend process. Staff cookies outside
  development are `__Host-` and Secure (`app/staff_auth.py`), which also needs HTTPS.
- **Browser offline flag (review fix):** a device's browser may report offline when
  only the internet is gone. Before this change, that flag alone paused the kitchen
  display and blocked actions even though the local server still answered. Now a server
  answer outranks the flag (`connectivity.ts`, `KitchenWorkspace.tsx`), shown by unit
  tests and a browser test (`e2e/offline.e2e.ts`) that reports offline while the
  server keeps answering.
- **Not measured yet (must pass on real devices before this ADR is accepted for a real
  restaurant):** Android and iOS staff devices with the installed certificate, with the
  router's internet unplugged. Does the browser report offline, and does the phone stay on
  a Wi-Fi network that has no internet (some phones switch to mobile data and lose the
  local server)? Also load on low-end hardware and recovery after a hard power cut.

## Recommendation

**Option A.** It is the only option that passes every hard requirement with the stack the
team already accepted. It keeps one copy of the truth and needs no new paid service.
Confidence: medium-high for G1–G3 on the server side (shown in CI) and in the browser
logic (unit and browser tests); medium for real staff devices and setup effort until the
device checks above are done.

## Security, privacy and product consequences

- Only ports 80 and 443 are exposed on the restaurant network. PostgreSQL and the API
  publish no port. Caddy is the only client the backend trusts for forwarded addresses.
- The root certificate's private key stays on the server (`caddy-data` volume). Anyone
  with that volume could impersonate the server on the restaurant network, so the
  computer must be kept physically secure.
- One-time setup on each device: trust the root certificate. If the `caddy-data` volume is
  lost, every device must trust a new one.
- Actions that need the internet (future card authorisation, loyalty, owner summaries,
  cloud AI, off-site backups) must be refused while offline, with a notice (CF-10,
  SCRUM-113).
- **Backups are a precondition for any real install.** This computer holds the only copy
  of orders and payment records. Before a restaurant relies on it, a scheduled local
  backup must run, for example a nightly `pg_dump` to a second disk or a USB drive (see
  the install guide), and a restore must have been tried once. Off-site backup waits for
  the replication ADR.
- Rollback: the cloud-only setup is unchanged. Dropping this means not installing the
  in-restaurant stack.

## Team approval

| Person | Decision | Date | Where |
|---|---|---|---|
| Ahmad Karnib | Proposed (decision owner) | 2026-11-15 | SCRUM-111 pull request |
| Sidra Smadi | Pending | | |
| Sleiman Koumaira | Pending | | |
| Theana Mansour | Pending | | |

Do not mark this ADR Accepted on an AI recommendation alone.

## Revisit triggers

- A restaurant needs data off-site: owner phone summaries (US-040), several branches,
  or off-site backups. That calls for a replication ADR on top of Option A.
- Pilot restaurants refuse on-site hardware or device certificate setup. A public domain
  name with a publicly trusted certificate for the local address would remove the
  per-device step, and could let guests on the restaurant Wi-Fi use this server. It needs a
  domain and periodic internet access to renew.
- One backend process cannot keep up with a busy service. That needs a shared
  notification channel before a second process.
