# SCRUM-147 - daily sales findings

## Hourly baseline

`app/insights/sales_baseline.py` consumes the existing catalog's single-day
`sales_breakdown` results with `by=hour`. Callers supply the restaurant business
date from the catalog.

For each hour, use the same hour on the eight immediately preceding matching
weekdays. Tenant, timezone and channel selection must match. Calculate one
currency at a time; never add or rank USD against LBP amounts.

The provisional method uses Tukey fences: Q1/Q3 are medians of the sorted lower
and upper four samples; IQR = Q3 - Q1. Ordinary values lie inclusively within
`Q1 - 1.5*IQR` and `Q3 + 1.5*IQR`, widened to at least median +/- 25% of its
absolute value (`MIN_RELATIVE_BAND`). This avoids a zero-width band for flat,
nonzero history without narrowing wider learned variation. The expected value
is the historical median. There is no global absolute money cutoff; bounds
scale with that restaurant's matching observations. The API labels the historical
median as an estimate and preserves fractional cents with Decimal arithmetic.

Candidates are ordered by absolute deviation from the median within the selected
currency, ties by hour; default maximum three. A candidate states the observation,
estimated normal, bounds and all eight dated training values.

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

## Publication and evidence

The API checks at startup and every minute. It saves one report per restaurant
for the latest business day completed at the local 04:00 rollover, including
days without recorded sales. When comparison history is missing, the scheduler
waits at least 20 minutes before retrying that restaurant's completed day. Both
the brief and Daily suggestions on the Ask page use the published report when
one is available. If a findings query fails or a saved report is invalid, the
brief returns its other sections and shows findings as unavailable. Migration
`0033` adds the report table.

A PostgreSQL transaction lock lets a worker skip a restaurant another worker
is publishing for. Set `DAILY_FINDINGS_SCHEDULER=off` to disable automatic
publication in tests. The application starts the scheduler by default.

For each flagged hour, SCRUM-143 compares that same hour with the recorded date
closest to the median, using the most recent date to settle ties. The finding
shows the largest supported contributor and names the comparison date. The
comparison identifies where the change appears in the order records.
Establishing why it happened requires separate evidence. The app indicates
when the records do not show a single clear contributor.

The evidence drawer opens the orders for the flagged hour across the target date
and all eight sample dates. Each relevant order shows its share of the chosen
contributor, so the difference between the two comparison dates can be checked
against the records. The drawer flags updated figures when the source data changes.

## Synthetic validation - 29 Nov 2026

Seeds 42 and 73 each supply 34 eligible business days after eight weeks of history.
The check detected all seven planted discount days and flagged sales decreases
on three other days per seed. That gives 70% precision and 100% recall for
detecting the planted discount days. Nineteen comparison days had empty reports
with normal status in each run.

The PostgreSQL test also shows that six discounted orders reconcile to a
`-90.00 USD` contributor even when a different hour makes the full day's sales
increase. Run `pytest -s tests/test_daily_findings.py` with a dedicated PostgreSQL
test database to reproduce the checks.
