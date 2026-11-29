"""Preparation suggestions from the kitchen's scoped order history."""

from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.insights import metrics
from app.models import Ingredient, MenuItem, MenuItemUnavailability, Order, Recipe, RecipeComponent
from scripts.seed import RESTAURANT_ID, seed_id
from tests.test_bills import place_order
from tests.test_staff_access import BASE, login
from tests.test_staff_access import staff_api as staff_api


def test_same_weekday_breakdown_and_booking_input(staff_api):
    client, engine = staff_api
    url = BASE + "/insights/prep-suggestions"
    assert client.get(url).status_code == 401
    login(client)
    order_a = place_order(client, ("hummus", 2))
    order_b = place_order(client, ("hummus", 4))
    order_c = place_order(client, ("hummus", 3))
    stockout_order = place_order(client, ("hummus", 1))
    different_day = place_order(client, ("hummus", 20))
    item_id = seed_id("menu:hummus")
    with Session(engine) as session, session.begin():
        context = metrics._restaurant(session, RESTAURANT_ID)
        today = context.today
        timezone = ZoneInfo(context.timezone)
        for order_id, days, hour in [
            (order_a, 7, 13),
            (order_b, 14, 13),
            (order_c, 21, 13),
            (stockout_order, 28, 13),
            (different_day, 1, 13),
        ]:
            when = today - timedelta(days=days)
            session.execute(
                update(Order)
                .where(Order.id == order_id)
                .values(
                    business_date=when,
                    created_at=datetime(when.year, when.month, when.day, hour, tzinfo=timezone),
                    channel="dine_in",
                    table_label="T1",
                )
            )
        when = today - timedelta(days=28)
        begins = datetime(when.year, when.month, when.day, 14, tzinfo=timezone)
        session.add(
            MenuItemUnavailability(
                restaurant_id=RESTAURANT_ID,
                menu_item_id=item_id,
                reason="sold_out",
                started_at=begins,
                ended_at=begins + timedelta(hours=1),
            )
        )
        session.get(MenuItem, item_id).is_available = False
        ingredient = Ingredient(
            restaurant_id=RESTAURANT_ID,
            name="Prep test chickpeas",
            base_unit="g",
            unit_cost=Decimal("0.020000"),
            currency="USD",
        )
        recipe = Recipe(
            restaurant_id=RESTAURANT_ID,
            menu_item_id=item_id,
            name="Prep hummus portions",
            yield_quantity=2,
            yield_unit="piece",
            is_complete=True,
        )
        session.add_all([ingredient, recipe])
        session.flush()
        session.add(
            RecipeComponent(
                restaurant_id=RESTAURANT_ID,
                recipe_id=recipe.id,
                ingredient_id=ingredient.id,
                quantity=115,
                unit="g",
            )
        )

    query = {
        "business_date": today.isoformat(),
        "morning_bookings": 0,
        "lunch_bookings": 3,
        "evening_bookings": 0,
    }
    result = client.get(url, params=query)
    assert result.status_code == 200, result.text
    plan = result.json()
    assert plan["sample_days"] == 4
    assert plan["minimum_sample_days"] == 3
    dish = next(row for row in plan["rows"] if row["item"] == "Hummus & warm pita")
    assert [dish["morning"], dish["lunch"], dish["evening"]] == [None, 9, None]
    assert dish["waste_per_extra_portion"] == "1.15"
    assert dish["sales_per_missing_portion"] == "6.50"
    assert dish["basis"]["lunch"] == {
        "dates": [(today - timedelta(days=offset)).isoformat() for offset in (7, 14, 21)],
        "sold_out_dates": [(today - timedelta(days=28)).isoformat()],
        "typical_quantity": 3,
        "bookings_raised_quantity": True,
        "bookings_ignored": False,
    }
    with_no_bookings = client.get(url, params={**query, "lunch_bookings": 0}).json()
    baseline = next(row for row in with_no_bookings["rows"] if row["item_id"] == dish["item_id"])
    assert baseline["lunch"] == 3
    evidence_url = url + "/evidence"
    evidence_params = {
        "business_date": today.isoformat(),
        "part": "lunch",
        "item_id": str(item_id),
        "bookings": 3,
        "as_of": today.isoformat(),
        "limit": 2,
    }
    first = client.get(evidence_url, params=evidence_params)
    assert first.status_code == 200, first.text
    assert first.headers["Cache-Control"] == "no-store"
    page = first.json()
    assert page["quantity"] == dish["lunch"] and page["basis"] == dish["basis"]["lunch"]
    assert page["bookings"] == 3 and page["record_count"] == 3
    assert page["next_offset"] == 2
    [outage] = page["stockouts"]
    assert outage["business_date"] == (today - timedelta(days=28)).isoformat()
    assert outage["starts_at"] < outage["ends_at"]
    tail = client.get(evidence_url, params={**evidence_params, "offset": 2}).json()
    records = page["records"] + tail["records"]
    assert {record["id"]: record["dish_quantity"] for record in records} == {
        order_a: 2,
        order_b: 4,
        order_c: 3,
    }
    assert all(record["channel"] == "dine_in" for record in records)
    assert sum(record["dish_quantity"] for record in records) == page["quantity"]
    assert tail["next_offset"] is None


def test_takeaway_after_midnight_requires_enough_comparable_days(staff_api):
    client, engine = staff_api
    login(client)
    orders = [place_order(client, ("hummus", count)) for count in (7, 4, 5)]
    with Session(engine) as session:
        context = metrics._restaurant(session, RESTAURANT_ID)
        today = context.today
        zone = ZoneInfo(context.timezone)
    url = BASE + "/insights/prep-suggestions"
    query = {
        "business_date": today.isoformat(),
        "morning_bookings": 0,
        "lunch_bookings": 0,
        "evening_bookings": 10,
    }

    for index, order_id in enumerate(orders, 1):
        day = today - timedelta(weeks=index)
        with Session(engine) as session, session.begin():
            order = session.get(Order, order_id)
            order.business_date = day
            order.created_at = datetime.combine(
                day + timedelta(days=1), datetime.min.time().replace(hour=2, minute=30), zone
            )
        response = client.get(url, params=query)
        assert response.status_code == 200, response.text
        plan = response.json()
        dish = next(row for row in plan["rows"] if row["item_id"] == str(seed_id("menu:hummus")))
        assert plan["sample_days"] == index
        assert len(dish["basis"]["evening"]["dates"]) == index
        assert dish["morning"] is None
        assert dish["evening"] == (5 if index == 3 else None)
        assert dish["basis"]["evening"]["bookings_raised_quantity"] is False
        assert dish["basis"]["evening"]["bookings_ignored"] is (index == 3)
        evidence = client.get(
            url + "/evidence",
            params={
                "business_date": today.isoformat(),
                "item_id": dish["item_id"],
                "part": "evening",
                "bookings": 10,
            },
        ).json()
        assert evidence["quantity"] == dish["evening"]
        assert evidence["record_count"] == index
        assert all(row["channel"] == "takeaway" for row in evidence["records"])
