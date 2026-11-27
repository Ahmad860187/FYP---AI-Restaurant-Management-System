"""Synthetic catalog results; algorithm checks only, not the SCRUM-155 pilot evaluation."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from app.insights.sales_baseline import detect_hourly_sales
from app.schemas.common import Currency
from app.schemas.insights import MetricResult

TARGET = date(2026, 11, 13)
TODAY = TARGET + timedelta(days=1)
TENANT = UUID(int=1)


def result(day, amounts=None, *, currency="USD", tenant=TENANT, channel="all"):
    amounts = {12: "100.00"} if amounts is None else amounts
    start = datetime(day.year, day.month, day.day, 2, tzinfo=UTC)
    return MetricResult.model_validate(
        {
            "metric": "sales_breakdown",
            "status": "ok" if amounts else "unavailable",
            "unavailable": None if amounts else {"code": "no_data", "message": "No orders."},
            "interpretation": {
                "restaurant_id": tenant,
                "restaurant_name": "Synthetic restaurant",
                "timezone": "Asia/Beirut",
                "period": {
                    "start_date": day,
                    "end_date": day,
                    "starts_at": start,
                    "ends_at": start + timedelta(days=1),
                    "description": str(day),
                },
                "filters": {"by": "hour", "channel": channel},
                "defaults_applied": [],
                "notes": [],
            },
            "rows": [
                {
                    "key": str(hour),
                    "label": f"{hour}:00",
                    "measures": [
                        {"name": "net_sales", "value": value, "unit": currency},
                    ],
                }
                for hour, value in amounts.items()
            ],
            "evidence": {
                "tables": ["orders", "order_items", "order_discounts"],
                "record_kind": "order",
                "record_count": 1,
                "record_ids": [],
                "ids_truncated": False,
                "recompute": {
                    "metric": "sales_breakdown",
                    "by": "hour",
                    "period": {"start_date": day.isoformat(), "end_date": day.isoformat()},
                },
            },
        }
    )


def history(amounts=None, **kwargs):
    return [result(TARGET - timedelta(weeks=n), amounts, **kwargs) for n in range(1, 9)]


def check(current, previous=None, **kwargs):
    return detect_hourly_sales(
        current,
        history() if previous is None else previous,
        today=TODAY,
        currency=Currency.USD,
        **kwargs,
    )


@pytest.mark.parametrize(("actual", "difference"), [("25.00", "-75.00"), ("180.00", "80.00")])
def test_planted_drop_or_spike_uses_its_own_weekday_and_hour(actual, difference):
    previous = history()
    previous += [
        result(TARGET - timedelta(days=1), {12: "999999.00"}),
        result(TARGET, {12: "999999.00"}),
        result(TARGET + timedelta(days=1)),
        result(TARGET - timedelta(weeks=9), {12: "999999.00"}),
    ]
    found = check(result(TARGET, {12: actual}), previous)
    assert found.complete and len(found.candidates) == 1
    candidate = found.candidates[0]
    assert (candidate.hour, candidate.currency, candidate.expected, candidate.difference) == (
        12,
        Currency.USD,
        Decimal("100"),
        Decimal(difference),
    )
    assert len(candidate.history) == 8 and all(
        day.weekday() == TARGET.weekday() for day, _ in candidate.history
    )


def test_learns_different_normal_for_each_hour_and_restaurant():
    assert check(result(TARGET)).complete and check(result(TARGET)).candidates == ()
    for tenant, amount in [(TENANT, "100.00"), (UUID(int=2), "5000.00")]:
        values = {12: amount, 20: "10.00"}
        found = check(result(TARGET, values, tenant=tenant), history(values, tenant=tenant))
        assert found.complete and found.candidates == ()


@pytest.mark.parametrize("actual", ["94.00", "100.00", "108.00"])
def test_natural_variation_is_not_a_finding(actual):
    # Q1=99.25, Q3=102.75. The learned median's relative floor can widen these fences.
    values = ["98", "99", "99.50", "100", "101", "102.50", "103", "104"]
    previous = [
        result(TARGET - timedelta(weeks=n), {12: value}) for n, value in enumerate(values, 1)
    ]
    found = check(result(TARGET, {12: actual}), previous)
    assert found.complete and found.candidates == ()


@pytest.mark.parametrize("missing_day", ["absent", "unavailable"])
def test_missing_or_unavailable_whole_days_are_not_imputed_as_zero(missing_day):
    previous = history()
    if missing_day == "absent":
        previous.pop(0)
    else:
        previous[0] = result(TARGET - timedelta(weeks=1), {})
    found = check(result(TARGET, {12: "25.00"}), previous)
    assert not found.complete and found.candidates == ()
    assert found.missing[0].dates == (TARGET - timedelta(weeks=1),)
    assert not check(result(TARGET), []).complete
    empty = check(result(TARGET, {}))
    assert not empty.complete and empty.unavailable_reason and empty.candidates == ()


def test_unlisted_target_hour_on_a_recorded_day_is_a_drop_to_zero():
    found = check(result(TARGET, {12: "10.00"}), history({12: "10.00", 20: "100.00"}))
    assert found.complete and len(found.candidates) == 1
    candidate = found.candidates[0]
    assert (candidate.hour, candidate.observed, candidate.expected, candidate.difference) == (
        20,
        Decimal("0.00"),
        Decimal("100.00"),
        Decimal("-100.00"),
    )


def test_quiet_hours_in_recorded_history_are_zero_and_not_missing():
    previous = history({12: "10.00", 20: "100.00"})
    quiet = TARGET - timedelta(weeks=1)
    previous[0] = result(quiet, {12: "10.00"})
    found = check(result(TARGET, {12: "10.00", 20: "25.00"}), previous)
    assert found.complete and found.missing == ()
    assert dict(found.candidates[0].history)[quiet] == Decimal("0.00")


def test_new_activity_in_a_historically_unlisted_hour_has_a_zero_baseline():
    found = check(result(TARGET, {12: "100.00", 20: "10.00"}))
    assert found.complete and len(found.candidates) == 1
    candidate = found.candidates[0]
    assert (candidate.hour, candidate.expected, candidate.lower, candidate.upper) == (
        20,
        Decimal(0),
        Decimal(0),
        Decimal(0),
    )


def test_a_day_recorded_only_in_another_currency_stays_unavailable():
    previous = history()
    previous[0] = result(TARGET - timedelta(weeks=1), {12: "9000000.00"}, currency="LBP")
    found = check(result(TARGET, {12: "25.00"}), previous)
    assert not found.complete and found.candidates == ()
    assert found.missing[0].dates == (TARGET - timedelta(weeks=1),)


@pytest.mark.parametrize(
    ("actual", "unusual"),
    [
        ("105.00", False),
        ("75.00", False),
        ("125.00", False),
        ("74.99", True),
        ("125.01", True),
    ],
)
def test_flat_nonzero_history_has_a_relative_band_and_inclusive_bounds(actual, unusual):
    found = check(result(TARGET, {12: actual}))
    assert found.complete and bool(found.candidates) is unusual
    if unusual:
        assert (found.candidates[0].lower, found.candidates[0].upper) == (
            Decimal("75.00"),
            Decimal("125.00"),
        )


@pytest.mark.parametrize(("actual", "unusual"), [("220.00", False), ("220.01", True)])
def test_relative_floor_does_not_narrow_a_wider_learned_band(actual, unusual):
    values = ["40", "60", "80", "90", "110", "120", "140", "160"]
    previous = [
        result(TARGET - timedelta(weeks=n), {12: value}) for n, value in enumerate(values, 1)
    ]
    found = check(result(TARGET, {12: actual}), previous)
    assert found.complete and bool(found.candidates) is unusual
    if unusual:
        assert (found.candidates[0].lower, found.candidates[0].upper) == (
            Decimal("-20"),
            Decimal("220"),
        )


def test_explicit_zero_is_a_value_and_decimal_estimates_keep_precision():
    zero = check(result(TARGET, {12: "1.00"}), history({12: "0.00"}))
    assert zero.candidates[0].difference == Decimal("1.00")
    values = ["100.00"] * 4 + ["100.01"] * 4
    previous = [
        result(TARGET - timedelta(weeks=n), {12: value}) for n, value in enumerate(values, 1)
    ]
    candidate = check(result(TARGET, {12: "0.00"}), previous).candidates[0]
    assert candidate.expected == Decimal("100.005") and candidate.difference == Decimal("-100.005")


def test_default_cap_and_ties_are_deterministic_within_one_currency():
    previous = history({12: "100", 13: "100", 14: "100", 15: "100"})
    current = result(TARGET, {15: "0", 13: "50", 14: "75", 12: "0"})
    assert [c.hour for c in check(current, previous).candidates] == [12, 15, 13]
    assert len(check(current, previous, limit=1).candidates) == 1


def test_currencies_are_selected_separately_and_never_added():
    current = result(TARGET, {12: "25.00"})
    previous = history()
    for source in [current, *previous]:
        source.rows.extend(
            result(source.interpretation.period.start_date, {12: "9000000.00"}, currency="LBP").rows
        )
    assert check(current, previous).candidates[0].difference == Decimal("-75.00")
    lbp = detect_hourly_sales(current, previous, today=TODAY, currency=Currency.LBP)
    assert lbp.complete and lbp.candidates == ()
    assert not detect_hourly_sales(
        result(TARGET), history(), today=TODAY, currency=Currency.LBP
    ).complete


@pytest.mark.parametrize(
    "change",
    [
        lambda r: setattr(r.interpretation, "restaurant_id", UUID(int=2)),
        lambda r: setattr(r.interpretation, "timezone", "UTC"),
        lambda r: r.interpretation.filters.update(channel="takeaway"),
        lambda r: r.interpretation.filters.update(by="weekday"),
        lambda r: setattr(r.interpretation.period, "end_date", TARGET),
    ],
)
def test_rejects_incompatible_input_scopes(change):
    previous = history()
    change(previous[0])
    with pytest.raises(ValueError):
        check(result(TARGET), previous)


@pytest.mark.parametrize("amount", ["NaN", "Infinity", "not money", "0.001"])
def test_rejects_invalid_money(amount):
    with pytest.raises(ValueError):
        check(result(TARGET, {12: amount}))


@pytest.mark.parametrize("limit", [0, -1, True, 1.5])
def test_rejects_invalid_limit(limit):
    with pytest.raises(ValueError):
        check(result(TARGET), limit=limit)


def test_rejects_duplicate_days_buckets_and_incomplete_business_days():
    previous = history()
    with pytest.raises(ValueError, match="Duplicate history"):
        check(result(TARGET), previous + previous[:1])
    duplicate = result(TARGET)
    duplicate.rows *= 2
    with pytest.raises(ValueError, match="Duplicate hourly"):
        check(duplicate)
    for target in (TODAY, TODAY + timedelta(days=1)):
        with pytest.raises(ValueError, match="completed"):
            check(result(target))
