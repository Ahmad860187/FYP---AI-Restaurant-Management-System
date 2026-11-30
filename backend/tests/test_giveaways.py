"""Giveaways report (SCRUM-93) against migrated PostgreSQL. Synthetic data only.

Friday 13 Nov 2026 (business day 04:00 to 04:00 Asia/Beirut) has three USD orders:

    A  17.50  Long wait 1.75
    B   6.50  Regular guest 2.00 and Long wait 0.50
    C   9.00  no discount

Gross sales 33.00, discounts 4.25 = 12.88% (12.8787…): Long wait 2.25 = 6.82%, Regular
guest 2.00 = 6.06%. A Saturday order and another restaurant's order carry discounts that
must never count.
"""

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.insights import giveaways
from app.models import DiscountReason, MenuItem, OrderDiscount, StaffAudit, StaffUser
from scripts.seed import RESTAURANT_ID, seed_id
from scripts.staff import bootstrap
from tests.test_insights import OTHER_ID, add_order, add_other_restaurant, utc
from tests.test_staff_access import BASE, PASSWORD, enroll, login
from tests.test_staff_access import staff_api as staff_api

URL = BASE + "/insights/giveaways"
RECORDS = URL + "/discounts"
EVIDENCE = BASE + "/insights/evidence"
OTHER_URL = f"/api/v1/restaurants/{OTHER_ID}/insights/giveaways"
FRIDAY = {"start_date": "2026-11-13"}
LONG_WAIT = seed_id("discount-reason:Long wait")
REGULAR = seed_id("discount-reason:Regular guest")
NOT_RECORDED = {"status": "not_recorded", "amount": None, "share_of_sales_percent": None}


def add_discount(session, restaurant_id, order_id, reason_id, label, amount, by):
    session.add(
        OrderDiscount(
            restaurant_id=restaurant_id,
            order_id=order_id,
            reason_id=reason_id,
            reason_label=label,
            kind="amount",
            amount=Decimal(amount),
            currency="USD",
            applied_by=by,
            idempotency_key=uuid4(),
            request_hash="0" * 64,
        )
    )
    session.flush()


@pytest.fixture
def week(staff_api):
    client, engine = staff_api
    with Session(engine) as session:
        owner = session.scalar(select(StaffUser.id).where(StaffUser.login == "test.owner"))
        hummus = session.get(MenuItem, seed_id("menu:hummus"))
        lemonade = session.get(MenuItem, seed_id("menu:lemonade"))

        def order(placed, lines, **extra):
            return add_order(session, RESTAURANT_ID, utc(placed), lines, by=owner, **extra)

        orders = {
            "a": order("2026-11-13T17:30", [(hummus, 2, "6.50"), (lemonade, 1, "4.50")],
                       channel="dine_in", discount="1.75"),
            "b": order("2026-11-13T18:00", [(hummus, 1, "6.50")]),
            "c": order("2026-11-13T19:00", [(lemonade, 2, "4.50")]),
            "saturday": order("2026-11-14T10:00", [(lemonade, 1, "4.50")], discount="1.00"),
        }  # fmt: skip
        add_discount(session, RESTAURANT_ID, orders["b"], REGULAR, "Regular guest", "2.00", owner)
        add_discount(session, RESTAURANT_ID, orders["b"], LONG_WAIT, "Long wait", "0.50", owner)
        [their_order] = add_other_restaurant(session)["order"]
        their_reason = DiscountReason(restaurant_id=OTHER_ID, label="Long wait")
        session.add(their_reason)
        session.flush()
        add_discount(session, OTHER_ID, their_order, their_reason.id, "Long wait", "50.00", owner)
        session.commit()
        bootstrap(session, OTHER_ID, "other.owner", PASSWORD)
    login(client)
    return client, engine, orders


def read(client, url=URL, **params):
    response = client.get(url, params=params)
    assert response.status_code == 200, response.text
    return response


def test_discounts_are_shown_in_money_and_as_a_share_of_sales_by_reason(week):
    client, engine, _ = week
    response = read(client, **FRIDAY)
    report = response.json()

    assert response.headers["Cache-Control"] == "no-store"
    assert (report["period"]["start_date"], report["period"]["end_date"]) == (
        "2026-11-13",
        "2026-11-13",
    )
    [usd] = report["currencies"]
    breakdowns = ("categories", "by_reason", "by_service", "by_item")
    assert {key: usd[key] for key in usd if key not in breakdowns} == {
        "currency": "USD",
        "orders": 3,
        "gross_sales": "33.00",
        "total_given_away": "4.25",
        "share_of_sales_percent": "12.88",
    }
    assert usd["categories"] == [
        {
            "category": "discounts",
            "status": "ok",
            "amount": "4.25",
            "share_of_sales_percent": "12.88",
        },
        {"category": "voids", **NOT_RECORDED},
        {"category": "comps", **NOT_RECORDED},
        {"category": "refunds", **NOT_RECORDED},
    ]
    assert usd["by_reason"] == [
        {
            "reason_id": str(LONG_WAIT),
            "reason_label": "Long wait",
            "amount": "2.25",
            "share_of_sales_percent": "6.82",
            "discounts": 2,
            "orders": 2,
        },
        {
            "reason_id": str(REGULAR),
            "reason_label": "Regular guest",
            "amount": "2.00",
            "share_of_sales_percent": "6.06",
            "discounts": 1,
            "orders": 1,
        },
    ]
    # No figure per employee: nothing in the figures names or identifies staff.
    assert "employee" not in str(report["currencies"]) and "applied_by" not in response.text
    with Session(engine) as session:
        audit = session.scalar(select(StaffAudit).where(StaffAudit.target == "giveaways"))
        assert (audit.action, audit.outcome) == ("reports.read", "allowed")


