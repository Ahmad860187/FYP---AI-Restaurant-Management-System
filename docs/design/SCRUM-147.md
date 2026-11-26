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
`Q1 - 1.5*IQR` and `Q3 + 1.5*IQR`. The expected value is the historical median.
Bounds are learned from that restaurant's matching observations. There is no
fixed money or percentage cutoff. Decimal arithmetic retains exact values;
estimated medians can contain fractional cents and need labelled formatting in
a future public response.

Candidates are ordered by absolute deviation from the median within the selected
currency, ties by hour; default maximum three. A candidate states the observation,
estimated normal, bounds and all eight dated training values. These are internal
calculation objects, not a new API contract or a claim about the cause.

## Missing data and limits

- A missing day/hour is not a zero. It is reported as missing, including an hour
  present in history but absent from the target. Other fully supported hours can
  still yield candidates; callers must retain the incomplete-check state.
- No target records for the requested currency means unavailable, not normal.
  A reported exact zero remains a valid observation.
- Reject mixed tenants/timezones/channels, duplicate comparison days or buckets,
  invalid money and multi-day input. Check completed business days only; never
  train on the target, future dates, other weekdays or history older than eight weeks.
- No inference about imported-data completeness, closed days, holidays, promotions
  or structural changes. The first iteration only checks reported hourly net sales.
- Eight weeks and the fence multiplier are provisional choices to review against
  SCRUM-155. Zero historical spread yields a zero-width band and can over-alert;
  these controlled tests establish behavior, not a pilot false-alarm rate.

## Still required before end-to-end delivery

- SCRUM-143/#61: integrate verified causes and their source records. Its comparison
  period and the learned baseline must be distinguished; a day-over-day explanation
  must not be presented as explaining the eight-week median deviation.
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

- 25 new tests: 24 controlled catalog-result cases and one real PostgreSQL catalog
  integration. The latter checks exact net sales after a discount and 01:30 orders
  belonging to the previous business day, including history across time offsets.
- Full backend suite on isolated PostgreSQL 18: 746 passed, 0 skipped.
- Root process checks: 31 passed. Ruff formatting/lint and staged whitespace checks pass.
- No frontend, API schema, model prompt or catalog registration changed. Browser
  and frontend checks were not repeated for this calculation-only slice.
- No official SCRUM-155 precision/recall result, remote CI run or deployed feature
  is claimed by these tests.
