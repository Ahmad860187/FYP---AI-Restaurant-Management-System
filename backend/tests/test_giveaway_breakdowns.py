"""Giveaways by service and by item (SCRUM-93). Synthetic data only.

On top of the Friday of ``tests.test_giveaways`` (A and B are evening orders), the
``services`` fixture adds Friday orders placed at the service edges, Asia/Beirut time:

    04:00  morning  Hummus 6.50                              discount 0.50
    12:00  lunch    Lemonade 4.50                            discount 0.25
    17:00  evening  no lines (nothing to allocate to)        discount 0.10
    02:30  evening  Fattoush, Hummus, Lemonade at 3.00 each  discount 1.00 (Saturday 00:30 UTC)

By item: A's 1.75 is 1.30 hummus and 0.45 lemonade, B's 2.50 is all hummus, and the 1.00
splits 0.34, 0.33, 0.33 in line order.
"""

from datetime import timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.insights.giveaways import allocate
from app.models import MenuItem, OrderItem, OrderItemStatusEvent, StaffAudit, StaffUser
from scripts.seed import RESTAURANT_ID, seed_id
from tests.test_giveaways import FRIDAY, OTHER_URL, RECORDS, URL, read
from tests.test_giveaways import staff_api as staff_api
from tests.test_giveaways import week as week
from tests.test_insights import add_order, utc
from tests.test_staff_access import enroll, login

SHARES = URL + "/item-shares"
HUMMUS, FATTOUSH, LEMONADE = (seed_id(f"menu:{key}") for key in ("hummus", "fattoush", "lemonade"))


def cents(*values):
    return [Decimal(value) for value in values]


def test_allocation_is_proportional_and_sums_exactly():
    assert allocate(Decimal("1.75"), cents("13.00", "4.50")) == cents("1.30", "0.45")
    assert allocate(Decimal("2.50"), cents("6.50")) == cents("2.50")
    # A third of a dollar each: the spare cent goes to the first line of the tie.
    assert allocate(Decimal("1.00"), cents("3.00", "3.00", "3.00")) == cents("0.34", "0.33", "0.33")
    # Two spare cents go to the two largest remainders, never more than one each.
    split = allocate(Decimal("0.05"), cents("1.00", "1.00", "1.00"))
    assert split == cents("0.02", "0.02", "0.01")
    for amount, weights in [("9.99", ["7.00", "0.01", "2.33", "4.10"]), ("0.01", ["1", "1"])]:
        split = allocate(Decimal(amount), cents(*weights))
        assert sum(split) == Decimal(amount)
        assert split == allocate(Decimal(amount), cents(*weights))  # deterministic


def test_allocation_has_nothing_to_split_over_when_the_lines_are_worth_nothing():
    assert allocate(Decimal("1.00"), []) is None
    assert allocate(Decimal("1.00"), cents("0.00", "0.00")) is None
    assert allocate(Decimal("1.00"), cents("0.00", "2.00")) == cents("0.00", "1.00")
    with pytest.raises(ValueError):
        allocate(Decimal("0.005"), cents("1.00"))


@pytest.fixture
def services(week):
    client, engine, orders = week
    with Session(engine) as session:
        owner = session.scalar(select(StaffUser.id).where(StaffUser.login == "test.owner"))
        dishes = {key: session.get(MenuItem, key) for key in (HUMMUS, FATTOUSH, LEMONADE)}

        def order(placed, lines, discount):
            order_id = add_order(
                session, RESTAURANT_ID, utc(placed), [], by=owner, discount=discount
            )
            for position, (dish, price) in enumerate(lines):
                session.add(
                    OrderItem(
                        restaurant_id=RESTAURANT_ID,
                        order_id=UUID(order_id),
                        menu_item_id=dish,
                        station_id=dishes[dish].station_id,
                        item_name=dishes[dish].name,
                        quantity=1,
                        unit_price=Decimal(price),
                        currency="USD",
                        created_at=utc(placed) + timedelta(seconds=position),
                    )
                )
            return order_id

        orders |= {
            "morning": order("2026-11-13T02:00", [(HUMMUS, "6.50")], "0.50"),
            "lunch": order("2026-11-13T10:00", [(LEMONADE, "4.50")], "0.25"),
            "empty": order("2026-11-13T15:00", [], "0.10"),
            "late": order(
                "2026-11-14T00:30",
                [(FATTOUSH, "3.00"), (HUMMUS, "3.00"), (LEMONADE, "3.00")],
                "1.00",
            ),
        }
        session.commit()
    return client, engine, orders


