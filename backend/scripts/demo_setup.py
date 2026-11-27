"""Operator-only synthetic rehearsal setup: python -m scripts.demo_setup.

Never runs on application startup. Only dedicated *_demo / *_test databases are
accepted. A rerun preserves recorded orders, stock and passwords; reset by using
a new empty demo database, not by deleting a running restaurant's data.
"""

import argparse
import getpass
import json
import os
import subprocess
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from alembic.config import Config
from sqlalchemy import Engine, inspect, select, text
from sqlalchemy.orm import Session

from alembic import command
from app import models as db
from app.db import get_engine
from app.insights import metrics
from app.modifiers import add_modifier_effect
from app.permissions import DEFAULT_ROLES
from app.recipes import add_component, change_ingredient_cost, mark_recipe_complete
from app.schemas.insights import Period, SalesSummaryQuery
from app.staff_auth import HASHER
from app.stock import record_stock_change
from scripts.seed import (
    CATEGORIES,
    DISCOUNT_REASONS,
    MENU,
    SAMPLE_LINES,
    SAMPLE_ORDER_ID,
    STATIONS,
    seed,
    seed_id,
)
from scripts.seed import RESTAURANT_ID as R

ACCOUNTS = {
    "owner": None,
    "manager": "Manager",
    "waiter": "Waiter",
    "cashier": "Cashier",
    "kitchen": "Kitchen",
}
INGREDIENTS = {
    "chicken": ("Demo chicken", "g", "0.012000", [], "10000"),
    "bread": ("Demo flatbread", "piece", "0.300000", ["Wheat"], "100"),
    "tahini": ("Demo tahini", "g", "0.015000", ["Sesame"], "2000"),
    "halloumi": ("Demo halloumi", "g", "0.020000", ["Milk"], "2000"),
}


def demo_id(key: str):
    return seed_id("demo153:" + key)


def validate_target(engine: Engine) -> None:
    if not (engine.url.database or "").endswith(("_demo", "_test")):
        raise ValueError("Use a dedicated database whose name ends in _demo (or _test).")
    if os.getenv("APP_ENV", "development").strip().lower() in ("production", "prod"):
        raise ValueError("Demo setup is disabled in production.")


def _plain_seed(session: Session) -> bool:
    """Recognize only the original userless seed, never an operational database."""
    restaurant = session.get(db.Restaurant, R)
    if (restaurant.name, restaurant.menu_currency, restaurant.timezone) != (
        "Demo Restaurant (synthetic)",
        "USD",
        db.DEFAULT_TIMEZONE,
    ):
        return False
    allowed = {
        "restaurants",
        "kitchen_stations",
        "menu_categories",
        "menu_items",
        "menu_item_prices",
        "menu_category_translations",
        "menu_item_translations",
        "menu_item_unavailability",
        "orders",
        "order_items",
        "order_item_status_events",
        "order_number_counters",
        "discount_reasons",
        "exchange_rates",
    }
    for name, table in db.Base.metadata.tables.items():
        if name not in allowed and session.scalar(select(table.c[0]).limit(1)) is not None:
            return False
    expected_ids = [
        (db.MenuItem, {seed_id("menu:" + key) for key in MENU}),
        (db.KitchenStation, {seed_id("station:" + key) for key in STATIONS}),
        (db.MenuCategory, {seed_id("category:" + key) for key in CATEGORIES}),
        (db.DiscountReason, {seed_id("discount-reason:" + key) for key in DISCOUNT_REASONS}),
        (db.Order, {SAMPLE_ORDER_ID}),
        (db.OrderItem, {seed_id(f"order:sample-1:item:{key}") for key, *_ in SAMPLE_LINES}),
        (db.MenuItemPrice, {seed_id(f"price:{key}:USD") for key in MENU}),
        (db.ExchangeRate, {seed_id("exchange-rate:initial")}),
    ]
    return all(set(session.scalars(select(model.id))) == ids for model, ids in expected_ids)


