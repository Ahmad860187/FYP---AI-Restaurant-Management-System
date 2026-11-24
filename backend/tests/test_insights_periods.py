"""Period interpretation and the metric catalog (SCRUM-65); no database needed."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.errors import ApiError
from app.insights import metrics
from app.insights.periods import resolve, show
from app.schemas.insights import Period

SATURDAY = date(2026, 11, 21)  # business day "today" in these tests


def span(period: Period | None, today: date = SATURDAY) -> tuple[date, date]:
    resolved = resolve(period, today)
    return resolved.start, resolved.end


def test_no_period_defaults_to_last_7_complete_days_and_says_so():
    resolved = resolve(None, SATURDAY)
    assert (resolved.start, resolved.end) == (date(2026, 11, 14), date(2026, 11, 20))
    assert resolved.defaults == [
        "No period was given, so the last 7 complete business days were used."
    ]
    assert resolved.description == "last 7 days = Sat 14 Nov 2026 to Fri 20 Nov 2026"
    assert resolved.notes == []
    assert resolve(Period(), SATURDAY).defaults == resolved.defaults


def test_last_week_is_monday_to_sunday():
    resolved = resolve(Period(preset="last_week"), SATURDAY)
    assert resolved.description == "last week = Mon 9 Nov 2026 to Sun 15 Nov 2026"
    assert resolved.defaults == []


@pytest.mark.parametrize(
    ("preset", "start", "end"),
    [
        ("today", date(2026, 11, 21), date(2026, 11, 21)),
        ("yesterday", date(2026, 11, 20), date(2026, 11, 20)),
        ("this_week", date(2026, 11, 16), date(2026, 11, 21)),
        ("this_month", date(2026, 11, 1), date(2026, 11, 21)),
        ("last_month", date(2026, 10, 1), date(2026, 10, 31)),
    ],
)
def test_presets(preset, start, end):
    assert span(Period(preset=preset)) == (start, end)


def test_last_month_crosses_the_year():
    assert span(Period(preset="last_month"), date(2026, 1, 5)) == (
        date(2025, 12, 1),
        date(2025, 12, 31),
    )


def test_an_ambiguous_weekday_means_the_most_recent_completed_one():
    resolved = resolve(Period(weekday="friday"), SATURDAY)
    assert (resolved.start, resolved.end) == (date(2026, 11, 20), date(2026, 11, 20))
    assert resolved.description == "Friday = the most recent completed Friday = Fri 20 Nov 2026"
    # Today is a Saturday still in progress, so "Saturday" is last week's.
    assert span(Period(weekday="saturday")) == (date(2026, 11, 14), date(2026, 11, 14))
    earlier = resolve(Period(weekday="friday", weeks_back=1), SATURDAY)
    assert earlier.start == date(2026, 11, 13)
    assert earlier.description.endswith(", 1 week(s) earlier = Fri 13 Nov 2026")


def test_periods_that_include_today_say_it_is_in_progress():
    assert resolve(Period(preset="today"), SATURDAY).notes == [
        "Today (Sat 21 Nov 2026) is still in progress, so its figures can change."
    ]
    clipped = resolve(Period(start_date=date(2026, 11, 20), end_date=date(2026, 12, 3)), SATURDAY)
    assert clipped.end == SATURDAY
    assert clipped.notes[0] == "Days after today (Sat 21 Nov 2026) were left out."


def test_a_single_date_is_that_business_day():
    resolved = resolve(Period(start_date=date(2026, 11, 13)), SATURDAY)
    assert (resolved.start, resolved.end) == (date(2026, 11, 13), date(2026, 11, 13))
    assert resolved.description == "the dates asked for = Fri 13 Nov 2026"


def test_a_future_period_is_refused():
    with pytest.raises(ApiError) as refused:
        resolve(Period(start_date=date(2026, 11, 22)), SATURDAY)
    assert (refused.value.status_code, refused.value.code) == (422, "period_in_future")


@pytest.mark.parametrize(
    "fields",
    [
        {"preset": "today", "weekday": "friday"},
        {"preset": "today", "start_date": "2026-11-01"},
        {"end_date": "2026-11-01"},
        {"weekday": None, "weeks_back": 2},
        {"start_date": "2026-11-10", "end_date": "2026-11-09"},
        {"start_date": "2025-01-01", "end_date": "2026-01-02"},  # 367 days
        {"preset": "fortnight"},
        {"restaurant_id": "00000000-0000-0000-0000-000000000000"},
    ],
)
def test_contradictory_or_unknown_period_fields_are_rejected(fields):
    with pytest.raises(ValidationError):
        Period.model_validate(fields)


def test_show_is_locale_independent():
    assert show(date(2026, 11, 13)) == "Fri 13 Nov 2026"


def test_tool_calls_cannot_choose_the_restaurant():
    query = metrics.parse_query("top_dishes", {"limit": 3, "period": {"preset": "yesterday"}})
    assert (query.metric, query.limit) == ("top_dishes", 3)
    with pytest.raises(ValidationError) as rejected:
        metrics.parse_query("sales_summary", {"restaurant_id": "x"})
    assert rejected.value.errors()[0]["type"] == "extra_forbidden"
    with pytest.raises(ApiError) as unknown:
        metrics.parse_query("run_sql", {"sql": "SELECT 1"})
    assert unknown.value.code == "metric_unknown"


def test_catalog_schemas_have_no_restaurant_or_metric_field():
    for name, metric in metrics.METRICS.items():
        schema = metrics._parameters(metric.query)
        assert schema["additionalProperties"] is False, name
        assert "metric" not in schema["properties"], name
        assert not any("restaurant" in field for field in schema["properties"]), name
    assert metrics._parameters(metrics.METRICS["sales_breakdown"].query)["required"] == ["by"]


def test_exact_decimal_helpers():
    assert metrics.fixed(Decimal("22.25") / 2) == "11.13"  # half up, not banker's rounding
    assert metrics.fixed(Decimal("0.1") + Decimal("0.2")) == "0.30"
    assert metrics.hours(timedelta(minutes=90, microseconds=1)) > Decimal("1.5")
    assert metrics.hours(timedelta(hours=3, minutes=30)) == Decimal("3.5")
    assert list(metrics.group([3, 1, 2, 1], lambda value: value)) == [1, 2, 3]