def test_report_agrees_with_the_sales_summary_metric(week):
    client, _, _ = week
    [usd] = read(client, **FRIDAY).json()["currencies"]
    summary = client.post(
        BASE + "/insights/metrics/query", json={"metric": "sales_summary", "period": FRIDAY}
    ).json()
    figures = {item["name"]: item["value"] for item in summary["rows"][0]["measures"]}

    assert (usd["gross_sales"], usd["total_given_away"], str(usd["orders"])) == (
        figures["gross_sales"],
        figures["discounts"],
        figures["orders"],
    )


def test_underlying_discounts_reproduce_every_figure(week):
    client, _, orders = week
    [usd] = read(client, **FRIDAY).json()["currencies"]

    everything = read(client, RECORDS, **FRIDAY).json()
    assert everything["totals"] == [{"currency": "USD", "amount": usd["total_given_away"]}]
    assert everything["record_count"] == 3
    assert sum(Decimal(record["amount"]) for record in everything["records"]) == Decimal("4.25")
    assert [record["order_id"] for record in everything["records"]] == [
        orders["a"],
        orders["b"],
        orders["b"],
    ]
    first = everything["records"][0]
    assert {key: first[key] for key in ("business_date", "channel", "kind", "percent")} == {
        "business_date": "2026-11-13",
        "channel": "dine_in",
        "kind": "amount",
        "percent": None,
    }
    assert "applied_by" not in first

    for reason in usd["by_reason"]:
        page = read(client, RECORDS, **FRIDAY, reason_id=reason["reason_id"]).json()
        assert page["totals"] == [{"currency": "USD", "amount": reason["amount"]}]
        assert page["record_count"] == reason["discounts"] == len(page["records"])
        assert {record["order_id"] for record in page["records"]} <= set(orders.values())
        assert len({record["order_id"] for record in page["records"]}) == reason["orders"]


def test_renamed_reason_is_one_row_that_matches_its_evidence(week):
    client, engine, orders = week
    with Session(engine) as session:
        owner = session.scalar(select(StaffUser.id).where(StaffUser.login == "test.owner"))
        session.get(DiscountReason, LONG_WAIT).label = "Slow kitchen"
        add_discount(session, RESTAURANT_ID, orders["c"], LONG_WAIT, "Slow kitchen", "1.00", owner)
        session.commit()

    [usd] = read(client, **FRIDAY).json()["currencies"]
    slow, regular = usd["by_reason"]
    assert slow == {
        "reason_id": str(LONG_WAIT),
        "reason_label": "Slow kitchen",
        "amount": "3.25",
        "share_of_sales_percent": "9.85",
        "discounts": 3,
        "orders": 3,
    }
    assert (regular["reason_label"], regular["amount"]) == ("Regular guest", "2.00")

    page = read(client, RECORDS, **FRIDAY, reason_id=str(LONG_WAIT)).json()
    assert page["totals"] == [{"currency": "USD", "amount": slow["amount"]}]
    assert page["record_count"] == slow["discounts"] == len(page["records"])
    # Each record keeps the label it was given at the time.
    assert [record["reason_label"] for record in page["records"]] == [
        "Long wait",
        "Long wait",
        "Slow kitchen",
    ]


def sell_during_the_read(monkeypatch, engine, on_query):
    """Commit a discounted Friday order from a second session, between two reads of one
    request: just before the ``on_query``-th discount query is built."""
    original, built = giveaways._discounts_of_orders, []

    def hooked(query):
        built.append(query)
        if len(built) == on_query:
            with Session(engine) as other:
                owner = other.scalar(select(StaffUser.id).where(StaffUser.login == "test.owner"))
                lemonade = other.get(MenuItem, seed_id("menu:lemonade"))
                add_order(
                    other,
                    RESTAURANT_ID,
                    utc("2026-11-13T20:00"),
                    [(lemonade, 1, "4.50")],
                    discount="2.00",
                    by=owner,
                )
                other.commit()
        return original(query)

    monkeypatch.setattr(giveaways, "_discounts_of_orders", hooked)


