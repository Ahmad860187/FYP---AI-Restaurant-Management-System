"""Safe metric functions for owner questions (SCRUM-65) against migrated PostgreSQL.

Synthetic data only. Business day Friday 13 Nov 2026 runs 04:00 to 04:00 Asia/Beirut
(UTC+2 in November): 2026-11-13T02:00Z to 2026-11-14T02:00Z. In summer Beirut is UTC+3,
so Friday 10 Jul 2026 runs 2026-07-10T01:00Z to 2026-07-11T01:00Z.
"""

from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    KitchenStation,
    MenuCategory,
    MenuItem,
    MenuItemUnavailability,
    Order,
    OrderDiscount,
    OrderItem,
    Restaurant,
    StaffAudit,
    StaffUser,
)
from app.order_numbers import allocate_display_number
from scripts.seed import RESTAURANT_ID, seed_id
from scripts.staff import bootstrap
from tests.test_staff_access import BASE, PASSWORD, enroll, login
from tests.test_staff_access import staff_api as staff_api

QUERY = BASE + "/insights/metrics/query"
FRIDAY = {"start_date": "2026-11-13"}
OTHER_ID = seed_id("restaurant:insights-other")
OTHER_QUERY = f"/api/v1/restaurants/{OTHER_ID}/insights/metrics/query"


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text + "+00:00")


def add_order(session, restaurant_id, placed, lines, channel="takeaway", discount=None, by=None):
    business_date, number = allocate_display_number(session, restaurant_id, at=placed)
    order = Order(
        restaurant_id=restaurant_id,
        idempotency_key=uuid4(),
        request_hash="0" * 64,
        channel=channel,
        table_label="T1" if channel == "dine_in" else None,
        business_date=business_date,
        display_number=number,
        currency="USD",
        created_at=placed,
    )
    session.add(order)
    session.flush()
    for dish, quantity, price in lines:
        session.add(
            OrderItem(
                restaurant_id=restaurant_id,
                order_id=order.id,
                menu_item_id=dish.id,
                station_id=dish.station_id,
                item_name=dish.name,
                quantity=quantity,
                unit_price=Decimal(price),
                currency="USD",
                created_at=placed,
            )
        )
    if discount:
        session.add(
            OrderDiscount(
                restaurant_id=restaurant_id,
                order_id=order.id,
                reason_id=seed_id("discount-reason:Long wait"),
                reason_label="Long wait",
                kind="amount",
                amount=Decimal(discount),
                currency="USD",
                applied_by=by,
                idempotency_key=uuid4(),
                request_hash="0" * 64,
            )
        )
    session.flush()
    return str(order.id)


def sold_out(session, restaurant_id, dish, start, end, reason="sold_out"):
    """`end=None` is a period still open now."""
    period = MenuItemUnavailability(
        restaurant_id=restaurant_id,
        menu_item_id=dish.id,
        reason=reason,
        started_at=utc(start),
        ended_at=utc(end) if end else None,
    )
    session.add(period)
    session.flush()
    return str(period.id)


def add_other_restaurant(session) -> dict[str, list[str]]:
    """A second tenant with a same-named dish, a big Friday order and a sell-out.

    Returns its record ids by evidence record kind, to compare like with like."""
    session.add(Restaurant(id=OTHER_ID, name="Other Restaurant (synthetic)", menu_currency="USD"))
    session.flush()
    station = KitchenStation(id=uuid4(), restaurant_id=OTHER_ID, name="Cold mezze")
    category = MenuCategory(id=uuid4(), restaurant_id=OTHER_ID, name="Mezze")
    session.add_all([station, category])
    session.flush()
    dish = MenuItem(
        id=uuid4(),
        restaurant_id=OTHER_ID,
        category_id=category.id,
        station_id=station.id,
        name="Hummus & warm pita",
    )
    session.add(dish)
    session.flush()
    period = sold_out(session, OTHER_ID, dish, "2026-11-13T05:00", "2026-11-13T20:00")
    order = add_order(session, OTHER_ID, utc("2026-11-13T18:00"), [(dish, 7, "100.00")])
    lines = session.scalars(select(OrderItem.id).where(OrderItem.restaurant_id == OTHER_ID))
    return {
        "order": [order],
        "order_item": [str(line) for line in lines],
        "unavailability_period": [period],
    }


