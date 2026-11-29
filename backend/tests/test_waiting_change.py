"""The recorded waiting-time calculation, attribution, and source records."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.insights import waiting_change as waiting
from app.insights.metrics import Scope
from app.models import MenuItem, OrderItem, OrderItemStatusEvent
from app.schemas.orders import OrderChannel
from scripts.seed import RESTAURANT_ID, seed_id
from tests.test_insights import OTHER_ID, add_order, add_other_restaurant
from tests.test_staff_access import BASE, login
from tests.test_staff_access import staff_api as staff_api

BEFORE, AFTER = date(2026, 11, 3), date(2026, 11, 10)
BEIRUT = ZoneInfo("Asia/Beirut")


def _sample(period, station: int, minutes: int) -> waiting.WaitSample:
    day = BEFORE if period == "compared" else AFTER
    placed = datetime(day.year, day.month, day.day, 10, tzinfo=UTC)
    return waiting.WaitSample(
        order_id=uuid4(),
        id=uuid4(),
        period=period,
        channel="dine_in",
        placed_at=placed,
        served_at=placed + timedelta(minutes=minutes),
        business_date=day,
        display_number=1,
        station_id=UUID(int=station),
        station_name=f"Station {station}",
        menu_item_id=UUID(int=station + 2),
        item_name=f"Dish {station}",
        hour_band=12,
    )


def _samples(early, recent):
    return [
        _sample(period, station, minutes)
        for period, durations in (("compared", early), ("explained", recent))
        for station, minutes in enumerate(durations, 1)
        for _ in range(5)
    ]


def _figures(row):
    return {measure.name: measure.value for measure in row.measures}


def test_planted_station_delay_is_explained_and_evidence_reconciles():
    result = waiting.explain(_samples((10, 10), (20, 10)), limit=2)
    assert result.explained and result.reason is None
    total = result.rows[0]
    assert _figures(total) == {"before": "10.00", "after": "15.00", "change": "5.00"}
    station_rows = [row for row in result.rows if row.key.startswith("station:")]
    assert [row.label for row in station_rows] == ["Station 1"]
    contributor = station_rows[0]
    assert _figures(contributor) == {
        "before": "0.00",
        "after": "5.00",
        "change": "5.00",
        "share_of_change_percent": "100.00",
    }
    for row in (total, contributor):
        source = [values for _, values in result.evidence(row.key, BEIRUT)]
        values_by_period = {
            field: sum(
                Decimal(item["contributor_amount"]) for item in source if item["period"] == period
            )
            for period, field in (("compared", "before"), ("explained", "after"))
        }
        assert all(Decimal(_figures(row)[key]) == value for key, value in values_by_period.items())
        assert source[0]["created_at"] == "2026-11-03T12:00:00+02:00"
        assert source[0]["unit"] == "minutes"


@pytest.mark.parametrize(
    ("recent", "reason"), [((20, 20), "no station"), ((10, 10), "a change under")]
)
def test_no_group_is_invented_when_there_is_no_distinct_driver(recent, reason):
    result = waiting.explain(_samples((10, 10), recent), limit=2)
    assert len(result.rows) == 1 and not result.explained and result.reason.startswith(reason)


def test_no_number_when_a_period_has_no_completed_lines():
    result = waiting.explain([_sample("compared", 1, 20)], limit=2)
    assert (
        not result.rows
        and result.reason == "at least one period has no recorded order-to-served times"
    )


def test_wait_uses_elapsed_time_when_the_local_clock_goes_back():
    zone = ZoneInfo("America/New_York")
    line = replace(
        _sample("explained", 1, 10),
        placed_at=datetime(2026, 11, 1, 1, 55, tzinfo=zone),
        served_at=datetime(2026, 11, 1, 1, 5, tzinfo=zone, fold=1),
    )
    assert line.elapsed == 10 * 60_000_000


def _scope(day, now, end=None):
    start = datetime(day.year, day.month, day.day, 2, tzinfo=UTC)
    return Scope(
        RESTAURANT_ID, BEIRUT.key, now, day, day, start, end or start + timedelta(days=1), AFTER
    )


def _record(session, dish, day, minute, served_minutes, *, channel="takeaway"):
    placed = datetime(day.year, day.month, day.day, 10, minute, tzinfo=UTC)
    order = add_order(session, dish.restaurant_id, placed, [(dish, 1, "12.00")], channel=channel)
    line_id = session.scalar(select(OrderItem.id).where(OrderItem.order_id == UUID(order)))
    for duration in served_minutes:
        session.add(
            OrderItemStatusEvent(
                restaurant_id=dish.restaurant_id,
                order_item_id=line_id,
                from_status="ready",
                to_status="served",
                changed_at=placed + timedelta(minutes=duration),
            )
        )
    return line_id


def test_only_first_valid_served_event_in_tenant_channel_and_equal_as_of_windows(staff_api):
    _, engine = staff_api
    now = datetime(2026, 11, 10, 10, 15, tzinfo=UTC)
    with Session(engine) as session:
        chicken = session.get(MenuItem, seed_id("menu:chicken"))
        before = _record(session, chicken, BEFORE, 0, [-1, 6, 9])
        after = _record(session, chicken, AFTER, 0, [10])
        _record(session, chicken, AFTER, 2, [])
        _record(session, chicken, BEFORE, 5, [11])  # served after equal as-of cutoff
        _record(session, chicken, AFTER, 15, [1])  # placed at exclusive cutoff
        _record(session, chicken, AFTER, 1, [2], channel="dine_in")
        add_other_restaurant(session)
        other = session.scalar(select(MenuItem).where(MenuItem.restaurant_id == OTHER_ID))
        _record(session, other, BEFORE, 4, [4])
        session.flush()
        result = waiting.compare(
            session,
            _scope(AFTER, now, now),
            _scope(BEFORE, now, now - timedelta(days=7)),
            OrderChannel("takeaway"),
            limit=2,
        )
    assert [sample.id for sample in result.samples] == [before, after]
    assert _figures(result.rows[0]) == {"before": "6.00", "after": "10.00", "change": "4.00"}
    assert result.reason.startswith("fewer than")


def test_waiting_change_opens_both_periods_with_paged_source_amounts(staff_api):
    client, engine = staff_api
    with Session(engine) as session:
        chicken = session.get(MenuItem, seed_id("menu:chicken"))
        before = _record(session, chicken, BEFORE, 0, [6])
        after = _record(session, chicken, AFTER, 0, [10])
        session.commit()
    login(client)
    response = client.post(
        BASE + "/insights/metrics/query",
        json={
            "metric": "operating_change",
            "figure": "waiting_time",
            "period": {"start_date": AFTER.isoformat()},
            "compare_to": {"start_date": BEFORE.isoformat()},
            "channel": "takeaway",
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    [total] = result["rows"]
    assert total["key"] == "total"
    assert {m["name"]: m["value"] for m in total["measures"]} == {
        "before": "6.00",
        "after": "10.00",
        "change": "4.00",
    }
    body = result["evidence"]["recompute"]
    assert body["period"] == {"start_date": AFTER.isoformat(), "end_date": AFTER.isoformat()}
    assert body["compare_to"] == {"start_date": BEFORE.isoformat(), "end_date": BEFORE.isoformat()}
    url = BASE + "/insights/evidence"
    for offset, line_id, day, period, duration, next_offset in (
        (0, before, BEFORE, "compared", 6, 1),
        (1, after, AFTER, "explained", 10, None),
    ):
        evidence = client.post(
            url, params={"contributor": "total", "limit": 1, "offset": offset}, json=body
        )
        assert evidence.status_code == 200, evidence.text
        page = evidence.json()
        assert page["record_count"] == 2 and page["next_offset"] == next_offset
        assert page["rows"] == [total]
        [source] = page["records"]
        assert source["id"] == str(line_id)
        values = source["values"]
        assert values["period"] == period and values["business_date"] == day.isoformat()
        assert values["created_at"] == f"{day}T12:00:00+02:00"
        assert values["served_at"] == f"{day}T12:{duration:02d}:00+02:00"
        assert Decimal(values["contributor_amount"]) == duration
        assert values["unit"] == "minutes"
    unknown = client.post(url, params={"contributor": "station:unknown"}, json=body)
    assert unknown.status_code == 422
    assert unknown.json()["code"] == "evidence_contributor_unknown"