def _check_existing(session: Session, *, allow_plain_seed: bool = False) -> bool:
    restaurants = set(session.scalars(select(db.Restaurant.id)))
    users = {row.login: row.id for row in session.scalars(select(db.StaffUser))}
    expected = {f"demo.{name}": demo_id("user:" + name) for name in ACCOUNTS}
    if not restaurants and not users:
        return False
    if allow_plain_seed and restaurants == {R} and not users and _plain_seed(session):
        return False  # The history command may finish setup after the original seed.
    if restaurants != {R} or users != expected:
        raise ValueError("Database is not an empty or recognized SCRUM-153 demo; nothing changed.")
    members = list(session.scalars(select(db.StaffMember)))
    expected_members = {demo_id("member:" + name) for name in ACCOUNTS}
    if {m.id for m in members} != expected_members or any(m.restaurant_id != R for m in members):
        raise ValueError("Demo memberships changed; use a fresh demo database to reset.")
    return True


def _kitchen(session: Session, *, cost_change_at: datetime | None = None) -> None:
    for key, (name, unit, cost, allergens, quantity) in INGREDIENTS.items():
        session.add(
            db.Ingredient(
                id=demo_id(key),
                restaurant_id=R,
                name=name,
                base_unit=unit,
                unit_cost=Decimal(cost),
                currency="USD",
                allergens=allergens,
            )
        )
        session.flush()
        record_stock_change(session, R, demo_id(key), Decimal(quantity), kind="delivery")
    sauce, plate = demo_id("sauce"), demo_id("plate")
    for key, name, quantity, unit, dish in [
        ("sauce", "Demo tahini sauce", "500", "g", None),
        ("plate", "Demo chicken plate", "1", "piece", seed_id("menu:chicken")),
    ]:
        session.add(
            db.Recipe(
                id=demo_id(key),
                restaurant_id=R,
                menu_item_id=dish,
                name=name,
                yield_quantity=Decimal(quantity),
                yield_unit=unit,
            )
        )
    session.flush()
    add_component(
        session, R, sauce, ingredient_id=demo_id("tahini"), quantity=Decimal(100), unit="g"
    )
    for key, quantity, unit in [("chicken", 250, "g"), ("bread", 1, "piece")]:
        add_component(
            session, R, plate, ingredient_id=demo_id(key), quantity=Decimal(quantity), unit=unit
        )
    add_component(session, R, plate, sub_recipe_id=sauce, quantity=Decimal(40), unit="g")
    mark_recipe_complete(session, R, sauce)
    mark_recipe_complete(session, R, plate)
    for key, name, action, ingredient, sub, quantity, unit in [
        ("no_bread", "No bread", "remove", "bread", None, None, None),
        ("no_sauce", "No sauce", "remove", None, sauce, None, None),
        ("extra_halloumi", "Extra halloumi", "add", "halloumi", None, Decimal(50), "g"),
    ]:
        modifier = db.Modifier(
            id=demo_id(key), restaurant_id=R, menu_item_id=seed_id("menu:chicken"), name=name
        )
        session.add(modifier)
        session.flush()
        add_modifier_effect(
            session,
            R,
            modifier.id,
            action=action,
            ingredient_id=demo_id(ingredient) if ingredient else None,
            sub_recipe_id=sub,
            quantity=quantity,
            unit=unit,
        )
    # Synthetic history belongs to the brief's previous completed business day.
    # The shared resolver keeps the 04:00 restaurant-time boundary consistent.
    _, _, scope = metrics.resolve_scope(
        session, R, SalesSummaryQuery(metric="sales_summary", period=Period(preset="yesterday"))
    )
    recorded_at = cost_change_at or scope.starts_at + (scope.ends_at - scope.starts_at) / 2
    for key, multiplier in [("chicken", Decimal("1.20")), ("bread", Decimal("1.02"))]:
        changed = change_ingredient_cost(
            session,
            R,
            demo_id(key),
            Decimal(INGREDIENTS[key][2]) * multiplier,
            changed_by=demo_id("user:owner"),
        )
        assert changed.change is not None
        # Date the newly seeded event inside this setup transaction only.
        changed.change.changed_at = recorded_at