@pytest.fixture
def friday(staff_api):
    client, engine = staff_api
    with Session(engine) as session:
        owner = session.scalar(select(StaffUser.id).where(StaffUser.login == "test.owner"))
        hummus = session.get(MenuItem, seed_id("menu:hummus"))
        lemonade = session.get(MenuItem, seed_id("menu:lemonade"))
        orders = {
            # 19:30 Beirut, dine-in, 17.50 with a 1.75 discount.
            "dinner": add_order(
                session,
                RESTAURANT_ID,
                utc("2026-11-13T17:30"),
                [(hummus, 2, "6.50"), (lemonade, 1, "4.50")],
                channel="dine_in",
                discount="1.75",
                by=owner,
            ),
            # 03:59 Saturday in Beirut still belongs to Friday's business day.
            "late": add_order(
                session, RESTAURANT_ID, utc("2026-11-14T01:59"), [(hummus, 1, "6.50")]
            ),
            # 04:00 Saturday starts Saturday; 03:30 Friday is still Thursday.
            "saturday": add_order(
                session, RESTAURANT_ID, utc("2026-11-14T02:00"), [(lemonade, 1, "4.50")]
            ),
            "thursday": add_order(
                session, RESTAURANT_ID, utc("2026-11-13T01:30"), [(lemonade, 2, "4.50")]
            ),
            "other": add_other_restaurant(session),
        }
        # 1 h of this run-out falls inside Friday, plus a 2.5 h one; equipment is no sell-out.
        sold_out(session, RESTAURANT_ID, hummus, "2026-11-12T22:00", "2026-11-13T03:00")
        sold_out(session, RESTAURANT_ID, hummus, "2026-11-13T16:00", "2026-11-13T18:30")
        sold_out(
            session, RESTAURANT_ID, lemonade, "2026-11-13T10:00", "2026-11-13T12:00", "equipment"
        )
        session.commit()
        bootstrap(session, OTHER_ID, "other.owner", PASSWORD)
    login(client)
    return client, engine, orders


def ask(client, url=QUERY, **body):
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def figures(row):
    return {item["name"]: (item["value"], item["unit"]) for item in row["measures"]}


def test_friday_sales_state_the_period_and_count_only_that_business_day(friday):
    client, engine, orders = friday
    result = ask(client, metric="sales_summary", period=FRIDAY)

    assert (result["status"], result["unavailable"]) == ("ok", None)
    used = result["interpretation"]
    assert used["restaurant_id"] == str(RESTAURANT_ID)
    assert (used["timezone"], used["filters"], used["defaults_applied"]) == (
        "Asia/Beirut",
        {"channel": "all"},
        [],
    )
    assert used["period"] == {
        "start_date": "2026-11-13",
        "end_date": "2026-11-13",
        "starts_at": "2026-11-13T02:00:00Z",
        "ends_at": "2026-11-14T02:00:00Z",
        "description": "the dates asked for = Fri 13 Nov 2026 "
        "(business days run 04:00 to 04:00 Asia/Beirut)",
    }
    [usd] = result["rows"]
    assert figures(usd) == {
        "orders": ("2", "orders"),
        "gross_sales": ("24.00", "USD"),
        "discounts": ("1.75", "USD"),
        "net_sales": ("22.25", "USD"),
        "average_order_value": ("11.13", "USD"),  # 11.125 rounded half up
    }
    evidence = result["evidence"]
    assert (evidence["record_kind"], evidence["record_count"]) == ("order", 2)
    assert sorted(evidence["record_ids"]) == sorted([orders["dinner"], orders["late"]])
    assert evidence["recompute"] == {
        "metric": "sales_summary",
        "period": {"start_date": "2026-11-13", "end_date": "2026-11-13"},
    }
    assert ask(client, **evidence["recompute"])["rows"] == result["rows"]
    with Session(engine) as session:
        audit = session.scalar(select(StaffAudit).where(StaffAudit.target == "sales_summary"))
        assert (audit.action, audit.outcome) == ("reports.read", "allowed")


