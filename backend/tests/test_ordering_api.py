"""Production HTTP adapters against migrated PostgreSQL, not a browser E2E suite."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import models as db
from app import order_numbers, ordering
from app.db import get_session
from app.main import app
from app.routers.orders import authorize_order
from app.staff_auth import require
from scripts.seed import MENU, RESTAURANT_ID, SAMPLE_ORDER_ID, run, seed_id

R = RESTAURANT_ID
BASE = f"/api/v1/restaurants/{R}"


@pytest.fixture
def api(migrated_engine):
    # The shared fixture checks the database name ends in _test before resetting.
    with migrated_engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE order_item_status_events, order_items, orders, order_number_counters, "
                "menu_item_prices, menu_items, menu_categories, kitchen_stations, restaurants "
                "RESTART IDENTITY CASCADE"
            )
        )
    run(migrated_engine)

    def sessions():
        with Session(migrated_engine, expire_on_commit=False) as session:
            yield session

    access_dependencies = [require("kitchen.read"), require("kitchen.update"), authorize_order]
    for dependency in access_dependencies:
        app.dependency_overrides[dependency] = lambda: None
    app.dependency_overrides[get_session] = sessions
    try:
        with TestClient(app) as client:
            yield client, migrated_engine
    finally:
        app.dependency_overrides.pop(get_session, None)
        for dependency in access_dependencies:
            app.dependency_overrides.pop(dependency, None)


def body(*keys, channel="takeaway"):
    result = {
        "channel": channel,
        "lines": [{"menu_item_id": str(seed_id(f"menu:{key}")), "quantity": 1} for key in keys],
    }
    if channel == "dine_in":
        result["table_label"] = "T12"
    return result


def post(client, payload=None, key=None, restaurant=R):
    return client.post(
        f"/api/v1/restaurants/{restaurant}/orders",
        json=payload or body("hummus"),
        headers={"Idempotency-Key": str(key or uuid4())},
    )


def counts(engine):
    with Session(engine) as session:
        return [
            session.scalar(select(func.count()).select_from(model))
            for model in (
                db.Order,
                db.OrderItem,
                db.OrderItemStatusEvent,
            )
        ] + [session.scalar(select(func.sum(db.OrderNumberCounter.last_number)))]


def test_seeded_menu_orders_categories_items_availability_prices_allergens(api):
    client, _ = api
    response = client.get(f"{BASE}/menu")
    assert response.status_code == 200
    menu = response.json()
    assert menu["restaurant_id"] == str(R)
    assert menu["currency"] == "USD"
    assert [c["name"] for c in menu["categories"]] == [
        "Mezze",
        "Mains",
        "Sides",
        "Drinks",
        "Dessert",
    ]
    assert [item["name"] for item in menu["items"]] == [item.name for item in MENU.values()]
    for received, expected in zip(menu["items"], MENU.values(), strict=True):
        assert received["price"] == {"amount": expected.price, "currency": "USD"}
        assert received["allergens"] == list(expected.allergens)
        assert received["available"] is expected.available


def test_menu_carries_translations_and_leaves_gaps_to_the_original_text(api):
    client, _ = api
    menu = client.get(f"{BASE}/menu").json()
    categories = {c["name"]: c["translations"] for c in menu["categories"]}
    assert categories["Drinks"] == {"ar": {"name": "مشروبات"}, "fr": {"name": "Boissons"}}
    items = {item["name"]: item["translations"] for item in menu["items"]}
    assert items["Hummus & warm pita"]["fr"] == {
        "name": "Houmous et pita chaude",
        "description": "Pois chiches onctueux, tahini, huile d’olive",
    }
    # Name only: the frontend shows the original description (US-049 AC2).
    assert items["Iced oat latte"] == {
        "ar": {"name": "لاتيه مثلج بحليب الشوفان", "description": None}
    }
    assert items["Pistachio cloud"] == {}


def test_create_persists_separate_lines_prices_station_snapshots_and_history(api):
    client, engine = api
    payload = body("hummus", "chicken", "hummus", channel="dine_in")
    payload["lines"][0].update(quantity=2, notes="no onions")
    payload["lines"][2]["notes"] = "extra onions"
    response = post(client, payload)
    assert response.status_code == 201
    order = response.json()
    assert order["total"] == {"amount": "36.00", "currency": "USD"}
    assert [line["notes"] for line in order["lines"]] == ["no onions", None, "extra onions"]
    assert len({line["id"] for line in order["lines"]}) == 3
    assert all(line["status"] == "queued" for line in order["lines"])
    assert client.get(f"{BASE}/orders/{order['id']}").json() == order
    with Session(engine) as session:
        saved = session.scalar(select(db.Order).where(db.Order.id == UUID(order["id"])))
        assert len(saved.request_hash) == 64
        for item in session.scalars(select(db.OrderItem).where(db.OrderItem.order_id == saved.id)):
            assert isinstance(item.unit_price, Decimal)
            menu_item = session.get(db.MenuItem, item.menu_item_id)
            assert item.item_name == menu_item.name
            assert item.station_id == menu_item.station_id
            assert item.allergens == menu_item.allergens
            events = session.scalars(
                select(db.OrderItemStatusEvent).where(
                    db.OrderItemStatusEvent.order_item_id == item.id,
                )
            ).all()
            assert [(e.from_status, e.to_status) for e in events] == [(None, "queued")]


def test_snapshots_survive_menu_price_name_station_and_allergen_edits(api):
    client, engine = api
    order = post(client).json()
    with Session(engine) as session, session.begin():
        item = session.get(db.MenuItem, seed_id("menu:hummus"))
        item.name, item.allergens = "Changed", ["New label"]
        item.station_id = seed_id("station:grill")
        price = session.scalar(
            select(db.MenuItemPrice).where(
                db.MenuItemPrice.menu_item_id == item.id,
                db.MenuItemPrice.valid_to.is_(None),
            )
        )
        price.valid_to = datetime.now(UTC) + timedelta(seconds=1)
        session.flush()
        session.add(
            db.MenuItemPrice(
                restaurant_id=R, menu_item_id=item.id, currency="USD", amount=Decimal("99.00")
            )
        )
    assert client.get(f"{BASE}/orders/{order['id']}").json() == order
    queue = client.get(f"{BASE}/stations/{seed_id('station:cold')}/queue").json()
    ticket = next(t for t in queue["tickets"] if t["order_id"] == order["id"])
    assert ticket["lines"][0]["name"] == MENU["hummus"].name
    assert ticket["lines"][0]["allergens"] == list(MENU["hummus"].allergens)


def test_all_invalid_lines_return_422_without_consuming_key_or_number(api):
    client, engine = api
    key = uuid4()
    payload = body("hummus", "cake", "missing", "cake")
    before = counts(engine)
    response = post(client, payload, key)
    assert response.status_code == 422
    assert [d["code"] for d in response.json()["details"]] == [
        "menu_item_unavailable",
        "menu_item_not_found",
        "menu_item_unavailable",
    ]
    assert [d["location"] for d in response.json()["details"]] == [
        ["body", "lines", i, "menu_item_id"] for i in (1, 2, 3)
    ]
    assert counts(engine) == before
    assert post(client, body("hummus"), key).status_code == 201


def test_current_menu_currency_price_required_and_decimal_math(api):
    client, engine = api
    with Session(engine) as session, session.begin():
        price = session.scalar(
            select(db.MenuItemPrice).where(
                db.MenuItemPrice.menu_item_id == seed_id("menu:hummus"),
            )
        )
        price.valid_to = datetime.now(UTC) + timedelta(seconds=1)
        session.add(
            db.MenuItemPrice(
                restaurant_id=R,
                menu_item_id=price.menu_item_id,
                currency="LBP",
                amount=Decimal("999.00"),
            )
        )
    assert post(client).json()["code"] == "menu_item_unavailable"
    assert str(seed_id("menu:hummus")) not in {
        i["id"] for i in client.get(f"{BASE}/menu").json()["items"]
    }
    with Session(engine) as session, session.begin():
        session.add(
            db.MenuItemPrice(
                restaurant_id=R,
                menu_item_id=seed_id("menu:hummus"),
                currency="USD",
                amount=Decimal("0.10"),
            )
        )
    payload = body("hummus")
    payload["lines"][0]["quantity"] = 3
    assert post(client, payload).json()["total"] == {"amount": "0.30", "currency": "USD"}


def test_normalized_retry_returns_same_current_order_and_different_body_conflicts(api):
    client, engine = api
    key = uuid4()
    payload = body("hummus")
    first = post(client, payload, key)
    assert first.status_code == 201
    order = first.json()
    line_id = order["lines"][0]["id"]
    assert (
        client.patch(f"{BASE}/order-lines/{line_id}", json={"status": "preparing"}).status_code
        == 200
    )
    payload["lines"][0]["notes"] = None  # omitted default and explicit null normalize equally
    payload["lines"][0]["menu_item_id"] = payload["lines"][0]["menu_item_id"].upper()
    replay = client.post(
        f"{BASE}/orders",
        content=json.dumps(payload, indent=3),
        headers={"Content-Type": "application/json", "Idempotency-Key": str(key)},
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == order["id"]
    assert replay.json()["lines"][0]["status"] == "preparing"
    payload["lines"][0]["quantity"] = 2
    assert post(client, payload, key).json()["code"] == "idempotency_key_reused"
    with Session(engine) as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(db.Order)
                .where(
                    db.Order.idempotency_key == key,
                )
            )
            == 1
        )


@pytest.mark.parametrize("different_body", [False, True])
def test_concurrent_retries_rollback_losing_transaction_and_display_number(
    api, monkeypatch, different_body
):
    client, engine = api
    barrier = Barrier(2)
    original = ordering._existing

    def synchronized(session, restaurant_id, key):
        existing = original(session, restaurant_id, key)
        if existing is None:
            barrier.wait(timeout=15)
        return existing

    monkeypatch.setattr(ordering, "_existing", synchronized)
    key = uuid4()
    payloads = [body("hummus"), body("chicken") if different_body else body("hummus")]
    before = counts(engine)
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(lambda p: post(client, p, key), payloads))
    assert sorted(r.status_code for r in results) == ([201, 409] if different_body else [200, 201])
    after = counts(engine)
    assert after == [before[0] + 1, before[1] + 1, before[2] + 1, before[3] + 1]
    if not different_body:
        assert results[0].json() == results[1].json()


def test_rollback_on_history_failure_leaves_no_order_items_events_or_number(api):
    client, engine = api
    before = counts(engine)

    def fail(*_):
        raise RuntimeError("synthetic history failure")

    event.listen(db.OrderItemStatusEvent, "before_insert", fail)
    try:
        with pytest.raises(RuntimeError, match="synthetic history failure"):
            post(client, body("hummus", "chicken"))
    finally:
        event.remove(db.OrderItemStatusEvent, "before_insert", fail)
    assert counts(engine) == before
    assert post(client).status_code == 201


def test_status_and_history_rollback_together(api):
    client, engine = api
    order = post(client).json()
    line_id = order["lines"][0]["id"]
    before = counts(engine)

    def fail(*_):
        raise RuntimeError("synthetic transition history failure")

    event.listen(db.OrderItemStatusEvent, "before_insert", fail)
    try:
        with pytest.raises(RuntimeError, match="synthetic transition history failure"):
            client.patch(f"{BASE}/order-lines/{line_id}", json={"status": "preparing"})
    finally:
        event.remove(db.OrderItemStatusEvent, "before_insert", fail)
    assert counts(engine) == before
    assert client.get(f"{BASE}/orders/{order['id']}").json()["lines"][0]["status"] == "queued"


@pytest.mark.parametrize("model", [db.MenuItem, db.MenuItemPrice])
def test_creation_holds_menu_and_price_shared_locks_until_commit(api, monkeypatch, model):
    client, engine = api
    allocate = order_numbers.allocate_display_number

    def check_lock(session, restaurant_id):
        with pytest.raises(DBAPIError) as failure:
            with Session(engine) as other, other.begin():
                other.execute(text("SET LOCAL lock_timeout = '100ms'"))
                if model is db.MenuItem:
                    other.execute(
                        db.MenuItem.__table__.update()
                        .where(
                            db.MenuItem.id == seed_id("menu:hummus"),
                        )
                        .values(is_available=False)
                    )
                else:
                    other.execute(
                        db.MenuItemPrice.__table__.update()
                        .where(
                            db.MenuItemPrice.menu_item_id == seed_id("menu:hummus"),
                        )
                        .values(valid_to=datetime.now(UTC) + timedelta(seconds=1))
                    )
        assert failure.value.orig.sqlstate == "55P03"  # lock_not_available
        return allocate(session, restaurant_id)

    monkeypatch.setattr(order_numbers, "allocate_display_number", check_lock)
    assert post(client).status_code == 201


def test_blank_dine_in_label_and_bad_lines_report_422_without_writes(api):
    client, engine = api
    payload = body("cake", "missing", channel="dine_in")
    payload["table_label"] = "   "
    before = counts(engine)
    result = post(client, payload)
    assert result.status_code == 422
    assert result.json()["code"] == "validation_error"
    assert [d["location"] for d in result.json()["details"]] == [
        ["body", "table_label"],
        ["body", "lines", 0, "menu_item_id"],
        ["body", "lines", 1, "menu_item_id"],
    ]
    assert counts(engine) == before


def test_numbering_uses_allocator_inside_transaction_and_local_0400_rollover(api, monkeypatch):
    client, engine = api
    times = iter(
        [
            datetime(2030, 6, 2, 0, 59, 59, tzinfo=UTC),
            datetime(2030, 6, 2, 1, 0, 0, tzinfo=UTC),
            datetime(2030, 6, 2, 1, 0, 1, tzinfo=UTC),
        ]
    )
    monkeypatch.setattr(order_numbers, "_db_now", lambda _: next(times))
    created = [post(client).json() for _ in range(3)]
    assert [o["display_number"] for o in created] == ["1", "1", "2"]
    with Session(engine) as session:
        assert [str(session.get(db.Order, UUID(o["id"])).business_date) for o in created] == [
            "2030-06-01",
            "2030-06-02",
            "2030-06-02",
        ]


def test_station_routes_queue_order_and_status_lifecycle_history(api):
    client, engine = api
    stations = client.get(f"{BASE}/stations")
    assert stations.status_code == 200
    assert len(stations.json()) == 5
    first = post(client, body("hummus", "chicken")).json()
    second = post(client, body("hummus")).json()
    path = f"{BASE}/stations/{seed_id('station:cold')}/queue"
    tickets = client.get(path).json()["tickets"]
    assert [t["order_id"] for t in tickets] == [str(SAMPLE_ORDER_ID), first["id"], second["id"]]
    assert [line["name"] for line in tickets[1]["lines"]] == [MENU["hummus"].name]
    line_id = first["lines"][0]["id"]
    update_path = f"{BASE}/order-lines/{line_id}"
    assert client.patch(update_path, json={"status": "ready"}).status_code == 409
    for status in ("preparing", "ready", "served"):
        changed = client.patch(update_path, json={"status": status})
        assert changed.status_code == 200
        assert client.patch(update_path, json={"status": status}).json() == changed.json()
    assert client.patch(update_path, json={"status": "preparing"}).status_code == 409
    assert first["id"] not in [t["order_id"] for t in client.get(path).json()["tickets"]]
    with Session(engine) as session:
        events = session.scalars(
            select(db.OrderItemStatusEvent)
            .where(
                db.OrderItemStatusEvent.order_item_id == UUID(line_id),
            )
            .order_by(db.OrderItemStatusEvent.id)
        ).all()
        assert [(e.from_status, e.to_status) for e in events] == [
            (None, "queued"),
            ("queued", "preparing"),
            ("preparing", "ready"),
            ("ready", "served"),
        ]


def test_allergen_requirements_reach_the_station_and_stay_until_served(api):
    client, engine = api
    payload = body("hummus", "hummus", channel="dine_in")
    payload["lines"][0]["allergen_requirements"] = [" Sesame ", "Peanuts", "sesame"]
    order = post(client, payload).json()
    assert [line["allergen_requirements"] for line in order["lines"]] == [
        ["Sesame", "Peanuts"],
        [],
    ]
    assert client.get(f"{BASE}/orders/{order['id']}").json() == order
    with Session(engine) as session:
        saved = session.get(db.OrderItem, UUID(order["lines"][0]["id"]))
        assert saved.allergen_requirements == ["Sesame", "Peanuts"]
        # The dish's own labels stay a separate snapshot.
        assert saved.allergens == list(MENU["hummus"].allergens)

    path = f"{BASE}/stations/{seed_id('station:cold')}/queue"
    line_id = order["lines"][0]["id"]

    def shown():
        for ticket in client.get(path).json()["tickets"]:
            for line in ticket["lines"]:
                if line["order_line_id"] == line_id:
                    return line["allergen_requirements"]
        return None

    assert shown() == ["Sesame", "Peanuts"]
    for status in ("preparing", "ready"):
        patch = client.patch(f"{BASE}/order-lines/{line_id}", json={"status": status})
        assert patch.status_code == 200
        assert shown() == ["Sesame", "Peanuts"]
    patch = client.patch(f"{BASE}/order-lines/{line_id}", json={"status": "served"})
    assert patch.status_code == 200
    assert shown() is None


def test_the_most_allergen_requirements_a_line_allows_are_saved_and_shown(api):
    client, _ = api
    from app.schemas.orders import MAX_ALLERGEN_LABEL_LENGTH, MAX_ALLERGEN_REQUIREMENTS

    stated = ["x" * MAX_ALLERGEN_LABEL_LENGTH] + [
        f"Allergen {n}" for n in range(MAX_ALLERGEN_REQUIREMENTS - 1)
    ]
    payload = body("hummus")
    payload["lines"][0]["allergen_requirements"] = stated
    response = post(client, payload)
    assert response.status_code == 201, response.text
    assert response.json()["lines"][0]["allergen_requirements"] == stated
    line_id = response.json()["lines"][0]["id"]
    queue = client.get(f"{BASE}/stations/{seed_id('station:cold')}/queue").json()
    shown = [
        line["allergen_requirements"]
        for ticket in queue["tickets"]
        for line in ticket["lines"]
        if line["order_line_id"] == line_id
    ]
    assert shown == [stated]


def test_allergen_requirements_are_part_of_the_idempotent_request(api):
    client, _ = api
    key = uuid4()
    payload = body("hummus")
    payload["lines"][0]["allergen_requirements"] = ["Sesame"]
    first = post(client, payload, key)
    assert first.status_code == 201
    payload["lines"][0]["allergen_requirements"] = ["  sesame", "Sesame "]
    assert post(client, payload, key).status_code == 409
    payload["lines"][0]["allergen_requirements"] = [" Sesame "]
    replay = post(client, payload, key)
    assert replay.status_code == 200
    assert replay.json() == first.json()
    payload["lines"][0]["allergen_requirements"] = []
    assert post(client, payload, key).json()["code"] == "idempotency_key_reused"


def test_concurrent_same_status_is_one_transition(api):
    client, engine = api
    order = post(client).json()
    line_id = order["lines"][0]["id"]

    def patch(_):
        return client.patch(f"{BASE}/order-lines/{line_id}", json={"status": "preparing"})

    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = list(workers.map(patch, range(2)))
    assert [r.status_code for r in responses] == [200, 200]
    assert responses[0].json() == responses[1].json()
    with Session(engine) as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(db.OrderItemStatusEvent)
                .where(
                    db.OrderItemStatusEvent.order_item_id == UUID(line_id),
                )
            )
            == 2
        )


def test_every_resource_is_scoped_and_idempotency_keys_are_per_restaurant(api):
    client, engine = api
    other, station, category, item = (uuid4() for _ in range(4))
    with Session(engine) as session, session.begin():
        session.add(db.Restaurant(id=other, name="Synthetic other restaurant"))
        session.flush()
        session.add(db.KitchenStation(id=station, restaurant_id=other, name="Other station"))
        session.add(db.MenuCategory(id=category, restaurant_id=other, name="Other category"))
        session.flush()
        session.add(
            db.MenuItem(
                id=item,
                restaurant_id=other,
                category_id=category,
                station_id=station,
                name="Other menu item",
            )
        )
        session.flush()
        session.add(
            db.MenuItemPrice(
                restaurant_id=other, menu_item_id=item, currency="USD", amount=Decimal("1.25")
            )
        )
    key = uuid4()
    own = post(client, key=key).json()
    own_line = own["lines"][0]["id"]
    other_base = f"/api/v1/restaurants/{other}"
    assert client.get(f"{other_base}/orders/{own['id']}").json()["code"] == "order_not_found"
    assert client.get(f"{BASE}/stations/{station}/queue").json()["code"] == "station_not_found"
    assert (
        client.patch(f"{other_base}/order-lines/{own_line}", json={"status": "preparing"}).json()[
            "code"
        ]
        == "order_line_not_found"
    )
    assert {i["id"] for i in client.get(f"{other_base}/menu").json()["items"]} == {str(item)}
    assert {s["id"] for s in client.get(f"{other_base}/stations").json()} == {str(station)}
    payload = {"channel": "takeaway", "lines": [{"menu_item_id": str(item), "quantity": 1}]}
    assert post(client, payload).json()["code"] == "menu_item_not_found"
    assert post(client, payload, key=key, restaurant=other).status_code == 201


@pytest.mark.parametrize(
    "operation", ["menu", "orders/missing", "stations", "queue", "patch", "post"]
)
def test_unknown_restaurant_returns_404(api, operation):
    client, _ = api
    base = f"/api/v1/restaurants/{uuid4()}"
    if operation == "post":
        response = post(client, restaurant=uuid4())
    elif operation == "patch":
        response = client.patch(f"{base}/order-lines/{uuid4()}", json={"status": "preparing"})
    else:
        suffix = f"stations/{uuid4()}/queue" if operation == "queue" else operation
        suffix = f"orders/{uuid4()}" if operation == "orders/missing" else suffix
        response = client.get(f"{base}/{suffix}")
    assert response.status_code == 404
    assert response.json()["code"] == "restaurant_not_found"
