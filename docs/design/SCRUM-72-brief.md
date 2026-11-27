# SCRUM-72 — brief figures to evidence

Based on merged main df88e6a, including the owner question screen. Continues
SCRUM-72 AC1 for the available brief;
does not complete future finding, invoice or shift integrations.

Each populated brief section now has View evidence beside its heading.
One tap opens source records within the brief, preserving the original business
date and timezone. Sales exposes the contributing orders and exact gross,
discount and net amounts. Sold-out history exposes the periods and counted
hours. Price rises expose all cost-change events, not only the three previews.
Pagination retains the same query/date; Back to brief restores keyboard focus.
Closing, refreshing or changing accounts cancels pending evidence reads.
Paging controls remain mounted while loading. A failed page can be retried at
the same offset, with keyboard focus restored to a usable control. Changing
language preserves the current brief and pending request. Dates, units, channel
and reason values, amounts, filters and explanatory notes render in en/ar/fr.

Evidence keeps current-record semantics and warns on changed aggregate rows or
counts. It does not promise an immutable historical snapshot or detect every
possible equal-total source edit. Yesterday's completed period clips open
sold-out spans at its 04:00 end; the separate still-sold-out-now line remains
current availability context.

## Verified locally

- PostgreSQL 18, fresh isolated brief72_clean_final_test database: 857 backend tests passed,
  zero skipped. Includes reconciliation through the brief's actual recompute
  bodies, 61 price events with tied timestamps across pages, inclusive/exclusive
  business-day boundaries, exact costs, tenant/report permission boundaries,
  invalid dates/page bounds, no-store headers and successful-read audit records.
- Frontend on Node 24.22.1: 168 tests passed, including single-tap requests, pinned
  dates, price changes, focus restoration after paging/retry, pending language
  changes and late-account response refusal.
- 31 root process checks passed. Ruff format/check, frontend API contract check,
  formatting, lint, typecheck/production build and whitespace checks passed.
- One Edge browser test passed at 390×844 with intercepted synthetic responses:
  collapsed brief fits, each evidence type
  opens in one action, no horizontal overflow, Arabic RTL and French evidence,
  desktop preview and empty-section omission.
- An additional Edge smoke run used the real API and PostgreSQL, without API
  interception: actual staff login, all three sources, exact figures/records,
  original request bodies/date, no-store headers, focus return, phone/desktop,
  Arabic RTL/French for each source, no horizontal overflow, and waiter refusal.
  No browser page errors occurred.

The saved previews below are from that real API run against isolated
brief72_live_demo. It contains synthetic 90-day history from SCRUM-155 PR #63
(seed 42, 2026-08-29 through 2026-11-26, 2491 orders), plus one explicitly
synthetic closed fries outage on 26 Nov, 04:05–05:05 Beirut, to exercise the brief.
The extra outage affects no generated orders. This is test data; PR #63's
generator is not copied into or required by this change.

For 26 Nov, the brief and its 27 orders reconcile to USD 811.00 gross,
USD 486.60 discounts and USD 324.40 net; both exact price events and the one-hour
sold-out record agree with the brief. All page-boundary tests use separate data.

A full rerun on the previously used test database hit the existing migration
guard against removing recorded tips. The successful final run used a fresh
empty test database; the guard and retained data were preserved.

No remote CI, new PR, deployment, paid AI call or production-data use is claimed.
Jira remains In Progress pending preview approval and the later PR/review.

## Previews

- [Phone brief](SCRUM-72-brief-phone.png)
- [Sales records](SCRUM-72-brief-sales.png)
- [Price history](SCRUM-72-brief-prices.png)
- [Sold-out periods](SCRUM-72-brief-sold-out.png)
- [Arabic evidence](SCRUM-72-brief-ar.png)
- [French evidence](SCRUM-72-brief-fr.png)
- [Desktop](SCRUM-72-brief-desktop.png)


## Reports and brief presentation refinement

The Show figures action uses the shared solid-green treatment. The action, date
field and selector are all 44px high and aligned at their lower edge. Reports
have a named report header, separated metric cards, a highlighted net-sales card,
record cards and collapsible assumptions. Empty reports retain their scope and
missing-data explanation. Report labels stay tied to the query that produced the
result even while another metric is selected in the form.

The brief keeps its compact phone view while giving sales a clearer hierarchy,
consistent evidence actions, separated sections and an inline details/refresh
footer. Source records remain reachable in one action. Missing producers remain
explicit; this visual change does not add forecasting or scheduled delivery.

Presentation checks: 168 frontend tests, formatting/lint/API consistency and
production build passed; both Edge evidence/brief browser tests passed, including
390px phone, desktop, Arabic RTL, French and the 844px collapsed-brief boundary.
The actual running preview was inspected using real synthetic PostgreSQL records,
including the populated sales report and the empty sold-out report. Backend
calculations and endpoints are unchanged by this presentation refinement.

These new layout screenshots use intercepted synthetic API fixtures, rather than
the separate real-API history previews above:
[desktop report](SCRUM-72-reports-ui-desktop.png),
[phone report](SCRUM-72-reports-ui-phone.png),
[phone brief](SCRUM-72-brief-ui-phone.png).


## Full-width layout and brief evidence drawer

Reports and the brief now fill the available workspace width, using the shared
`--font-ui` family. The brief's price and sold-out highlights wrap without a
two-line clamp.