def test_discounts_by_service_follow_the_order_time_and_add_up_to_the_total(services):
    client, _, orders = services
    [usd] = read(client, **FRIDAY).json()["currencies"]

    assert (usd["total_given_away"], usd["gross_sales"]) == ("6.10", "53.00")
    assert [
        (row["service"], row["amount"], row["discounts"], row["orders"])
        for row in usd["by_service"]
    ] == [
        ("morning", "0.50", 1, 1),
        ("lunch", "0.25", 1, 1),
        ("evening", "5.35", 5, 4),
    ]
    assert sum(Decimal(row["amount"]) for row in usd["by_service"]) == Decimal("6.10")

    for row in usd["by_service"]:
        page = read(client, RECORDS, **FRIDAY, service=row["service"], limit=2).json()
        records, pages = page["records"], 1
        while page["next_offset"] is not None:
            page = read(
                client,
                RECORDS,
                **FRIDAY,
                service=row["service"],
                limit=2,
                offset=page["next_offset"],
            ).json()
            records, pages = records + page["records"], pages + 1
        assert page["totals"] == [{"currency": "USD", "amount": row["amount"]}]
        assert sum(Decimal(record["amount"]) for record in records) == Decimal(row["amount"])
        assert {record["service"] for record in records} == {row["service"]}
        assert page["record_count"] == row["discounts"] == len(records)
    late = read(client, RECORDS, **FRIDAY, service="evening").json()["records"][-1]
    assert (late["order_id"], late["business_date"]) == (orders["late"], "2026-11-13")
    # Combined with a reason: only the lunch's Long wait discounts.
    both = read(
        client,
        RECORDS,
        **FRIDAY,
        service="lunch",
        reason_id=str(seed_id("discount-reason:Long wait")),
    )
    assert both.json()["totals"] == [{"currency": "USD", "amount": "0.25"}]
    assert client.get(RECORDS, params={**FRIDAY, "service": "night"}).status_code == 422


def test_discounts_by_item_split_each_discount_over_its_lines(services):
    client, _, _ = services
    report = read(client, **FRIDAY).json()
    [usd] = report["currencies"]

    assert usd["by_item"] == [
        {"menu_item_id": str(HUMMUS), "item_label": "Hummus & warm pita", "amount": "4.63",
         "share_of_sales_percent": "8.74", "lines": 4, "orders": 4},
        {"menu_item_id": str(LEMONADE), "item_label": "Mint lemonade", "amount": "1.03",
         "share_of_sales_percent": "1.94", "lines": 3, "orders": 3},
        {"menu_item_id": str(FATTOUSH), "item_label": "Garden fattoush", "amount": "0.34",
         "share_of_sales_percent": "0.64", "lines": 1, "orders": 1},
        {"menu_item_id": None, "item_label": "Not allocated", "amount": "0.10",
         "share_of_sales_percent": "0.19", "lines": 0, "orders": 1},
    ]  # fmt: skip
    assert sum(Decimal(row["amount"]) for row in usd["by_item"]) == Decimal(usd["total_given_away"])
    assert not any("shift" in note or "item or employee" in note for note in report["notes"])
    assert "No figure is shown per employee." in report["notes"]

    late = [
        (row["item_label"], row["share"], row["discount_amount"], row["order_value"])
        for row in read(client, SHARES, **FRIDAY).json()["records"]
        if row["discount_amount"] == "1.00"
    ]
    assert late == [
        ("Garden fattoush", "0.34", "1.00", "9.00"),
        ("Hummus & warm pita", "0.33", "1.00", "9.00"),
        ("Mint lemonade", "0.33", "1.00", "9.00"),
    ]


