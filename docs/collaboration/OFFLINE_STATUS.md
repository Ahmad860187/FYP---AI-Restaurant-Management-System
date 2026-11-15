# Connection status (SCRUM-113)

The banner above every screen shows a lost connection and elapsed seconds. The
same banner appears inside the order review dialog, where a modal would otherwise
hide it. English, Arabic and French use the existing language settings. The start
time survives route changes and reloads in the same tab when session storage is
available; the elapsed counter does not repeatedly announce itself to screen readers.

Browser offline events show the banner immediately. A fresh public menu request,
using the configured API origin and `cache: no-store`, checks the server every ten
seconds. Requests time out after eight seconds. This also detects server/network
failure when the browser still reports online. A browser online event triggers a
check; it does not declare recovery by itself. A fresh API response below HTTP 500
clears the banner. Authentication/permission errors remain ordinary API errors.
The server's answer outranks the browser's offline flag: with an in-restaurant
server ([ADR-0003](../architecture/ADR-0003-in-restaurant-server.md), Proposed) the
local network can work while the internet is down, so a device whose browser reports
offline resumes ordering and the kitchen display once a check reaches the server. It
pauses again only on a new offline event or a failed request. Trade-off: if such a device
then really loses the Wi-Fi, no new offline event fires, so the first tap before the next
ten-second check is sent and ends as "not confirmed" rather than "No request was sent".
Its Idempotency-Key keeps a retry safe.
Background detection can take up to eighteen seconds, and browser timer throttling
may delay checks in inactive tabs. The displayed time starts at detection.

`connectionFetch` guards server mutations before sending. `requireConnection`
also guards staff commands such as fetching reports. Offline attempts explain that
no request was sent. If a write was sent but its response was lost, feedback says
the result is uncertain and must be checked before retrying. No mutation is retried
by the monitor; order drafts and existing idempotency keys stay in the current UI.
Kitchen actions continue to require a fresh station queue after recovery.

The [offline order outbox](OFFLINE_OUTBOX.md) from PR #39 stores orders only
when the user explicitly chooses to save them on this device. Its sender alone
bypasses the mutation guard and reuses the original Idempotency-Key, allowing
safe recovery while the outage banner is still visible. Ordinary order submissions,
discounts, and future card/loyalty actions retain the guard. Order-specific feedback
explains the save/retry choices; other interrupted writes still need verification.
Blocked taps do not invalidate a recovery check already in flight. Discounts check
connectivity before creating a pending attempt, so an unsent discount stays editable.

The banner surrounds all routes, including guest, kitchen, staff and bills.
Full offline kitchen dispatch and payment processing remain separate work.

Tests cover blocked order confirmation with draft preservation, no automatic
resubmission, network and server failure, verified recovery, caller cancellation,
timeouts, stale responses, translated banners, and timer continuity. Browser
tests in `frontend/e2e/offline.e2e.ts` use synthetic API responses and need no DB.
