"""Load synthetic development data: ``python -m scripts.seed`` (from ``backend/``).

Idempotent: every row has a fixed UUID derived from a readable key and is
inserted with ON CONFLICT DO NOTHING, so running it again changes nothing.
All data is invented; there are no real restaurants, guests or employees.
Menu names and USD prices mirror frontend/src/data/sampleMenu.ts.
"""

import uuid
from decimal import Decimal

from sqlalchemy import Engine, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db import get_engine
from app.models import (
    KitchenStation,
    MenuItem,
    MenuItemPrice,
    Order,
    OrderItem,
    OrderItemStatusEvent,
    Restaurant,
)

_NAMESPACE = uuid.UUID("5c0d7d2e-6f1b-4a43-9a51-128000000000")


def seed_id(key: str) -> uuid.UUID:
    return uuid.uuid5(_NAMESPACE, key)


RESTAURANT_ID = seed_id("restaurant:demo")

STATIONS = {
    "cold": "Cold mezze",
    "grill": "Grill",
    "fryer": "Fryer",
    "bar": "Bar",
    "pastry": "Pastry",
}

# key: (name, description, category, station, USD price, available)
MENU = {
    "hummus": (
        "Hummus & warm pita",
        "Silky chickpeas, tahini, olive oil",
        "Mezze",
        "cold",
        "6.50",
        True,
    ),
    "fattoush": (
        "Garden fattoush",
        "Crisp greens, sumac, toasted pita",
        "Mezze",
        "cold",
        "8.00",
        True,
    ),
    "halloumi": ("Grilled halloumi", "Golden cheese, herbs, lemon", "Mezze", "grill", "9.50", True),
    "chicken": (
        "Lemon herb chicken",
        "Chargrilled chicken, seasonal greens",
        "Mains",
        "grill",
        "16.50",
        True,
    ),
    "fries": (
        "Za’atar fries",
        "Crispy potatoes, za’atar, sea salt",
        "Sides",
        "fryer",
        "5.00",
        True,
    ),
    "lemonade": ("Mint lemonade", "Fresh lemon, garden mint, ice", "Drinks", "bar", "4.50", True),
    "coffee": ("Iced oat latte", "Double espresso, oat milk, ice", "Drinks", "bar", "5.50", True),
    "cake": (
        "Pistachio cloud",
        "Soft sponge, cream, pistachio",
        "Dessert",
        "pastry",
        "7.50",
        False,
    ),
}

# One sample order so kitchen screens have something to show: (menu key, quantity, statuses).
SAMPLE_ORDER = [
    ("hummus", 2, ["queued", "preparing"]),
    ("chicken", 1, ["queued"]),
    ("lemonade", 2, ["queued", "preparing", "ready"]),
]


def _insert_ignore(session: Session, model: type, rows: list[dict]) -> None:
    if rows:
        session.execute(insert(model).values(rows).on_conflict_do_nothing())


def seed(session: Session) -> None:
    _insert_ignore(
        session, Restaurant, [{"id": RESTAURANT_ID, "name": "Demo Restaurant (synthetic)"}]
    )
    _insert_ignore(
        session,
        KitchenStation,
        [
            {"id": seed_id(f"station:{key}"), "restaurant_id": RESTAURANT_ID, "name": name}
            for key, name in STATIONS.items()
        ],
    )
    _insert_ignore(
        session,
        MenuItem,
        [
            {
                "id": seed_id(f"menu:{key}"),
                "restaurant_id": RESTAURANT_ID,
                "station_id": seed_id(f"station:{station}"),
                "name": name,
                "description": description,
                "category": category,
                "is_available": available,
            }
            for key, (name, description, category, station, _, available) in MENU.items()
        ],
    )
    _insert_ignore(
        session,
        MenuItemPrice,
        [
            {
                "id": seed_id(f"price:{key}:USD"),
                "restaurant_id": RESTAURANT_ID,
                "menu_item_id": seed_id(f"menu:{key}"),
                "currency": "USD",
                "amount": Decimal(price),
            }
            for key, (_, _, _, _, price, _) in MENU.items()
        ],
    )

    order_id = seed_id("order:sample-1")
    _insert_ignore(
        session,
        Order,
        [
            {
                "id": order_id,
                "restaurant_id": RESTAURANT_ID,
                "idempotency_key": seed_id("order:sample-1:idempotency"),
                "currency": "USD",
            }
        ],
    )
    items, events = [], []
    for key, quantity, statuses in SAMPLE_ORDER:
        name, _, _, station, price, _ = MENU[key]
        item_id = seed_id(f"order:sample-1:item:{key}")
        items.append(
            {
                "id": item_id,
                "restaurant_id": RESTAURANT_ID,
                "order_id": order_id,
                "menu_item_id": seed_id(f"menu:{key}"),
                "station_id": seed_id(f"station:{station}"),
                "item_name": name,
                "quantity": quantity,
                "unit_price": Decimal(price),
                "currency": "USD",
                "status": statuses[-1],
            }
        )
        # Status events have identity keys, so idempotency comes from inserting
        # them only together with their (newly created) order item below.
        events.extend(
            {
                "restaurant_id": RESTAURANT_ID,
                "order_item_id": item_id,
                "from_status": previous,
                "to_status": status,
            }
            for previous, status in zip([None, *statuses], statuses, strict=False)
        )

    existing = session.scalar(
        select(func.count()).select_from(OrderItem).where(OrderItem.order_id == order_id)
    )
    if not existing:
        _insert_ignore(session, OrderItem, items)
        _insert_ignore(session, OrderItemStatusEvent, events)


def run(engine: Engine | None = None) -> None:
    with Session(engine or get_engine()) as session, session.begin():
        seed(session)


if __name__ == "__main__":
    run()
    print("Seeded synthetic development data for 'Demo Restaurant (synthetic)'.")
