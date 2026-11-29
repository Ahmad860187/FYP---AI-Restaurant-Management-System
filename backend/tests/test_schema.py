"""SCRUM-128: migrations, schema constraints and seed data against real PostgreSQL.

Negative tests assert the *specific* constraint that fired, so a test cannot pass
because some unrelated column was missing.
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import (
    Connection,
    create_engine,
    delete,
    func,
    insert,
    inspect,
    select,
    text,
    update,
)
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from alembic import command
from app.db import check_connection
from app.models import (
    Base,
    DiscountReason,
    ExchangeRate,
    KitchenStation,
    MenuCategory,
    MenuCategoryTranslation,
    MenuItem,
    MenuItemPrice,
    MenuItemTranslation,
    Order,
    OrderItem,
    OrderItemStatusEvent,
    OrderNumberCounter,
    Restaurant,
    StaffRole,
)
from app.order_numbers import RestaurantNotFoundError, allocate_display_number
from app.permissions import PREP_TIME_MANAGE
from scripts import seed as seed_module
from tests.conftest import alembic_config, reset_test_schema

EXPECTED_TABLES = {
    "restaurants",
    "kitchen_stations",
    "menu_categories",
    "menu_items",
    "menu_item_prices",
    "menu_category_translations",
    "menu_item_translations",
    "menu_item_unavailability",
    "order_number_counters",
    "orders",
    "order_items",
    "order_item_status_events",
    "order_item_modifiers",
    "ingredients",
    "ingredient_cost_changes",
    "recipes",
    "recipe_components",
    "modifiers",
    "modifier_effects",
    "stock_movements",
    "stock_processed_order_lines",
    "discount_reasons",
    "order_discounts",
    "exchange_rates",
    "payments",
    "ai_questions",
}
R = seed_module.RESTAURANT_ID
sid = seed_module.seed_id
VALID_HASH = "a" * 64


# --- migrations -------------------------------------------------------------------------


def test_migrations_have_a_single_head():
    # Parallel PRs each branching from an older revision leave two heads, and
    # `alembic upgrade head` then fails. Chain new migrations after the current head.
    heads = ScriptDirectory.from_config(alembic_config("")).get_heads()
    assert len(heads) == 1, f"several migration heads: {sorted(heads)}"


def test_application_connects_to_configured_database(migrated_engine):
    assert check_connection(migrated_engine)


def test_migrations_create_schema_from_empty_database_and_reverse(database_url):
    config = alembic_config(database_url)
    engine = create_engine(database_url)
    try:
        reset_test_schema(engine)
        command.upgrade(config, "head")
        command.downgrade(config, "base")
        assert EXPECTED_TABLES.isdisjoint(inspect(engine).get_table_names())

        command.upgrade(config, "head")
        assert EXPECTED_TABLES <= set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_prep_time_migration_grants_only_the_default_head_chef_role(database_url):
    config = alembic_config(database_url)
    chef_grants = ["kitchen.read", "kitchen.update", "menu.recipes.manage"]
    customized_grants = [*chef_grants, "reports.read"]
    engine = create_engine(database_url)
    try:
        reset_test_schema(engine)
        command.upgrade(config, "0035")
        with Session(engine) as session, session.begin():
            restaurants = [Restaurant(name=name) for name in ("Default", "Customized")]
            session.add_all(restaurants)
            session.flush()
            for restaurant, grants in zip(
                restaurants, (chef_grants, customized_grants), strict=True
            ):
                session.add(
                    StaffRole(restaurant_id=restaurant.id, name="Head Chef", permissions=grants)
                )

        def read_grants():
            with Session(engine) as session:
                return dict(
                    session.execute(
                        select(Restaurant.name, StaffRole.permissions).join(StaffRole)
                    ).all()
                )

        expected = {"Default": [*chef_grants, PREP_TIME_MANAGE], "Customized": customized_grants}
        command.upgrade(config, "0038")
        assert read_grants() == expected
        command.downgrade(config, "0035")
        assert read_grants() == {"Default": chef_grants, "Customized": customized_grants}
        command.upgrade(config, "0038")
        assert read_grants() == expected
    finally:
        try:
            reset_test_schema(engine)
            command.upgrade(config, "head")
        finally:
            engine.dispose()


def test_models_match_migrations(connection: Connection):
    context = MigrationContext.configure(connection)
    assert compare_metadata(context, Base.metadata) == []


# --- fixtures and helpers ---------------------------------------------------------------


@pytest.fixture
def session(connection: Connection):
    with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
        yield session


@pytest.fixture
def seeded(session: Session) -> Session:
    seed_module.seed(session)
    session.flush()
    return session


def _rejected_by(connection: Connection, statement) -> tuple[str | None, str | None]:
    """Run a statement expected to fail; return (sqlstate, constraint or column name)."""

    savepoint = connection.begin_nested()
    with pytest.raises(DBAPIError) as caught:
        connection.execute(statement)
    savepoint.rollback()
    diag = caught.value.orig.diag
    return diag.sqlstate, diag.constraint_name or diag.column_name


def _order_row(**overrides) -> dict:
    row = {
        "restaurant_id": R,
        "idempotency_key": uuid.uuid4(),
        "request_hash": VALID_HASH,
        "channel": "dine_in",
        "table_label": "T7",
        "business_date": date(2030, 1, 1),
        "display_number": 1,
        "currency": "USD",
    }
    return row | overrides


def _order_item_row(**overrides) -> dict:
    row = {
        "restaurant_id": R,
        "order_id": sid("order:sample-1"),
        "menu_item_id": sid("menu:hummus"),
        "station_id": sid("station:cold"),
        "item_name": "Hummus & warm pita",
        "quantity": 1,
        "unit_price": Decimal("6.50"),
        "currency": "USD",
    }
    return row | overrides


def _second_restaurant(connection: Connection) -> dict[str, uuid.UUID]:
    """Another restaurant with its own station and category."""

    ids = {"r": uuid.uuid4(), "station": uuid.uuid4(), "category": uuid.uuid4()}
    connection.execute(insert(Restaurant).values(id=ids["r"], name="Other (synthetic)"))
    connection.execute(
        insert(KitchenStation).values(id=ids["station"], restaurant_id=ids["r"], name="Grill")
    )
    connection.execute(
        insert(MenuCategory).values(id=ids["category"], restaurant_id=ids["r"], name="Mains")
    )
    return ids


# --- seed -------------------------------------------------------------------------------


def _counts(session: Session) -> dict[str, int]:
    models = [
        Restaurant,
        MenuCategory,
        MenuItem,
        MenuItemPrice,
        MenuCategoryTranslation,
        MenuItemTranslation,
        OrderNumberCounter,
        Order,
        OrderItem,
        OrderItemStatusEvent,
        DiscountReason,
        ExchangeRate,
    ]
    return {m.__tablename__: session.scalar(select(func.count()).select_from(m)) for m in models}


def test_seed_loads_sample_data_and_is_idempotent(seeded: Session):
    first = _counts(seeded)
    assert first == {
        "restaurants": 1,
        "menu_categories": len(seed_module.CATEGORIES),
        "menu_items": len(seed_module.MENU),
        "menu_item_prices": len(seed_module.MENU),
        "menu_category_translations": sum(
            len(names) for names in seed_module.CATEGORY_TRANSLATIONS.values()
        ),
        "menu_item_translations": sum(
            len(texts) for texts in seed_module.ITEM_TRANSLATIONS.values()
        ),
        "order_number_counters": 1,
        "orders": 1,
        "order_items": len(seed_module.SAMPLE_LINES),
        "order_item_status_events": sum(len(s) for *_, s in seed_module.SAMPLE_LINES),
        "discount_reasons": len(seed_module.DISCOUNT_REASONS),
        "exchange_rates": 1,
    }

    seed_module.seed(seeded)
    seeded.flush()
    assert _counts(seeded) == first
    # Re-running must not consume another display number.
    assert seeded.scalar(select(OrderNumberCounter.last_number)) == 1


def test_seeded_restaurant_and_menu_follow_the_contract(seeded: Session):
    restaurant = seeded.get(Restaurant, R)
    assert (restaurant.menu_currency, restaurant.timezone) == ("USD", "Asia/Beirut")

    chicken = seeded.get(MenuItem, sid("menu:chicken"))
    cake = seeded.get(MenuItem, sid("menu:cake"))
    assert seeded.get(MenuCategory, chicken.category_id).name == "Mains"
    assert cake.allergens == ["Pistachio", "Milk", "Egg", "Wheat"] and not cake.is_available
    drinks = seeded.scalars(
        select(MenuItem.name)
        .where(MenuItem.category_id == sid("category:Drinks"))
        .order_by(MenuItem.sort_order)
    ).all()
    assert drinks == ["Mint lemonade", "Iced oat latte"]


def test_seeded_order_has_table_number_note_and_allergen_snapshot(seeded: Session):
    order = seeded.get(Order, sid("order:sample-1"))
    assert (order.channel, order.table_label, order.display_number) == ("dine_in", "T12", 1)
    assert len(order.request_hash) == 64

    lines = {
        line.item_name: line
        for line in seeded.scalars(select(OrderItem).where(OrderItem.order_id == order.id))
    }
    assert lines["Lemon herb chicken"].notes == "No onions"
    assert lines["Hummus & warm pita"].allergens == ["Sesame", "Wheat"]
    assert lines["Hummus & warm pita"].unit_price == Decimal("6.50")


def test_allergen_snapshot_is_independent_of_later_menu_edits(seeded: Session, connection):
    connection.execute(
        update(MenuItem).where(MenuItem.id == sid("menu:hummus")).values(allergens=["Sesame"])
    )
    snapshot = connection.scalar(
        select(OrderItem.allergens).where(OrderItem.id == sid("order:sample-1:item:hummus"))
    )
    assert snapshot == ["Sesame", "Wheat"]


# --- menu translations (SCRUM-116) -----------------------------------------------------


def _translation_row(**overrides) -> dict:
    row = {
        "restaurant_id": R,
        "menu_item_id": sid("menu:cake"),
        "language": "fr",
        "name": "Nuage à la pistache",
    }
    return row | overrides


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"language": "de"}, ("23514", "ck_menu_item_translations_language_supported")),
        ({"name": "   "}, ("23514", "ck_menu_item_translations_name_not_blank")),
        ({"description": " "}, ("23514", "ck_menu_item_translations_description_not_blank")),
        (
            {"menu_item_id": sid("menu:hummus"), "language": "ar"},
            ("23505", "pk_menu_item_translations"),
        ),
    ],
)
def test_menu_item_translation_constraints(seeded: Session, connection, overrides, expected):
    statement = insert(MenuItemTranslation).values(_translation_row(**overrides))
    assert _rejected_by(connection, statement) == expected


def test_translations_cannot_point_into_another_restaurant(seeded: Session, connection):
    other = _second_restaurant(connection)
    item = insert(MenuItemTranslation).values(_translation_row(restaurant_id=other["r"]))
    assert _rejected_by(connection, item) == (
        "23503",
        "fk_menu_item_translations_restaurant_id_menu_items",
    )
    category = insert(MenuCategoryTranslation).values(
        restaurant_id=other["r"], category_id=sid("category:Mains"), language="fr", name="Plats"
    )
    assert _rejected_by(connection, category) == (
        "23503",
        "fk_menu_category_translations_restaurant_id_menu_categories",
    )


def test_deleting_a_dish_deletes_its_translations(seeded: Session, connection):
    fattoush = sid("menu:fattoush")
    connection.execute(delete(MenuItemPrice).where(MenuItemPrice.menu_item_id == fattoush))
    connection.execute(delete(MenuItem).where(MenuItem.id == fattoush))
    remaining = connection.scalar(
        select(func.count())
        .select_from(MenuItemTranslation)
        .where(MenuItemTranslation.menu_item_id == fattoush)
    )
    assert remaining == 0


# --- tenant isolation -------------------------------------------------------------------


def test_menu_item_cannot_use_another_restaurants_station(seeded: Session, connection):
    other = _second_restaurant(connection)
    statement = insert(MenuItem).values(
        restaurant_id=other["r"],
        category_id=other["category"],
        station_id=sid("station:grill"),
        name="Leak",
    )
    assert _rejected_by(connection, statement) == (
        "23503",
        "fk_menu_items_restaurant_id_kitchen_stations",
    )


def test_menu_item_cannot_use_another_restaurants_category(seeded: Session, connection):
    other = _second_restaurant(connection)
    statement = insert(MenuItem).values(
        restaurant_id=other["r"],
        category_id=sid("category:Mains"),
        station_id=other["station"],
        name="Leak",
    )
    assert _rejected_by(connection, statement) == (
        "23503",
        "fk_menu_items_restaurant_id_menu_categories",
    )


def test_order_item_cannot_reference_another_restaurants_menu_item(seeded: Session, connection):
    other = _second_restaurant(connection)
    order_id = uuid.uuid4()
    connection.execute(insert(Order).values(_order_row(id=order_id, restaurant_id=other["r"])))
    statement = insert(OrderItem).values(
        _order_item_row(restaurant_id=other["r"], order_id=order_id, station_id=other["station"])
    )
    assert _rejected_by(connection, statement) == (
        "23503",
        "fk_order_items_restaurant_id_menu_items",
    )


# --- orders -----------------------------------------------------------------------------


def test_valid_dine_in_and_takeaway_orders_are_accepted(seeded: Session, connection):
    connection.execute(insert(Order).values(_order_row()))
    connection.execute(
        insert(Order).values(_order_row(channel="takeaway", table_label=None, display_number=2))
    )


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"table_label": None}, "ck_orders_table_label_matches_channel"),
        ({"table_label": "   "}, "ck_orders_table_label_matches_channel"),
        ({"channel": "takeaway"}, "ck_orders_table_label_matches_channel"),
        ({"channel": "delivery"}, "ck_orders_channel_known"),
        ({"currency": "LBP"}, "fk_orders_restaurant_id_restaurants"),
        ({"currency": "EUR"}, "ck_orders_currency_supported"),
        ({"idempotency_key": None}, "idempotency_key"),
        ({"request_hash": None}, "request_hash"),
        ({"request_hash": "abc"}, "ck_orders_request_hash_sha256_hex"),
        ({"request_hash": "A" * 64}, "ck_orders_request_hash_sha256_hex"),
        ({"display_number": 0}, "ck_orders_display_number_positive"),
        (
            {"idempotency_key": sid("order:sample-1:idempotency")},
            "uq_orders_restaurant_id_idempotency_key",
        ),
    ],
    ids=[
        "dine-in-without-table",
        "dine-in-blank-table",
        "takeaway-with-table",
        "unknown-channel",
        "not-the-menu-currency",
        "unsupported-currency",
        "missing-idempotency-key",
        "missing-request-hash",
        "short-request-hash",
        "uppercase-request-hash",
        "display-number-zero",
        "reused-idempotency-key",
    ],
)
def test_order_constraints(seeded: Session, connection, overrides, expected):
    _, name = _rejected_by(connection, insert(Order).values(_order_row(**overrides)))
    assert name == expected


def test_display_number_is_unique_per_restaurant_and_business_day(seeded: Session, connection):
    connection.execute(insert(Order).values(_order_row()))
    assert _rejected_by(connection, insert(Order).values(_order_row()))[1] == (
        "uq_orders_restaurant_id_business_date_display_number"
    )
    # The same number on another business day is fine.
    connection.execute(insert(Order).values(_order_row(business_date=date(2030, 1, 2))))


def test_orders_cannot_be_hard_deleted(seeded: Session, connection):
    statement = delete(Order).where(Order.id == sid("order:sample-1"))
    # 23001 = restrict_violation (ON DELETE RESTRICT).
    assert _rejected_by(connection, statement) == ("23001", "fk_order_items_restaurant_id_orders")


def test_restaurant_cannot_switch_currency_once_it_has_orders(seeded: Session, connection):
    statement = update(Restaurant).where(Restaurant.id == R).values(menu_currency="LBP")
    assert _rejected_by(connection, statement) == ("23503", "fk_orders_restaurant_id_restaurants")


# --- order items ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"quantity": 0}, "ck_order_items_quantity_range"),
        ({"quantity": 100}, "ck_order_items_quantity_range"),
        ({"notes": ""}, "ck_order_items_notes_length"),
        ({"allergens": ["Milk", None]}, "ck_order_items_allergens_no_nulls"),
        (
            {"allergen_requirements": ["Sesame", None]},
            "ck_order_items_allergen_requirements_no_nulls",
        ),
        (
            {"allergen_requirements": [f"Allergen {n}" for n in range(15)]},
            "ck_order_items_allergen_requirements_count",
        ),
        ({"unit_price": Decimal("-0.01")}, "ck_order_items_unit_price_not_negative"),
        ({"currency": "EUR"}, "ck_order_items_currency_supported"),
        ({"currency": "LBP"}, "fk_order_items_restaurant_id_orders"),
        ({"status": "cancelled"}, "ck_order_items_status_known"),
    ],
    ids=[
        "zero-quantity",
        "quantity-over-99",
        "empty-note",
        "null-allergen",
        "null-allergen-requirement",
        "over-14-allergen-requirements",
        "negative-price",
        "unsupported-currency",
        "currency-differs-from-order",
        "cancelled-not-in-contract",
    ],
)
def test_order_item_constraints(seeded: Session, connection, overrides, expected):
    _, name = _rejected_by(connection, insert(OrderItem).values(_order_item_row(**overrides)))
    assert name == expected


def test_allergen_requirement_limits_in_the_database_match_the_api(connection):
    from app.schemas.orders import MAX_ALLERGEN_LABEL_LENGTH, MAX_ALLERGEN_REQUIREMENTS

    check = connection.scalar(
        text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname = 'ck_order_items_allergen_requirements_count'"
        )
    )
    assert check == f"CHECK ((cardinality(allergen_requirements) <= {MAX_ALLERGEN_REQUIREMENTS}))"
    length = connection.scalar(
        text(
            "SELECT atttypmod - 4 FROM pg_attribute "
            "WHERE attrelid = 'order_items'::regclass AND attname = 'allergen_requirements'"
        )
    )
    assert length == MAX_ALLERGEN_LABEL_LENGTH


def test_order_item_note_longer_than_140_characters_is_rejected(seeded: Session, connection):
    statement = insert(OrderItem).values(_order_item_row(notes="x" * 141))
    assert _rejected_by(connection, statement)[0] == "22001"  # string_data_right_truncation
    connection.execute(insert(OrderItem).values(_order_item_row(notes="x" * 140)))


def test_status_events_follow_contract_statuses(seeded: Session, connection):
    item = sid("order:sample-1:item:hummus")
    same = insert(OrderItemStatusEvent).values(
        restaurant_id=R, order_item_id=item, from_status="ready", to_status="ready"
    )
    cancelled = insert(OrderItemStatusEvent).values(
        restaurant_id=R, order_item_id=item, from_status="preparing", to_status="cancelled"
    )
    assert _rejected_by(connection, same)[1] == "ck_order_item_status_events_status_changes"
    assert _rejected_by(connection, cancelled)[1] == "ck_order_item_status_events_to_status_known"


# --- prices -----------------------------------------------------------------------------


def test_seeded_money_is_exact_decimal(seeded: Session):
    price = seeded.scalar(
        select(MenuItemPrice.amount).where(MenuItemPrice.menu_item_id == sid("menu:chicken"))
    )
    assert price == Decimal("16.50") and isinstance(price, Decimal)


def test_only_one_current_price_per_item_and_currency(seeded: Session, connection):
    new_price = {"restaurant_id": R, "menu_item_id": sid("menu:hummus"), "currency": "USD"}
    statement = insert(MenuItemPrice).values(new_price | {"amount": Decimal("7.00")})
    assert _rejected_by(connection, statement)[1] == "uq_menu_item_prices_current"

    # Closing the current price allows a new one: that is how history is kept.
    switch_at = datetime(2030, 1, 1, tzinfo=UTC)
    connection.execute(
        update(MenuItemPrice)
        .where(MenuItemPrice.menu_item_id == sid("menu:hummus"), MenuItemPrice.valid_to.is_(None))
        .values(valid_to=switch_at)
    )
    connection.execute(
        insert(MenuItemPrice).values(
            new_price | {"amount": Decimal("7.00"), "valid_from": switch_at}
        )
    )


# --- display numbers --------------------------------------------------------------------


@pytest.fixture
def utc_restaurant(session: Session) -> uuid.UUID:
    restaurant_id = uuid.uuid4()
    session.execute(
        insert(Restaurant).values(id=restaurant_id, name="UTC (synthetic)", timezone="UTC")
    )
    return restaurant_id


def test_display_numbers_count_up_within_a_business_day(session: Session, utc_restaurant):
    at = datetime(2030, 5, 1, 12, 0, tzinfo=UTC)
    assert allocate_display_number(session, utc_restaurant, at) == (date(2030, 5, 1), 1)
    assert allocate_display_number(session, utc_restaurant, at) == (date(2030, 5, 1), 2)


def test_business_day_rolls_over_at_four_in_the_morning(session: Session, utc_restaurant):
    before = datetime(2030, 5, 2, 3, 59, tzinfo=UTC)
    after = datetime(2030, 5, 2, 4, 0, tzinfo=UTC)
    assert allocate_display_number(session, utc_restaurant, before) == (date(2030, 5, 1), 1)
    assert allocate_display_number(session, utc_restaurant, after) == (date(2030, 5, 2), 1)


def test_business_day_uses_the_restaurants_timezone(session: Session, utc_restaurant):
    session.execute(
        update(Restaurant).where(Restaurant.id == utc_restaurant).values(timezone="Asia/Tokyo")
    )
    # 20:00 UTC on 1 May is 05:00 on 2 May in Tokyo (UTC+9, no DST): already the next day.
    at = datetime(2030, 5, 1, 20, 0, tzinfo=UTC)
    assert allocate_display_number(session, utc_restaurant, at) == (date(2030, 5, 2), 1)


def test_display_number_needs_an_existing_restaurant_and_aware_time(session: Session):
    with pytest.raises(RestaurantNotFoundError):
        allocate_display_number(session, uuid.uuid4(), datetime(2030, 1, 1, tzinfo=UTC))
    with pytest.raises(ValueError):
        allocate_display_number(session, R, datetime(2030, 1, 1))