def test_hourly_breakdown_and_channel_filter(friday):
    client, _, _ = friday
    hourly = ask(client, metric="sales_breakdown", by="hour", period=FRIDAY)
    assert [(row["label"], row["key"], figures(row)["net_sales"]) for row in hourly["rows"]] == [
        ("03:00-04:00", "3", ("6.50", "USD")),
        ("19:00-20:00", "19", ("15.75", "USD")),
    ]
    assert hourly["interpretation"]["filters"] == {"channel": "all", "by": "hour"}

    dine_in = ask(client, metric="sales_summary", channel="dine_in", period=FRIDAY)
    assert dine_in["interpretation"]["filters"] == {"channel": "dine_in"}
    assert figures(dine_in["rows"][0])["net_sales"] == ("15.75", "USD")
    assert dine_in["evidence"]["record_count"] == 1


def test_weekday_breakdown_uses_business_days(friday):
    client, _, _ = friday
    week = {"start_date": "2026-11-09", "end_date": "2026-11-15"}
    result = ask(client, metric="sales_breakdown", by="weekday", period=week)
    rows = [(row["label"], row["key"], figures(row)) for row in result["rows"]]
    assert [(label, key, values["orders"][0]) for label, key, values in rows] == [
        ("Thursday", "4", "1"),
        ("Friday", "5", "2"),
        ("Saturday", "6", "1"),
    ]
    assert [values["net_sales"] for _, _, values in rows] == [
        ("9.00", "USD"),
        ("22.25", "USD"),
        ("4.50", "USD"),
    ]
    assert {values["business_days"] for _, _, values in rows} == {("1", "days")}


def test_top_dishes_and_sold_out_hours(friday):
    client, _, _ = friday
    top = ask(client, metric="top_dishes", limit=1, period=FRIDAY)
    [hummus] = top["rows"]
    assert (hummus["label"], hummus["key"]) == ("Hummus & warm pita", str(seed_id("menu:hummus")))
    assert figures(hummus) == {"quantity_sold": ("3", "items"), "sales": ("19.50", "USD")}
    assert (top["evidence"]["record_kind"], top["evidence"]["record_count"]) == ("order_item", 3)
    assert top["interpretation"]["filters"]["limit"] == "1"

    gone = ask(client, metric="sold_out_time", period=FRIDAY)
    [row] = gone["rows"]
    assert row["label"] == "Hummus & warm pita"
    assert figures(row) == {"times_sold_out": ("2", "periods"), "hours_sold_out": ("3.50", "hours")}
    assert gone["evidence"]["record_count"] == 2


@pytest.mark.parametrize(
    ("metric", "message"),
    [
        ("sales_summary", "No orders were placed in this period."),
        ("top_dishes", "No dishes were sold in this period."),
        ("sold_out_time", "No dish was marked sold out in this period."),
    ],
)
def test_no_data_is_unavailable_never_zero(friday, metric, message):
    client, _, _ = friday
    result = ask(client, metric=metric, period={"start_date": "2026-11-10"})
    assert result["status"] == "unavailable"
    assert result["unavailable"] == {"code": "no_data", "message": message}
    assert result["rows"] == []
    assert result["evidence"]["record_count"] == 0


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (
            {"metric": "sales_summary"},
            "No orders matched the filter channel = dine_in in this period.",
        ),
        (
            {"metric": "sales_breakdown", "by": "weekday"},
            "No orders matched the filter channel = dine_in in this period.",
        ),
        (
            {"metric": "top_dishes"},
            "No dishes were sold in orders matching the filter channel = dine_in in this period.",
        ),
    ],
)
def test_no_data_names_the_filter_that_excluded_every_order(friday, body, message):
    client, _, _ = friday
    thursday = {"start_date": "2026-11-12"}  # one takeaway order, no dine-in
    assert ask(client, **body, period=thursday)["status"] == "ok"
    result = ask(client, **body, channel="dine_in", period=thursday)
    assert result["status"] == "unavailable"
    assert result["unavailable"] == {"code": "no_data", "message": message}
    assert result["interpretation"]["filters"]["channel"] == "dine_in"