def setup_in_session(
    session: Session,
    password: str,
    *,
    allow_plain_seed: bool = False,
    cost_change_at: datetime | None = None,
) -> bool:
    """Join an operator's transaction; setup and archive either commit together or not at all."""
    if not 12 <= len(password) <= 128:
        raise ValueError("Provide a demo-only password of 12-128 characters.")
    # Serialize setup, including the empty-database check and initial stock.
    session.execute(text("SELECT pg_advisory_xact_lock(153, 1)"))
    existing = _check_existing(session, allow_plain_seed=allow_plain_seed)
    if not existing:
        seed(session)
        for name, permissions in DEFAULT_ROLES.items():
            session.add(
                db.StaffRole(
                    id=demo_id("role:" + name),
                    restaurant_id=R,
                    name=name,
                    permissions=sorted(permissions),
                )
            )
        session.flush()
        for name, role in ACCOUNTS.items():
            user_id = demo_id("user:" + name)
            session.add(
                db.StaffUser(id=user_id, login="demo." + name, password_hash=HASHER.hash(password))
            )
            session.flush()
            session.add(
                db.StaffMember(
                    id=demo_id("member:" + name),
                    restaurant_id=R,
                    user_id=user_id,
                    is_owner=role is None,
                    role_id=demo_id("role:" + role) if role else None,
                )
            )
        _kitchen(session, cost_change_at=cost_change_at)
        session.add(
            db.StaffAudit(
                restaurant_id=R,
                actor_id=demo_id("user:owner"),
                action="demo.setup",
                outcome="allowed",
            )
        )
    return existing


def setup(engine: Engine, password: str, *, allow_plain_seed: bool = False) -> dict:
    validate_target(engine)
    if not 12 <= len(password) <= 128:
        raise ValueError("Provide a demo-only password of 12–128 characters.")
    with Session(engine) as session, session.begin():
        existing = setup_in_session(session, password, allow_plain_seed=allow_plain_seed)
    return {
        "synthetic": True,
        "restaurant_id": str(R),
        "created": not existing,
        "passwords": "Created demo-only passwords."
        if not existing
        else "Existing passwords preserved; the supplied password was ignored.",
        "accounts": ["demo." + name for name in ACCOUNTS],
        "table_labels": ["T1", "T2", "T12"],
        "guest_paths": ["/#/table/T1", "/#/table/T2", "/#/table/T12"],
        "reset": "Use a new empty *_demo database. Reruns preserve existing state.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--migrate", action="store_true", help="Apply this checkout's Alembic migrations first."
    )
    args = parser.parse_args()
    engine = get_engine()
    try:
        validate_target(engine)
        password = os.getenv("DEMO_PASSWORD") or getpass.getpass(
            "Demo-only password (12–128 characters): "
        )
        # Refuse populated unrelated databases before even applying migrations.
        if inspect(engine).has_table("restaurants"):
            with Session(engine) as session:
                _check_existing(session)
        if args.migrate:
            backend = Path(__file__).resolve().parents[1]
            config = Config(str(backend / "alembic.ini"))
            config.set_main_option("script_location", str(backend / "alembic"))
            config.attributes["database_url"] = engine.url.render_as_string(hide_password=False)
            command.upgrade(config, "head")
        report = setup(engine, password)
        revision = os.getenv("DEMO_SOURCE_REVISION", "")
        if not revision:
            try:
                result = subprocess.run(
                    ["git", "rev-parse", "HEAD"],
                    cwd=Path(__file__).parent,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                revision = result.stdout.strip() if result.returncode == 0 else "unknown"
            except OSError:
                revision = "unknown"
        report["source_revision"] = revision
        print(json.dumps(report, indent=2))
    except ValueError as error:
        parser.exit(2, str(error) + "\n")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
