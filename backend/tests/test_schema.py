"""SCRUM-128: migrations, schema constraints and seed data against real PostgreSQL."""

import uuid
from decimal import Decimal

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, create_engine, func, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from alembic import command
from app.db import check_connection
from app.models import (
    Base,
    MenuItem,
    MenuItemPrice,
    Order,
    OrderItem,
    OrderItemStatusEvent,
    Restaurant,
)
from scripts import seed as seed_module
from tests.conftest import alembic_config

EXPECTED_TABLES = {
    "restaurants",
    "kitchen_stations",
    "menu_items",
    "menu_item_prices",
    "orders",
    "order_items",
    "order_item_status_events",
}


def test_application_connects_to_configured_database(migrated_engine):
    assert check_connection(migrated_engine)


def test_migrations_create_schema_from_empty_database_and_reverse(database_url):
    config = alembic_config(database_url)
    engine = create_engine(database_url)
    try:
        command.downgrade(config, "base")
        assert EXPECTED_TABLES.isdisjoint(inspect(engine).get_table_names())

        command.upgrade(config, "head")
        assert EXPECTED_TABLES <= set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_models_match_migrations(connection: Connection):
    context = MigrationContext.configure(connection)
    assert compare_metadata(context, Base.metadata) == []


@pytest.fixture
def session(connection: Connection):
    with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
        yield session


@pytest.fixture
def seeded(session: Session) -> Session:
    seed_module.seed(session)
    session.flush()
    return session


def _counts(session: Session) -> dict[str, int]:
    models = [Restaurant, MenuItem, MenuItemPrice, Order, OrderItem, OrderItemStatusEvent]
    return {m.__tablename__: session.scalar(select(func.count()).select_from(m)) for m in models}


def test_seed_loads_sample_data_and_is_idempotent(seeded: Session):
    first = _counts(seeded)
    assert first == {
        "restaurants": 1,
        "menu_items": len(seed_module.MENU),
        "menu_item_prices": len(seed_module.MENU),
        "orders": 1,
        "order_items": len(seed_module.SAMPLE_ORDER),
        "order_item_status_events": sum(len(s) for _, _, s in seed_module.SAMPLE_ORDER),
    }

    seed_module.seed(seeded)
    seeded.flush()
    assert _counts(seeded) == first


def test_seeded_money_is_exact_decimal(seeded: Session):
    price = seeded.scalar(
        select(MenuItemPrice.amount).where(
            MenuItemPrice.menu_item_id == seed_module.seed_id("menu:chicken")
        )
    )
    assert price == Decimal("16.50") and isinstance(price, Decimal)


def _expect_rejected(connection: Connection, sql: str, params: dict | None = None) -> None:
    savepoint = connection.begin_nested()
    with pytest.raises(IntegrityError):
        connection.execute(text(sql), params or {})
    savepoint.rollback()


def _second_restaurant(connection: Connection) -> uuid.UUID:
    other = uuid.uuid4()
    connection.execute(
        text("INSERT INTO restaurants (id, name) VALUES (:id, 'Other (synthetic)')"), {"id": other}
    )
    return other


def test_menu_item_cannot_use_another_restaurants_station(seeded: Session, connection):
    other = _second_restaurant(connection)
    _expect_rejected(
        connection,
        "INSERT INTO menu_items (restaurant_id, station_id, name, category)"
        " VALUES (:r, :s, 'Leak', 'Mains')",
        {"r": other, "s": seed_module.seed_id("station:grill")},
    )


def test_order_item_cannot_reference_another_restaurants_menu_item(seeded: Session, connection):
    other = _second_restaurant(connection)
    station = uuid.uuid4()
    order = uuid.uuid4()
    connection.execute(
        text("INSERT INTO kitchen_stations (id, restaurant_id, name) VALUES (:id, :r, 'Grill')"),
        {"id": station, "r": other},
    )
    connection.execute(
        text("INSERT INTO orders (id, restaurant_id, currency) VALUES (:id, :r, 'USD')"),
        {"id": order, "r": other},
    )
    _expect_rejected(
        connection,
        "INSERT INTO order_items (restaurant_id, order_id, menu_item_id, station_id, item_name,"
        " quantity, unit_price, currency) VALUES (:r, :o, :m, :s, 'x', 1, 1.00, 'USD')",
        {"r": other, "o": order, "m": seed_module.seed_id("menu:hummus"), "s": station},
    )


def _order_item_sql(**overrides: str) -> str:
    values = {"quantity": "1", "unit_price": "1.00", "currency": "'USD'", "status": "'queued'"}
    values.update(overrides)
    return (
        "INSERT INTO order_items (restaurant_id, order_id, menu_item_id, station_id, item_name,"
        " quantity, unit_price, currency, status) VALUES (:r, :o, :m, :s, 'x', "
        f"{values['quantity']}, {values['unit_price']}, {values['currency']}, {values['status']})"
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"quantity": "0"},
        {"unit_price": "-0.01"},
        {"currency": "'EUR'"},
        {"currency": "'LBP'"},  # differs from the order's USD
        {"status": "'burnt'"},
    ],
    ids=["zero-quantity", "negative-price", "unsupported-currency", "currency-mismatch", "status"],
)
def test_order_item_constraints(seeded: Session, connection, overrides):
    params = {
        "r": seed_module.RESTAURANT_ID,
        "o": seed_module.seed_id("order:sample-1"),
        "m": seed_module.seed_id("menu:hummus"),
        "s": seed_module.seed_id("station:cold"),
    }
    _expect_rejected(connection, _order_item_sql(**overrides), params)


def test_duplicate_idempotency_key_is_rejected(seeded: Session, connection):
    _expect_rejected(
        connection,
        "INSERT INTO orders (restaurant_id, idempotency_key, currency) VALUES (:r, :k, 'USD')",
        {"r": seed_module.RESTAURANT_ID, "k": seed_module.seed_id("order:sample-1:idempotency")},
    )


def test_only_one_current_price_per_item_and_currency(seeded: Session, connection):
    params = {"r": seed_module.RESTAURANT_ID, "m": seed_module.seed_id("menu:hummus")}
    _expect_rejected(
        connection,
        "INSERT INTO menu_item_prices (restaurant_id, menu_item_id, currency, amount)"
        " VALUES (:r, :m, 'USD', 7.00)",
        params,
    )
    # Closing the current price allows a new one: that is how history is kept.
    connection.execute(
        text(
            "UPDATE menu_item_prices SET valid_to = now() + interval '1 second'"
            " WHERE menu_item_id = :m AND valid_to IS NULL"
        ),
        params,
    )
    connection.execute(
        text(
            "INSERT INTO menu_item_prices"
            " (restaurant_id, menu_item_id, currency, amount, valid_from)"
            " VALUES (:r, :m, 'USD', 7.00, now() + interval '1 second')"
        ),
        params,
    )


def test_status_event_must_change_status(seeded: Session, connection):
    _expect_rejected(
        connection,
        "INSERT INTO order_item_status_events (restaurant_id, order_item_id, from_status,"
        " to_status) VALUES (:r, :i, 'ready', 'ready')",
        {"r": seed_module.RESTAURANT_ID, "i": seed_module.seed_id("order:sample-1:item:hummus")},
    )