def test_open_sold_out_counts_up_to_now_inside_the_period(friday):
    client, engine, _ = friday
    with Session(engine) as session:
        lemonade = session.get(MenuItem, seed_id("menu:lemonade"))
        # Friday 22:00 Beirut and never ended: still sold out now.
        sold_out(session, RESTAURANT_ID, lemonade, "2026-11-13T20:00", None)
        session.commit()
        name = lemonade.name

    gone = ask(client, metric="sold_out_time", period=FRIDAY)
    rows = {row["label"]: figures(row) for row in gone["rows"]}
    # Clipped to the end of Friday's business day (02:00Z): 6 hours, not up to now.
    assert rows[name] == {"times_sold_out": ("1", "periods"), "hours_sold_out": ("6.00", "hours")}
    assert f"Still marked sold out now: {name}." in gone["interpretation"]["notes"]

    with Session(engine) as session:
        before = session.scalar(select(func.now()))
    today = ask(client, metric="sold_out_time", period={"preset": "today"})
    with Session(engine) as session:
        after = session.scalar(select(func.now()))
    # The seed also leaves its unavailable dishes open since seeding; look at lemonade.
    [row] = [row for row in today["rows"] if row["label"] == name]
    # Up to now, from the start of today's business day (not from Friday).
    starts_at = datetime.fromisoformat(today["interpretation"]["period"]["starts_at"])
    counted = Decimal(figures(row)["hours_sold_out"][0])
    cent = Decimal("0.01")
    low, high = (Decimal((end - starts_at) / timedelta(hours=1)) for end in (before, after))
    assert low - cent <= counted <= high + cent
    [still] = [note for note in today["interpretation"]["notes"] if note.startswith("Still")]
    assert name in still


def test_summer_business_day_boundaries_in_beirut(staff_api):
    """Beirut is UTC+3 in July: Friday 10 Jul 2026 runs 01:00Z to 01:00Z next day."""
    client, engine = staff_api
    with Session(engine) as session:
        hummus = session.get(MenuItem, seed_id("menu:hummus"))
        placed = {
            "thursday": "2026-07-10T00:59",  # 03:59 Friday local: Thursday's business day
            "friday": "2026-07-10T01:00",  # 04:00 Friday local
            "late": "2026-07-11T00:59",  # 03:59 Saturday local: still Friday
            "saturday": "2026-07-11T01:00",  # 04:00 Saturday local
        }
        ids = {
            key: add_order(session, RESTAURANT_ID, utc(at), [(hummus, 1, "6.50")])
            for key, at in placed.items()
        }
        session.commit()
    login(client)

    friday = {"start_date": "2026-07-10"}
    result = ask(client, metric="sales_summary", period=friday)
    period = result["interpretation"]["period"]
    assert (period["starts_at"], period["ends_at"]) == (
        "2026-07-10T01:00:00Z",
        "2026-07-11T01:00:00Z",
    )
    assert sorted(result["evidence"]["record_ids"]) == sorted([ids["friday"], ids["late"]])

    hourly = ask(client, metric="sales_breakdown", by="hour", period=friday)
    assert [row["label"] for row in hourly["rows"]] == ["03:00-04:00", "04:00-05:00"]
    week = {"start_date": "2026-07-09", "end_date": "2026-07-11"}
    days = ask(client, metric="sales_breakdown", by="weekday", period=week)
    assert [(row["label"], figures(row)["orders"][0]) for row in days["rows"]] == [
        ("Thursday", "1"),
        ("Friday", "2"),
        ("Saturday", "1"),
    ]


TENANT_CHECKS = [
    ({"metric": "sales_summary"}, "order"),
    ({"metric": "sales_breakdown", "by": "hour"}, "order"),
    ({"metric": "top_dishes"}, "order_item"),
    ({"metric": "sold_out_time"}, "unavailability_period"),
]


