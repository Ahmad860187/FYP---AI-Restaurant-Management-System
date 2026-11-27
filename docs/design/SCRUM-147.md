# SCRUM-147 — hourly sales baseline calculation slice

This starts the calculation that can be built while upstream work is pending.
It does not produce published findings or complete SCRUM-147.

## What is implemented

`app/insights/sales_baseline.py` consumes the existing catalog's single-day
`sales_breakdown` results with `by=hour`. No new upstream API or database schema
is introduced. Callers supply the restaurant business date from the catalog.

For each hour, use the same hour on the eight immediately preceding matching
weekdays. Tenant, timezone and channel selection must match. Calculate one
currency at a time; never add or rank USD against LBP amounts.

The provisional method uses Tukey fences: Q1/Q3 are medians of the sorted lower
and upper four samples; IQR = Q3 - Q1. Ordinary values lie inclusively within
`Q1 - 1.5*IQR` and `Q3 + 1.5*IQR`, widened to at least median +/- 25% of its
absolute value (`MIN_RELATIVE_BAND`). This avoids a zero-width band for flat,
nonzero history without narrowing wider learned variation. The expected value
is the historical median. There is no global absolute money cutoff; bounds
scale with that restaurant's matching observations. Decimal arithmetic retains
exact values; estimated medians can contain fractional cents. A future public
response must label estimates and format money through `metrics.fixed`.

Candidates are ordered by absolute deviation from the median within the selected
currency, ties by hour; default maximum three. A candidate states the observation,
estimated normal, bounds and all eight dated training values. These are internal
calculation objects, not a new API contract or a claim about the cause.

## Missing data and limits

- For the own-POS catalog, a day with `status: ok` and net sales in the requested
  currency is recorded: omitted hours mean `0.00`, both in history and on the
  target day. For example, eight weeks of 100 at 20:00 followed by no orders at
  20:00 on a day recorded at other hours yields a zero-sales candidate, delta -100.
- An absent whole comparison date, an `unavailable` day, or a day without any
  net sales in the requested currency stays missing. Do not infer one currency's
  coverage from another. No candidate is calculated from an incomplete history.
- No target records for the requested currency means unavailable, not normal.
  A reported exact zero remains a valid observation.
- Reject mixed tenants/timezones/channels, duplicate comparison days or buckets,
  invalid money and multi-day input. Check completed business days only; never
  train on the target, future dates, other weekdays or history older than eight weeks.
- Do not pass incomplete external imports as recorded POS days. No inference about
  closed days, holidays, promotions or structural changes is added. The first
  iteration only checks hourly net sales from trusted catalog results.
- Eight weeks, the fence multiplier and the 25% minimum band are provisional
  choices to evaluate against SCRUM-155. A zero median with zero historical spread
  still has a zero-width band, so any new activity is a novelty candidate. These
  controlled tests establish behavior, not a pilot false-alarm rate.

## Still required before end-to-end delivery

- SCRUM-143/#61: integrate verified causes and their source records. Ask for the
  target day versus the same weekday one week earlier (or a representative median
  week's actual date). Label the actual date comparison; a period comparison must
  not be presented as explaining the eight-week median deviation.
- SCRUM-72: attach actual one-action evidence for target and comparison inputs.
- SCRUM-155: evaluate planted problems and ordinary days on independent synthetic
  history; record precision/recall and tune the method before making quality claims.
- Read-only orchestration, permissions, consistent snapshots, daily scheduling,
  persistence/idempotency as needed, brief and suggestions integration, user-facing
  missing/no-unusual-change states and other finding types remain unimplemented.

No language model, real-model quality claim, translation, automatic action or
teammate-owned implementation is added. This calculation slice can be reviewed
independently; merging it does not complete or unblock all of SCRUM-147.

## Acceptance coverage of this PR

| Criterion | Delivered here | Remaining |
|---|---|---|
| AC1: capped daily findings with size, cause and evidence | Internal candidates capped at three, with exact deviation amounts | Daily check, verified causes, one-action evidence and published findings |
| AC2: compare with this restaurant's own normal day/time | Tested eight-week matching-weekday/hour calculation | Tune and validate on SCRUM-155; add authenticated data orchestration |
| AC3: do not fill the list when nothing unusual happened | Distinct internal normal, incomplete and unavailable outcomes | User-facing states and integration |
| AC4: feed brief and daily suggestions | No integration in this slice | Connect to SCRUM-68 and SCRUM-148 after the required inputs are verified |

## Validation — 27 Nov 2026

- 39 calculation tests: 36 controlled catalog-result cases and three real PostgreSQL
  catalog integrations. These cover omitted zero-sales hours, quiet history,
  unavailable whole days, currency coverage, relative-band boundaries and wider
  learned variation, plus exact discounts and 01:30 business-date assignment.
- Full backend suite on fresh isolated PostgreSQL 18: 853 passed, 0 skipped.
  Ruff formatting and lint passed.
- Root process checks: 31 passed. Frontend API type check, formatting, lint,
  152 tests and production build passed. Local Python 3.14.4 and Node 25.9.0;
  hosted CI separately validates the project's Python 3.13 and Node 24 versions.
- No frontend source, API schema, model prompt or catalog registration is changed
  by this calculation correction. No local browser/container rerun.
- No official SCRUM-155 precision/recall result or deployed feature is claimed by
  these tests. Hosted CI is separate evidence, reported in the PR.
