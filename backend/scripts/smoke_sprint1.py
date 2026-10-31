"""Non-destructive Sprint 1 smoke check against a seeded local development stack.

Run from backend/: ``python -m scripts.smoke_sprint1``. Creates one synthetic
order per run, then checks API replay and the persisted order/items. Never use
against a shared or production database.
"""

import json
import os
import urllib.request
from decimal import Decimal
from urllib.parse import urlparse
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.db import get_database_url, get_engine
from app.models import Order, OrderItem
from scripts.seed import RESTAURANT_ID, seed_id


def request(url: str, payload: dict | None = None, key: str | None = None) -> dict:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Idempotency-Key"] = key
        headers["Order-Receipt-Key"] = key
    with urllib.request.urlopen(
        urllib.request.Request(url, data=body, headers=headers), timeout=10
    ) as response:
        return json.load(response)


def main() -> None:
    base = os.getenv("SMOKE_API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    if urlparse(base).hostname not in {"127.0.0.1", "localhost"}:
        raise SystemExit("Smoke check only accepts a local API host.")
    if os.getenv("APP_ENV", "development") != "development":
        raise SystemExit("Smoke check requires APP_ENV=development.")
    database = make_url(get_database_url())
    if database.host not in {"db", "127.0.0.1", "localhost"} or not (
        database.database or ""
    ).endswith("_dev"):
        raise SystemExit("Smoke check requires a local database named *_dev.")

    restaurant = f"{base}/api/v1/restaurants/{RESTAURANT_ID}"
    menu = request(f"{restaurant}/menu")
    items = {item["id"]: item for item in menu["items"]}
    hummus_id = str(seed_id("menu:hummus"))
    chicken_id = str(seed_id("menu:chicken"))
    assert menu["restaurant_id"] == str(RESTAURANT_ID)
    assert items[hummus_id]["available"] and items[chicken_id]["available"]

    payload = {
        "channel": "dine_in",
        "table_label": "T12",
        "lines": [
            {"menu_item_id": hummus_id, "quantity": 1},
            {"menu_item_id": chicken_id, "quantity": 1, "notes": "No onions"},
        ],
    }
    key = str(uuid4())
    created = request(f"{restaurant}/orders", payload, key)
    replay = request(f"{restaurant}/orders", payload, key)
    fetched = request(f"{restaurant}/orders/{created['id']}", key=key)
    assert replay["id"] == fetched["id"] == created["id"]
    assert created["display_number"] and len(created["lines"]) == 2
    assert created["total"] == {"amount": "23.00", "currency": "USD"}
    assert {line["status"] for line in created["lines"]} == {"queued"}

    with Session(get_engine()) as session:
        order = session.scalar(select(Order).where(Order.id == UUID(created["id"])))
        assert order is not None and str(order.idempotency_key) == key
        lines = session.scalars(select(OrderItem).where(OrderItem.order_id == order.id)).all()
        assert len(lines) == 2
        assert sum(line.unit_price * line.quantity for line in lines) == Decimal("23.00")
        assert any(line.notes == "No onions" for line in lines)
        assert all(line.station_id is not None for line in lines)

    print(f"PASS: menu -> order #{created['display_number']} -> API replay -> database rows")
    print(f"Synthetic order ID: {created['id']}")


if __name__ == "__main__":
    main()