def test_a_tied_cent_goes_to_the_line_submitted_first(week):
    """Same value, same timestamp, ids sorting against the submission: receipt order wins."""
    client, engine, _ = week
    first, second = UUID(int=2**128 - 1), UUID(int=1)  # hummus submitted first, id sorts last
    with Session(engine) as session:
        owner = session.scalar(select(StaffUser.id).where(StaffUser.login == "test.owner"))
        placed = utc("2026-11-13T09:00")
        order_id = add_order(session, RESTAURANT_ID, placed, [], by=owner, discount="0.01")
        for line_id, dish in ((first, HUMMUS), (second, LEMONADE)):
            session.add(
                OrderItem(
                    id=line_id,
                    restaurant_id=RESTAURANT_ID,
                    order_id=UUID(order_id),
                    menu_item_id=dish,
                    station_id=session.get(MenuItem, dish).station_id,
                    item_name=session.get(MenuItem, dish).name,
                    quantity=1,
                    unit_price=Decimal("3.00"),
                    currency="USD",
                    created_at=placed,
                )
            )
            session.flush()
            session.add(
                OrderItemStatusEvent(
                    restaurant_id=RESTAURANT_ID, order_item_id=line_id, to_status="queued"
                )
            )
            session.flush()
        session.commit()

    shares = [
        (row["order_item_id"], row["share"])
        for row in read(client, SHARES, **FRIDAY).json()["records"]
        if row["order_id"] == order_id
    ]
    assert shares == [(str(first), "0.01")]


def test_item_shares_reproduce_every_item_figure_across_pages(services):
    client, engine, _ = services
    [usd] = read(client, **FRIDAY).json()["currencies"]
    everything = read(client, SHARES, **FRIDAY).json()
    assert everything["totals"] == [{"currency": "USD", "amount": usd["total_given_away"]}]

    for row in usd["by_item"]:
        which = (
            {"unallocated": "true"}
            if row["menu_item_id"] is None
            else {"menu_item_id": row["menu_item_id"]}
        )
        page = read(client, SHARES, **FRIDAY, **which, limit=1).json()
        records = page["records"]
        while page["next_offset"] is not None:
            page = read(
                client, SHARES, **FRIDAY, **which, limit=1, offset=page["next_offset"]
            ).json()
            records += page["records"]
        assert page["totals"] == [{"currency": "USD", "amount": row["amount"]}]
        assert sum(Decimal(record["share"]) for record in records) == Decimal(row["amount"])
        assert page["record_count"] == len(records)
        assert len({record["order_item_id"] for record in records} - {None}) == row["lines"]
        assert len({record["order_id"] for record in records}) == row["orders"]
    [unallocated] = read(client, SHARES, **FRIDAY, unallocated="true").json()["records"]
    assert (unallocated["order_item_id"], unallocated["line_value"], unallocated["quantity"]) == (
        None,
        None,
        None,
    )
    assert (unallocated["order_value"], unallocated["share"]) == ("0.00", "0.10")

    both = client.get(SHARES, params={**FRIDAY, "unallocated": "true", "menu_item_id": str(HUMMUS)})
    assert (both.status_code, both.json()["code"]) == (422, "invalid_filter")
    assert read(client, SHARES, **FRIDAY).headers["Cache-Control"] == "no-store"
    with Session(engine) as session:
        audit = session.scalar(
            select(StaffAudit).where(StaffAudit.target == "giveaways:item-shares")
        )
        assert (audit.action, audit.outcome) == ("reports.read", "allowed")


def test_item_shares_cover_at_most_31_business_days(services):
    client, _, _ = services
    read(client, SHARES, start_date="2026-10-14", end_date="2026-11-13")
    refused = client.get(SHARES, params={"start_date": "2026-10-13", "end_date": "2026-11-13"})
    assert (refused.status_code, refused.json()["code"]) == (422, "period_too_long")


def test_another_restaurants_lines_never_count(services):
    client, _, _ = services
    ours = read(client, SHARES, **FRIDAY).json()["records"]
    assert {row["menu_item_id"] for row in ours} == {
        str(HUMMUS),
        str(LEMONADE),
        str(FATTOUSH),
        None,
    }

    login(client, "other.owner")
    [theirs] = read(client, OTHER_URL, **FRIDAY).json()["currencies"]
    assert [(row["item_label"], row["amount"]) for row in theirs["by_item"]] == [
        ("Hummus & warm pita", "50.00")
    ]
    assert [row["amount"] for row in theirs["by_service"]] == ["0.00", "0.00", "50.00"]
    assert (
        read(client, OTHER_URL + "/item-shares", **FRIDAY, menu_item_id=str(HUMMUS)).json()[
            "records"
        ]
        == []
    )
    assert client.get(SHARES, params=FRIDAY).status_code == 404


def test_only_staff_with_reports_read_may_open_item_shares(staff_api):
    client, _ = staff_api
    assert client.get(SHARES).status_code == 401
    login(client)
    enroll(client, "Waiter")
    login(client, "test.waiter")
    denied = client.get(SHARES)
    assert (denied.status_code, denied.json()["code"]) == (403, "permission_denied")
