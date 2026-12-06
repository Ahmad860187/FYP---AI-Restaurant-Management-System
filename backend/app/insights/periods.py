"""Turn a requested period into exact business dates and say what was assumed.

Pure date arithmetic on business dates. The 04:00 rollover and the timezone are
applied by PostgreSQL in ``app.insights.metrics``, as for order numbers.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

from app.errors import ApiError
from app.schemas.insights import WEEKDAYS, Period

DAY = timedelta(days=1)
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


@dataclass
class ResolvedPeriod:
    start: date
    end: date
    description: str
    defaults: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def show(value: date) -> str:
    """'Fri 13 Nov 2026', the same in every locale."""
    weekday = WEEKDAYS[value.weekday()][:3].title()
    return f"{weekday} {value.day} {MONTHS[value.month - 1]} {value.year}"


def _preset(preset: str, today: date) -> tuple[date, date]:
    monday, first = today - timedelta(days=today.weekday()), today.replace(day=1)
    return {
        "today": (today, today),
        "yesterday": (today - DAY, today - DAY),
        "this_week": (monday, today),
        "last_week": (monday - 7 * DAY, monday - DAY),
        "last_7_days": (today - 7 * DAY, today - DAY),
        "this_month": (first, today),
        "last_month": ((first - DAY).replace(day=1), first - DAY),
    }[preset]


def preset_dates(today: date) -> str:
    """Every preset's dates on ``today``, for the runtime model's context line (ADR-0004
    Rule 3 sends dates only), so a model that writes dates still matches the preset."""
    parts = []
    for name in (
        "today",
        "yesterday",
        "this_week",
        "last_week",
        "last_7_days",
        "this_month",
        "last_month",
    ):
        start, end = _preset(name, today)
        parts.append(
            f"{name} {start.isoformat()}" + ("" if start == end else f" to {end.isoformat()}")
        )
    return "; ".join(parts)


# Defaults stated in an answer's basis; app.ai.wording translates each one for Arabic.
DEFAULT_PERIOD = "No period was given, so the last 7 complete business days were used."
COMPARE_SAME_WEEKDAY = (
    "No comparison period was given, so the same weekday one week earlier was used."
)
COMPARE_DAYS_BEFORE = (
    "No comparison period was given, so the same number of business days just before was used."
)
COMPARE_SAME_TIME = (
    "Today is not over, so both periods are counted for the same length of time, up to now."
)
COMPARE_SAME_DAYS = (
    "The months have different lengths, so both are counted for the same number of days "
    "from the 1st."
)


def resolve(period: Period | None, today: date) -> ResolvedPeriod:
    """``today`` is the restaurant's current business date."""
    defaults: list[str] = []
    if period is None or period == Period():
        period = Period(preset="last_7_days")
        defaults.append(DEFAULT_PERIOD)
    if period.start_date is not None:
        start, end = period.start_date, period.end_date or period.start_date
        meaning = "the dates asked for"
    elif period.weekday is not None:
        yesterday, target = today - DAY, WEEKDAYS.index(period.weekday)
        start = yesterday - timedelta(days=(yesterday.weekday() - target) % 7)
        start = end = start - timedelta(weeks=period.weeks_back)
        name = period.weekday.title()
        meaning = f"{name} = the most recent completed {name}"
        if period.weeks_back:
            meaning += f", {period.weeks_back} week(s) earlier"
    else:
        start, end = _preset(period.preset or "last_7_days", today)
        meaning = (period.preset or "").replace("_", " ")
    if start > today:
        raise ApiError(422, "period_in_future", f"The period starts after today ({show(today)}).")
    notes = []
    if end > today:
        end = today
        notes.append(f"Days after today ({show(today)}) were left out.")
    if end == today:
        notes.append(f"Today ({show(today)}) is still in progress, so its figures can change.")
    span = show(start) if start == end else f"{show(start)} to {show(end)}"
    return ResolvedPeriod(start, end, f"{meaning} = {span}", defaults, notes)