def test_another_restaurants_rows_never_count(friday):
    client, _, orders = friday
    other = orders["other"]
    for body, kind in TENANT_CHECKS:
        result = ask(client, **body, period=FRIDAY)
        evidence = result["evidence"]
        # Both sides are the same record kind, and both have rows on Friday.
        assert (evidence["record_kind"], evidence["ids_truncated"]) == (kind, False)
        assert evidence["record_ids"] and other[kind]
        assert not set(evidence["record_ids"]) & set(other[kind])
        assert "700.00" not in str(result["rows"])
    sneaky = client.post(QUERY, json={"metric": "sales_summary", "restaurant_id": str(OTHER_ID)})
    assert sneaky.status_code == 422
    assert sneaky.json()["details"][0]["location"] == ["body", "restaurant_id"]
    assert sneaky.json()["details"][0]["code"] == "extra_forbidden"
    assert client.post(OTHER_QUERY, json={"metric": "sales_summary"}).status_code == 404

    login(client, "other.owner")
    theirs = ask(client, OTHER_QUERY, metric="sales_summary", period=FRIDAY)
    assert theirs["interpretation"]["restaurant_id"] == str(OTHER_ID)
    assert figures(theirs["rows"][0])["net_sales"] == ("700.00", "USD")
    # The ids compared above are exactly what a leak would show: the other tenant's
    # own evidence for each metric.
    for body, kind in TENANT_CHECKS:
        evidence = ask(client, OTHER_QUERY, **body, period=FRIDAY)["evidence"]
        assert sorted(evidence["record_ids"]) == sorted(other[kind])


def test_only_staff_with_reports_read_may_ask(staff_api):
    client, _ = staff_api
    catalog_url = BASE + "/insights/metrics"
    assert client.get(catalog_url).status_code == 401
    assert client.post(QUERY, json={"metric": "sales_summary"}).status_code == 401
    login(client)
    manager, _ = enroll(client, "Manager")
    login(client, "test.waiter")
    denied = client.post(QUERY, json={"metric": "sales_summary"})
    assert (denied.status_code, denied.json()["code"]) == (403, "permission_denied")
    assert client.get(catalog_url).status_code == 403

    login(client)
    granted = client.put(
        BASE + f"/staff/roles/{manager['id']}/permissions",
        json={
            "permissions": [*manager["permissions"], "reports.read"],
            "version": manager["version"],
        },
    )
    assert granted.status_code == 200, granted.text
    login(client, "test.waiter")
    assert client.get(catalog_url).status_code == 200
    assert client.post(QUERY, json={"metric": "sales_summary"}).status_code == 200


def test_catalog_lists_tools_for_a_future_model(friday):
    client, _, _ = friday
    response = client.get(BASE + "/insights/metrics")
    assert response.status_code == 200, response.text
    catalog = response.json()
    assert catalog["timezone"] == "Asia/Beirut"
    assert [spec["name"] for spec in catalog["metrics"]] == [
        "sales_summary",
        "sales_breakdown",
        "top_dishes",
        "sold_out_time",
        "sales_change",
        "operating_change",
    ]
    for spec in catalog["metrics"]:
        assert spec["description"]
        assert "restaurant_id" not in spec["parameters"]["properties"]


def test_waste_comparison_reports_missing_measurements_without_figures(friday):
    client, _, _ = friday
    response = client.post(
        QUERY, json={"metric": "operating_change", "figure": "waste", "period": FRIDAY}
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "unavailable"
    assert "Food waste is not recorded yet" in result["unavailable"]["message"]
    assert result["rows"] == []
    assert result["evidence"]["record_count"] == 0

    page = client.post(BASE + "/insights/evidence", json=result["evidence"]["recompute"])
    assert page.status_code == 200, page.text
    assert page.json()["status"] == "unavailable"
    assert page.json()["records"] == []


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"metric": "run_sql", "sql": "SELECT 1"}, "validation_error"),
        ({"metric": "sales_breakdown"}, "validation_error"),
        (
            {"metric": "sales_summary", "period": {"preset": "today", "weekday": "friday"}},
            "validation_error",
        ),
        ({"metric": "sales_summary", "period": {"start_date": "2099-01-01"}}, "period_in_future"),
    ],
)
def test_bad_questions_are_refused_with_a_reason(friday, body, code):
    client, _, _ = friday
    response = client.post(QUERY, json=body)
    assert (response.status_code, response.json()["code"]) == (422, code)
