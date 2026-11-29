"""Preparation suggestions from the kitchen's scoped order history."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.insights import metrics
from app.models import Order
from scripts.seed import RESTAURANT_ID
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
    different_day = place_order(client, ("hummus", 20))
    with Session(engine) as session, session.begin():
        context = metrics._restaurant(session, RESTAURANT_ID)
        today = context.today
        timezone = ZoneInfo(context.timezone)
        for order_id, days, hour in [
            (order_a, 7, 13),
            (order_b, 14, 13),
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

    query = {
        "business_date": today.isoformat(),
        "morning_bookings": 0,
        "lunch_bookings": 3,
        "evening_bookings": 0,
    }
    result = client.get(url, params=query)
    assert result.status_code == 200, result.text
    plan = result.json()
    assert plan["sample_days"] == 2
    dish = next(row for row in plan["rows"] if row["item"] == "Hummus & warm pita")
    assert [dish["morning"], dish["lunch"], dish["evening"]] == [0, 9, 0]
    with_no_bookings = client.get(url, params={**query, "lunch_bookings": 0}).json()
    baseline = next(row for row in with_no_bookings["rows"] if row["item_id"] == dish["item_id"])
    assert baseline["lunch"] == 3
