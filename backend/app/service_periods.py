"""Shared restaurant-local service periods."""

from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from app.models import BUSINESS_DAY_ROLLOVER_HOURS

Part = Literal["morning", "lunch", "evening"]
START_HOURS: dict[Part, int] = {
    "morning": BUSINESS_DAY_ROLLOVER_HOURS,
    "lunch": 12,
    "evening": 17,
}


def daypart_windows(day: date, zone: ZoneInfo) -> dict[Part, tuple[datetime, datetime]]:
    """Return start-inclusive, end-exclusive windows for a local business day."""
    starts = [datetime.combine(day, time(hour), zone) for hour in START_HOURS.values()]
    ends = [*starts[1:], starts[0] + timedelta(days=1)]
    return dict(zip(START_HOURS, zip(starts, ends, strict=True), strict=True))
