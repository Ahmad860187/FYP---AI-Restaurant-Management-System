"""SCRUM-147 calculation only: unusual hourly net sales, not publishable findings.

Inputs are the existing catalog's single-day sales_breakdown results (by=hour).
Compare each hour with the same hour on the previous eight matching weekdays,
for one tenant, timezone, channel selection and currency. Missing rows are not zero.
No database/model call, scheduling, cause attribution or app integration lives here.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from statistics import median

from app.schemas.common import Currency
from app.schemas.insights import MetricResult

BASELINE_WEEKS = 8
FENCE = Decimal("1.5")
CENT = Decimal("0.01")


@dataclass(frozen=True)
class SalesCandidate:
    hour: int
    currency: Currency
    observed: Decimal
    expected: Decimal  # historical median; an estimate, not a forecast or cause
    lower: Decimal
    upper: Decimal
    history: tuple[tuple[date, Decimal], ...]

    @property
    def difference(self) -> Decimal:
        return self.observed - self.expected


@dataclass(frozen=True)
class MissingSales:
    hour: int
    dates: tuple[date, ...]  # target and/or comparison dates without a reported value


@dataclass(frozen=True)
class SalesCheck:
    candidates: tuple[SalesCandidate, ...] = ()
    missing: tuple[MissingSales, ...] = ()
    unavailable_reason: str | None = None

    @property
    def complete(self) -> bool:
        """All observed/comparison hours were checked; never a completeness claim for imports."""
        return self.unavailable_reason is None and not self.missing


def _day(result: MetricResult, reference: MetricResult) -> date:
    meaning, expected = result.interpretation, reference.interpretation
    if result.metric != "sales_breakdown" or meaning.filters.get("by") != "hour":
        raise ValueError("Use hourly sales_breakdown results.")
    if (meaning.restaurant_id, meaning.timezone, meaning.filters.get("channel")) != (
        expected.restaurant_id,
        expected.timezone,
        expected.filters.get("channel"),
    ):
        raise ValueError("Do not mix restaurants, timezones or channel selections.")
    if meaning.period.start_date != meaning.period.end_date:
        raise ValueError("Each input must cover exactly one business day.")
    return meaning.period.start_date


def _amounts(result: MetricResult, currency: Currency) -> dict[int, Decimal]:
    if result.status == "unavailable":
        return {}
    found = {}
    for row in result.rows:
        try:
            hour = int(row.key)
            if str(hour) != row.key or not 0 <= hour < 24:
                raise ValueError
        except (TypeError, ValueError) as error:
            raise ValueError("An hourly row needs its catalog key (0 through 23).") from error
        for measure in row.measures:
            if measure.name != "net_sales" or measure.unit != currency:
                continue
            try:
                amount = Decimal(measure.value)
                if not amount.is_finite() or amount != amount.quantize(CENT):
                    raise ValueError
            except (InvalidOperation, ValueError) as error:
                raise ValueError(
                    "Net sales must be finite exact money with at most 2 decimals."
                ) from error
            if hour in found:
                raise ValueError("Duplicate hourly net-sales value for this currency.")
            found[hour] = amount
    return found


def detect_hourly_sales(
    current: MetricResult,
    history: list[MetricResult],
    *,
    today: date,  # the catalog's restaurant business date, not the host's calendar date
    currency: Currency,
    limit: int = 3,
) -> SalesCheck:
    """Tukey fences from eight weekly samples; equality with a fence is ordinary.

    Q1/Q3 are medians of the sorted lower/upper four samples; bounds are
    Q1 - 1.5*IQR and Q3 + 1.5*IQR. The expected value is the eight-sample median.
    These are learned monetary bounds, not a global money/percentage cutoff.
    Return the largest absolute deviations within the requested currency, ties by hour.
    Candidates still require SCRUM-143 causes and evidence before publication.
    """
    currency = Currency(currency)
    if type(limit) is not int or limit < 1:
        raise ValueError("limit must be a positive integer.")
    target = _day(current, current)
    if target >= today:
        raise ValueError("Only a completed restaurant business day can be checked.")
    dates = tuple(target - timedelta(weeks=n) for n in range(BASELINE_WEEKS, 0, -1))
    days = {}
    for previous in history:
        day = _day(previous, current)
        if day not in dates:
            continue  # never learn from another weekday, the target, future or stale data
        if day in days:
            raise ValueError("Duplicate history for a business day.")
        days[day] = _amounts(previous, currency)
    observed = _amounts(current, currency)
    if not observed:
        return SalesCheck(unavailable_reason="No target-day net-sales values for this currency.")
    hours = sorted(set(observed).union(*(set(values) for values in days.values())))
    candidates, missing = [], []
    for hour in hours:
        gaps = [day for day in dates if hour not in days.get(day, {})]
        if hour not in observed:
            gaps.append(target)
        if gaps:
            missing.append(MissingSales(hour, tuple(gaps)))
            continue
        samples = tuple((day, days[day][hour]) for day in dates)
        values = sorted(amount for _, amount in samples)
        q1, q3 = median(values[:4]), median(values[4:])
        lower, upper = q1 - FENCE * (q3 - q1), q3 + FENCE * (q3 - q1)
        if observed[hour] < lower or observed[hour] > upper:
            candidates.append(
                SalesCandidate(
                    hour, currency, observed[hour], median(values), lower, upper, samples
                )
            )
    candidates.sort(key=lambda candidate: (-abs(candidate.difference), candidate.hour))
    return SalesCheck(tuple(candidates[:limit]), tuple(missing))