Each brief evidence action opens a native modal drawer at the inline end of the
screen (right in English/French, left in Arabic). It is full height with a fixed
heading/close control and a separate scrolling records area; on phones it fills
the viewport. The brief remains visible behind it on wider screens. Escape,
close and backdrop click return focus to the original evidence action. Closing
the native dialog before returning focus releases the brief from modal inertness.
The existing dates, scope, paging, retry and current/changed-record notices are
preserved.

Verification: 168 frontend tests, 31 process checks, contract consistency,
formatting, lint and production build passed. Both Edge report/brief flows passed,
including all three evidence sources, 390x844 phone geometry, 1440px desktop,
Arabic/French, RTL drawer placement, Escape/backdrop close and trigger focus.
Native modal focus may move to browser chrome after the last control; the brief
behind it remains inert. The actual Chrome preview was also inspected against
its real API and synthetic PostgreSQL history: the sales drawer contains the
brief's 27 orders, USD 324.40 net and 26 Nov business date. Computed body and drawer
fonts both resolve to the shared Trebuchet MS / Segoe UI / Arial stack.

Backend files are unchanged in this follow-up; the earlier 857-test backend run
is not presented as a new run. No physical-device verification is claimed.

Updated synthetic intercepted-fixture previews:
[desktop drawer](SCRUM-72-brief-drawer-desktop.png),
[phone drawer](SCRUM-72-brief-drawer-phone.png),
[Arabic drawer](SCRUM-72-brief-drawer-ar.png).


## Shared report and brief evidence drawer

The report's View evidence action now uses the same drawer component and styles
as the brief. The report stays in place behind the drawer, and each top-dish
action retains its selected dish. Scope is taken from the displayed result,
including after the form is edited. The drawer opens while records load, has an
independent scroll area and a persistent close control, and prevents background
page scrolling. Close, Escape and backdrop click return focus after the report
controls are re-enabled. Closing an unfinished read aborts it; account changes
clear both report and drawer and reject late responses. Source failures clear
previous figures/records and return focus to Show figures when closing.

Verification: 171 frontend tests, 31 process tests, API consistency, formatting,
lint and production build passed. Both Edge report/brief browser flows passed,
including all brief sources, report phone/880px/1440px geometry, Arabic RTL,
French, Escape/backdrop closing and focus restoration. Focused report tests cover
top-dish filters with edited form values, close during loading, and late reads
after account changes. The actual Chrome preview used the real API and synthetic
PostgreSQL history: the 26 Nov sales report and drawer contain the same 27 orders,
USD 324.40 net and Asia/Beirut scope. Scrolling records kept the heading at the
top and the background page locked. The preview is left open on the report drawer.

Backend files and contract are unchanged by this frontend follow-up. The earlier
857-test backend run is not a new result; no physical-device test is claimed.
New intercepted synthetic-fixture previews:
[report drawer](SCRUM-72-report-drawer-desktop.png),
[phone drawer](SCRUM-72-report-drawer-phone.png),
[Arabic drawer](SCRUM-72-report-drawer-ar.png).


## Review follow-up

This section supersedes the older source-failure behavior above. A transient
report evidence error now preserves the displayed report and offers localized
retry at the requested offset. Prior records/totals are hidden during loading
and errors; permission refusals still clear protected content. Report figure
changes are detected with unchanged record IDs/count. The server supplies a
`period_complete` flag so naturally rolling sold-out time is treated honestly.
Both paging controls remain mounted and focus returns to a usable control.
Brief totals, change warnings and unavailable states are hidden while busy/error.
Generic evidence offsets now reject values beyond 2147483647.

Current checks: **858 backend PostgreSQL tests, zero skipped; 176 frontend tests;
31 root process checks**. Contract generation/type check, Ruff, Prettier, ESLint,
production build and whitespace checks passed.

Actual Chrome and the real API, using a new isolated v2 synthetic history, showed
24 orders and USD 292.00 net for 26 Nov 2026 / Asia/Beirut in both the report and
brief evidence. Both computed fonts match the shared Trebuchet MS / Segoe UI /
Arial stack. Arabic evidence opened on the left. Ask reached the real disabled
endpoint in English and Arabic; no live-model result is claimed.

Separate fixed-clock synthetic browser QA used 51 orders and 51 price events.
Changing a discount after report load triggered a warning with unchanged IDs and
counts. An intentionally injected second-page 503 retained the original report,
hid old records/totals and focused Retry. Keyboard and pointer retry recovered the
same requested offset; the final page contained one record and focused Previous.
Arabic/French messages were localized. Brief prices paged 50+1 and the sold-out
drawer reproduced 3.50 hours from two periods. The failure injection and fixed
clock belong only to the isolated QA harness, not application code or the user
preview.

New actual-preview captures: [report](SCRUM-72-review-report.jpg),
[report drawer](SCRUM-72-review-drawer.jpg),
[Arabic brief drawer](SCRUM-72-review-ar.jpg).
The [retry capture](SCRUM-72-review-retry.jpg) uses the isolated fault-injection
fixture. The attempted new 390px viewport check was blocked by stale browser
control; earlier phone screenshots remain historical evidence. No new physical
phone, Compose, Wi-Fi/outage or real-model evaluation is claimed.
