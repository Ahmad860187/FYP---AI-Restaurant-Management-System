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
Background detection can take up to eighteen seconds, and browser timer throttling
may delay checks in inactive tabs. The displayed time starts at detection.

`connectionFetch` guards server mutations before sending. `requireConnection`
also guards staff commands such as fetching reports. Offline attempts explain that
no request was sent. If a write was sent but its response was lost, feedback says
the result is uncertain and must be checked before retrying. No mutation is retried
by the monitor; order drafts and existing idempotency keys stay in the current UI.
Kitchen actions continue to require a fresh station queue after recovery.

Card authorisation and loyalty redemption have no runtime flows yet. Their future
API commands must use the shared guard. This ticket does not add those features,
durable offline drafts, an outbox, payment processing, offline kitchen dispatch or
conflict resolution (SCRUM-111/114). Changes entered in the current tab are not a
promise of durable storage; the banner states that unsaved changes are not sent
automatically.

The QR menu PR #32 is independent: the banner lives in `main.tsx` around the routed
application so it can also cover its guest screen when that PR is merged.

Tests cover blocked order confirmation with draft preservation, no automatic
resubmission, network and server failure, verified recovery, caller cancellation,
timeouts, stale responses, translated banners, and timer continuity. Browser
tests in `frontend/e2e/offline.e2e.ts` use synthetic API responses and need no DB.
