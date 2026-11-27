# SCRUM-72 — brief figures to evidence

Based on merged main c9a38cc. Continues SCRUM-72 AC1 for the available brief;
does not complete future finding, invoice or shift integrations.

Each populated brief section now has View evidence beside its heading.
One tap opens source records within the brief, preserving the original business
date and timezone. Sales exposes the contributing orders and exact gross,
discount and net amounts. Sold-out history exposes the periods and counted
hours. Price rises expose all cost-change events, not only the three previews.
Pagination retains the same query/date; Back to brief restores keyboard focus.
Closing, refreshing or changing accounts cancels pending evidence reads.

Evidence keeps current-record semantics and warns on changed aggregate rows or
counts. It does not promise an immutable historical snapshot or detect every
possible equal-total source edit. Yesterday's completed period clips open
sold-out spans at its 04:00 end; the separate still-sold-out-now line remains
current availability context.

## Verified locally

- PostgreSQL 18, isolated brief_evidence_test database: 723 backend tests passed,
  zero skipped. Includes reconciliation through the brief's actual recompute
  bodies, pagination, exact costs, tenant/report permission boundaries, invalid
  dates/page bounds and successful-read audit records.
- Frontend: 156 tests passed, including single-tap metric requests, pinned dates
  across pages, price changes, focus restoration and late-account response refusal.
- 31 root process checks passed. Ruff format/check, frontend API contract check,
  formatting, lint, typecheck/production build and whitespace checks passed.
- Edge browser flow passed at 390×844: collapsed brief fits, each evidence type
  opens in one action, no horizontal overflow, Arabic RTL and French evidence,
  desktop preview and empty-section omission.

Browser previews use explicitly synthetic API responses; numerical correctness
is separately verified against real PostgreSQL records. No remote CI, PR,
deployment, paid AI call or production-data use is claimed.

## Previews

- [Phone brief](SCRUM-72-brief-phone.png)
- [Sales records](SCRUM-72-brief-sales.png)
- [Price history](SCRUM-72-brief-prices.png)
- [Sold-out periods](SCRUM-72-brief-sold-out.png)
- [Arabic evidence](SCRUM-72-brief-ar.png)
- [Desktop](SCRUM-72-brief-desktop.png)
