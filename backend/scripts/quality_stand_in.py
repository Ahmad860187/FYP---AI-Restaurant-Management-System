"""Stand-in data for the ADR-0004 Rule 6 quality test until SCRUM-155 exists.

Two small synthetic restaurants with clearly different figures: about two months of orders
and sell-outs, written only to ``_dev``, ``_demo`` or ``_test`` databases. A run on them is a
rehearsal and never counts as the Rule 6 run. Delete this module once SCRUM-155's history is
loaded for the official run.
"""

import os
import random
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.insights import metrics
from app.models import (
    KitchenStation,
    MenuCategory,
    MenuItem,
    MenuItemUnavailability,
    Order,
    OrderItem,
    Restaurant,
)
from app.order_numbers import allocate_display_number
from scripts.seed import seed_id

STAND_IN_ID = seed_id("restaurant:quality-stand-in")
STAND_IN_OTHER_ID = seed_id("restaurant:quality-stand-in-other")
STAND_IN_DAYS = 62  # covers last month on any run date
_DISHES = (
    "Hummus & warm pita",
    "Garden fattoush",
    "Grilled halloumi",
    "Lemon herb chicken",
    "Za’atar fries",
    "Mint lemonade",
    "Iced oat latte",
)
_STAND_INS = {
    STAND_IN_ID: (
        "Quality stand-in (synthetic)",
        (8, 14),
        ("6.50", "8.00", "9.50", "16.50", "5.00", "4.50", "5.50"),
    ),
    STAND_IN_OTHER_ID: (
        "Quality stand-in other (synthetic)",
        (20, 28),
        ("7.15", "8.85", "10.35", "18.95", "5.65", "4.95", "6.15"),
    ),
}
_LOCAL = text(
    "SELECT (CAST(:day AS date) + make_interval(hours => :hour, mins => :minute))"
    " AT TIME ZONE (SELECT timezone FROM restaurants WHERE id = :restaurant_id)"
)


def stand_in_refusal(database_url: str) -> str | None:
    """Why stand-in data may not be written to this database, or None."""
    database = make_url(database_url).database or ""
    if os.getenv("APP_ENV", "development").strip().lower() == "production":
        return "APP_ENV is production."
    if not database.endswith(("_dev", "_demo", "_test")):
        return f"database '{database}' does not end in _dev, _demo or _test."
    return None


def _seed_day(session: Session, restaurant_id: UUID, day: date, dishes: list, spec: tuple) -> None:
    _, (low, high), prices = spec
    rng = random.Random(f"{restaurant_id}:{day.isoformat()}")

    def local(hour: int, minute: int) -> datetime:
        values = {"day": day, "hour": hour, "minute": minute, "restaurant_id": restaurant_id}
        return session.scalar(_LOCAL, values)

    for _ in range(rng.randint(low, high)):
        placed = local(rng.choice((12, 13, 13, 14, 19, 20, 20, 21, 22)), rng.randrange(60))
        business_date, number = allocate_display_number(session, restaurant_id, at=placed)
        channel = "dine_in" if rng.random() < 0.6 else "takeaway"
        order = Order(
            restaurant_id=restaurant_id,
            idempotency_key=uuid4(),
            request_hash="0" * 64,
            channel=channel,
            table_label=f"T{rng.randint(1, 12)}" if channel == "dine_in" else None,
            business_date=business_date,
            display_number=number,
            currency="USD",
            created_at=placed,
        )
        session.add(order)
        session.flush()
        for dish in rng.sample(dishes, rng.randint(1, 3)):
            session.add(
                OrderItem(
                    restaurant_id=restaurant_id,
                    order_id=order.id,
                    menu_item_id=dish.id,
                    station_id=dish.station_id,
                    item_name=dish.name,
                    quantity=rng.randint(1, 3),
                    unit_price=Decimal(prices[dish.sort_order]),
                    currency="USD",
                    created_at=placed,
                )
            )
    if rng.random() < 0.5:
        start = local(18, 0)
        session.add(
            MenuItemUnavailability(
                restaurant_id=restaurant_id,
                menu_item_id=rng.choice(dishes).id,
                reason="sold_out",
                started_at=start,
                ended_at=start + timedelta(hours=rng.randint(1, 4)),
            )
        )
    session.flush()


def seed_stand_in(session: Session, days: int = STAND_IN_DAYS) -> None:
    """Create the two stand-in restaurants and fill any of their last ``days`` business days
    that has no orders yet. Synthetic only; never deletes or changes existing rows."""
    for restaurant_id, spec in _STAND_INS.items():
        if session.get(Restaurant, restaurant_id) is None:
            session.add(Restaurant(id=restaurant_id, name=spec[0], menu_currency="USD"))
            station = KitchenStation(
                id=seed_id(f"{restaurant_id}:station"), restaurant_id=restaurant_id, name="Kitchen"
            )
            category = MenuCategory(
                id=seed_id(f"{restaurant_id}:category"), restaurant_id=restaurant_id, name="Menu"
            )
            session.flush()
            session.add_all([station, category])
            session.flush()
            session.add_all(
                MenuItem(
                    id=seed_id(f"{restaurant_id}:dish:{number}"),
                    restaurant_id=restaurant_id,
                    category_id=category.id,
                    station_id=station.id,
                    name=name,
                    sort_order=number,
                )
                for number, name in enumerate(_DISHES)
            )
            session.flush()
        dishes = list(
            session.scalars(
                select(MenuItem)
                .where(MenuItem.restaurant_id == restaurant_id)
                .order_by(MenuItem.sort_order)
            )
        )
        today = metrics.catalog(session, restaurant_id).today
        first = today - timedelta(days=days)
        seeded = set(
            session.scalars(
                select(Order.business_date)
                .where(Order.restaurant_id == restaurant_id, Order.business_date >= first)
                .distinct()
            )
        )
        for back in range(1, days + 1):
            if (day := today - timedelta(days=back)) not in seeded:
                _seed_day(session, restaurant_id, day, dishes, spec)