def figures(report):
    [usd] = report["currencies"]
    return usd["orders"], usd["gross_sales"], usd["total_given_away"]


def test_report_is_one_snapshot_when_an_order_is_saved_during_the_read(week, monkeypatch):
    client, engine, _ = week
    # Saved after gross sales were read and before the discounts are read.
    sell_during_the_read(monkeypatch, engine, on_query=1)

    assert figures(read(client, **FRIDAY).json()) == (3, "33.00", "4.25")
    assert figures(read(client, **FRIDAY).json()) == (4, "37.50", "6.25")


def test_discount_records_are_one_snapshot_when_one_is_saved_during_the_read(week, monkeypatch):
    client, engine, _ = week
    # Saved after the count and total were read and before the page is read.
    sell_during_the_read(monkeypatch, engine, on_query=2)

    during = read(client, RECORDS, **FRIDAY).json()
    assert (during["record_count"], len(during["records"])) == (3, 3)
    assert during["totals"] == [{"currency": "USD", "amount": "4.25"}]
    assert sum(Decimal(record["amount"]) for record in during["records"]) == Decimal("4.25")

    after = read(client, RECORDS, **FRIDAY).json()
    assert (after["record_count"], len(after["records"])) == (4, 4)
    assert after["totals"] == [{"currency": "USD", "amount": "6.25"}]


def test_discount_records_are_paged_with_the_full_total(week):
    client, _, _ = week
    first = read(client, RECORDS, **FRIDAY, limit=2).json()
    last = read(client, RECORDS, **FRIDAY, limit=2, offset=2).json()
    beyond = read(client, RECORDS, **FRIDAY, offset=10).json()

    assert (len(first["records"]), first["next_offset"]) == (2, 2)
    assert (len(last["records"]), last["next_offset"]) == (1, None)
    assert (beyond["records"], beyond["next_offset"], beyond["record_count"]) == ([], None, 3)
    assert first["totals"] == last["totals"] == [{"currency": "USD", "amount": "4.25"}]
    ids = [record["discount_id"] for record in first["records"] + last["records"]]
    assert len(set(ids)) == 3
    assert client.get(RECORDS, params={"limit": 101}).status_code == 422
    assert client.get(RECORDS, params={"offset": -1}).status_code == 422


def test_report_and_records_cover_at_most_the_evidence_window(week):
    client, _, _ = week
    # 31 business days is the most sales_summary evidence opens, so it is the limit here too.
    month = {"start_date": "2026-10-14", "end_date": "2026-11-13"}
    longer = {"start_date": "2026-10-13", "end_date": "2026-11-13"}
    for url in (URL, RECORDS):
        read(client, url, **month)  # asserts 200
        refused = client.get(url, params=longer)
        assert (refused.status_code, refused.json()["code"]) == (422, "period_too_long")
    evidence = client.post(EVIDENCE, json={"metric": "sales_summary", "period": month})
    assert evidence.status_code == 200, evidence.text


def test_period_without_orders_or_without_discounts_never_shows_a_made_up_figure(week):
    client, _, _ = week
    empty = read(client, start_date="2026-11-10").json()
    assert empty["currencies"] == []
    assert "There are no orders in this period." in empty["notes"]
    assert read(client, RECORDS, start_date="2026-11-10").json()["totals"] == []

    both_days = read(client, start_date="2026-11-13", end_date="2026-11-14").json()
    [usd] = both_days["currencies"]
    assert (usd["orders"], usd["gross_sales"], usd["total_given_away"]) == (4, "37.50", "5.25")

    default = read(client).json()
    assert len(default["defaults_applied"]) == 1


def test_another_restaurants_discounts_never_count(week):
    client, _, _ = week
    assert client.get(OTHER_URL, params=FRIDAY).status_code == 404
    assert client.get(URL, params={**FRIDAY, "restaurant_id": str(OTHER_ID)}).status_code == 422

    login(client, "other.owner")
    [theirs] = read(client, OTHER_URL, **FRIDAY).json()["currencies"]
    assert (theirs["gross_sales"], theirs["total_given_away"]) == ("700.00", "50.00")
    records = read(client, OTHER_URL + "/discounts", **FRIDAY).json()
    assert records["totals"] == [{"currency": "USD", "amount": "50.00"}]
    # Our reason id does not open their records, and theirs does not match ours.
    assert (
        read(client, OTHER_URL + "/discounts", **FRIDAY, reason_id=str(LONG_WAIT)).json()["records"]
        == []
    )


def test_only_staff_with_reports_read_may_open_the_report(staff_api):
    client, _ = staff_api
    assert client.get(URL).status_code == 401
    assert client.get(RECORDS).status_code == 401
    login(client)
    enroll(client, "Waiter")
    login(client, "test.waiter")
    for url in (URL, RECORDS):
        denied = client.get(url)
        assert (denied.status_code, denied.json()["code"]) == (403, "permission_denied")
