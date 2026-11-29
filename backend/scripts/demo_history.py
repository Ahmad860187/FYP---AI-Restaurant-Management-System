"""Load SCRUM-155 synthetic history: python -m scripts.demo_history --migrate --seed 42.

Only empty/recognized SCRUM-153 *_demo / *_test databases. No external/model calls,
live-order replay or stock reset. See docs/collaboration/SYNTHETIC_HISTORY.md.
"""

import argparse
import getpass
import json
import os
from collections import Counter
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from alembic.config import Config
from sqlalchemy import Engine, insert, inspect, or_, select, text
from sqlalchemy.orm import Session

from alembic import command
from app import models as db
from app.bills import convert
from app.db import get_engine
from app.recipes import change_ingredient_cost, recipe_cost
from scripts.demo_setup import (
    INGREDIENTS,
    _check_existing,
    demo_id,
    setup_in_session,
    validate_target,
)
from scripts.history_plan import (
    BOWL,
    BOWL_PRICE,
    NEW_COST,
    OLD_COST,
    RATE,
    History,
    canonical,
    checksum,
    history_id,
)
from scripts.seed import MENU, RESTAURANT_ID, seed_id

R = RESTAURANT_ID
MANIFEST = history_id("manifest")
OWNER = demo_id("user:owner")
_LOCAL = text("SELECT CAST(:stamp AS timestamp) AT TIME ZONE :zone")


def local(session: Session, day: date, hour: int, minute: int = 0):
    if hour < db.BUSINESS_DAY_ROLLOVER_HOURS:
        day += timedelta(days=1)
    return session.scalar(
        _LOCAL, {"stamp": f"{day} {hour:02d}:{minute:02d}:00", "zone": db.DEFAULT_TIMEZONE}
    )


def preflight(engine: Engine) -> bool:
    """Read-only refusal before migrations or demo setup can write anything."""
    validate_target(engine)
    tables = set(inspect(engine).get_table_names())
    if not tables:
        return False
    if "restaurants" not in tables:
        raise ValueError("Unrecognized database; use a fresh dedicated demo database.")
    with Session(engine) as session:
        existing = _check_existing(session, allow_plain_seed=True)
        if existing:
            restaurant = session.get(db.Restaurant, R)
            if (restaurant.name, restaurant.menu_currency, restaurant.timezone) != (
                "Demo Restaurant (synthetic)",
                "USD",
                db.DEFAULT_TIMEZONE,
            ):
                raise ValueError(
                    "Demo restaurant configuration changed; use a fresh demo database."
                )
        return existing


def _fixture(session: Session, spec: History) -> None:
    at = local(session, spec.start, 4)
    session.add(
        db.MenuItem(
            id=history_id("bowl"),
            restaurant_id=R,
            category_id=seed_id("category:Mains"),
            station_id=seed_id("station:grill"),
            name="Synthetic history chicken bowl",
            description="Synthetic SCRUM-155 evaluation dish; chicken and rice.",
            is_available=True,
            sort_order=100,
            created_at=at,
            updated_at=at,
        )
    )
    session.flush()
    session.add(
        db.MenuItemPrice(
            id=history_id("bowl-price"),
            restaurant_id=R,
            menu_item_id=history_id("bowl"),
            currency="USD",
            amount=BOWL_PRICE,
            valid_from=at,
            created_at=at,
        )
    )
    for key, name, unit, cost in [
        ("chicken", "Synthetic history chicken", "g", OLD_COST),
        ("rice", "Synthetic history rice", "piece", Decimal("0.20")),
    ]:
        session.add(
            db.Ingredient(
                id=history_id(key),
                restaurant_id=R,
                name=name,
                base_unit=unit,
                unit_cost=cost,
                currency="USD",
                allergens=[],
                created_at=at,
                updated_at=at,
            )
        )
    session.add(
        db.Recipe(
            id=history_id("recipe"),
            restaurant_id=R,
            menu_item_id=history_id("bowl"),
            name="Synthetic history chicken bowl",
            yield_quantity=Decimal(1),
            yield_unit="piece",
            is_complete=True,
            created_at=at,
            updated_at=at,
        )
    )
    session.flush()
    for key, quantity, unit in [("chicken", Decimal(250), "g"), ("rice", Decimal(1), "piece")]:
        session.add(
            db.RecipeComponent(
                id=history_id("component:" + key),
                restaurant_id=R,
                recipe_id=history_id("recipe"),
                ingredient_id=history_id(key),
                quantity=quantity,
                unit=unit,
                yield_percent=Decimal(100),
                created_at=at,
            )
        )
    session.flush()
    if recipe_cost(session, R, history_id("recipe")).batch_cost != Decimal("5.20"):
        raise ValueError("Synthetic recipe does not match the planned starting cost.")
    changed = change_ingredient_cost(session, R, history_id("chicken"), NEW_COST, changed_by=OWNER)
    if changed.change is None or recipe_cost(
        session, R, history_id("recipe")
    ).batch_cost != Decimal("7.20"):
        raise ValueError("Synthetic price rise does not match the planned final cost.")
    changed.change.changed_at = local(session, spec.price_day, 10)
    session.get(db.Ingredient, history_id("chicken")).updated_at = changed.change.changed_at
    session.add(
        db.ExchangeRate(
            id=history_id("rate"),
            restaurant_id=R,
            lbp_per_usd=RATE,
            valid_from=at,
            valid_to=local(session, spec.end + timedelta(days=1), 4),
            created_at=at,
        )
    )
    session.add(
        db.MenuItemUnavailability(
            id=history_id("sold-out"),
            restaurant_id=R,
            menu_item_id=history_id("bowl"),
            reason="sold_out",
            note="Synthetic planted peak-time sell-out",
            started_by=OWNER,
            ended_by=OWNER,
            started_at=local(session, spec.sold_out_day, 20),
            ended_at=local(session, spec.sold_out_day, 22),
        )
    )
    session.flush()


def _facts(session: Session, spec: History) -> dict:
    """Bulk insert ordered rows; completed archive facts never enter live kitchen queues."""
    orders, items, events, discounts, payments = [], [], [], [], []
    per_day = Counter()
    timestamps = {}
    for fact in spec.orders():
        key, day, hour = fact["key"], fact["day"], fact["hour"]
        # PostgreSQL owns timezone/DST arithmetic, as in app.order_numbers.
        stamp_key = day, hour
        if stamp_key not in timestamps:
            timestamps[stamp_key] = local(session, day, hour)
        at = timestamps[stamp_key] + timedelta(minutes=fact["minute"])
        order_id = spec.id("order:" + key)
        orders.append(
            dict(
                id=order_id,
                restaurant_id=R,
                idempotency_key=spec.id("order-key:" + key),
                request_hash=checksum({"synthetic": True, "fact": fact}),
                channel=fact["channel"],
                table_label=fact["table"] if fact["channel"] == "dine_in" else None,
                business_date=day,
                display_number=fact["number"],
                currency="USD",
                created_at=at,
            )
        )
        per_day[day] += 1
        gross, served_at = Decimal(0), at
        for position, (dish, quantity) in enumerate(fact["lines"]):
            bowl = dish == BOWL
            menu = MENU["chicken"] if bowl else MENU[dish]
            dish_id = history_id("bowl") if bowl else seed_id("menu:" + dish)
            price = BOWL_PRICE if bowl else Decimal(menu.price)
            line_id = spec.id(f"line:{key}:{position}")
            slow = (
                menu.station == "grill"
                and day >= spec.price_day
                and day.weekday() >= 5
                and hour in (20, 21)
            )
            queued, minutes, service = spec.timing(key, position, menu.station, slow=slow)
            times = [
                at,
                at + timedelta(minutes=queued),
                at + timedelta(minutes=queued + minutes),
                at + timedelta(minutes=queued + minutes + service),
            ]
            served_at = max(served_at, times[-1])
            items.append(
                dict(
                    id=line_id,
                    restaurant_id=R,
                    order_id=order_id,
                    menu_item_id=dish_id,
                    station_id=seed_id("station:" + menu.station),
                    item_name="Synthetic history chicken bowl" if bowl else menu.name,
                    quantity=quantity,
                    unit_price=price,
                    currency="USD",
                    allergens=list(menu.allergens) if not bowl else [],
                    allergen_requirements=[],
                    status="served",
                    status_changed_at=times[-1],
                    created_at=at,
                )
            )
            for previous, current, changed_at in zip(
                [None, "queued", "preparing", "ready"],
                ["queued", "preparing", "ready", "served"],
                times,
                strict=True,
            ):
                events.append(
                    dict(
                        restaurant_id=R,
                        order_item_id=line_id,
                        from_status=previous,
                        to_status=current,
                        changed_at=changed_at,
                    )
                )
            gross += price * quantity
        percent = fact["discount_percent"]
        off = (gross * Decimal(percent) / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if off:
            label = "Manager goodwill" if percent == 60 else "Regular guest"
            discounts.append(
                dict(
                    id=spec.id("discount:" + key),
                    restaurant_id=R,
                    order_id=order_id,
                    reason_id=seed_id("discount-reason:" + label),
                    reason_label=label,
                    kind="percent",
                    percent=Decimal(percent),
                    amount=off,
                    currency="USD",
                    applied_by=OWNER,
                    idempotency_key=spec.id("discount-key:" + key),
                    request_hash=checksum({"order": order_id, "percent": percent}),
                    created_at=served_at,
                )
            )
        net = gross - off
        currency = fact["currency"]
        payments.append(
            dict(
                id=spec.id("payment:" + key),
                restaurant_id=R,
                order_id=order_id,
                order_currency="USD",
                method=fact["method"],
                currency=currency,
                tendered=convert(net, "USD", currency, RATE),
                tip=Decimal(0),
                exchange_rate=RATE if currency == "LBP" else None,
                applied=net,
                change_given=Decimal(0),
                recorded_by=OWNER,
                idempotency_key=spec.id("payment-key:" + key),
                request_hash=checksum({"order": order_id, "net": net, "currency": currency}),
                created_at=served_at + timedelta(minutes=2),
            )
        )
    session.execute(
        insert(db.OrderNumberCounter),
        [
            dict(restaurant_id=R, business_date=day, last_number=count)
            for day, count in per_day.items()
        ],
    )
    for model, rows in [
        (db.Order, orders),
        (db.OrderItem, items),
        (db.OrderItemStatusEvent, events),
        (db.OrderDiscount, discounts),
        (db.Payment, payments),
    ]:
        # Core inserts preserve explicit NULLs and batch the initial status
        # events too; ORM bulk insertion would split each NULL/from-status group.
        for start in range(0, len(rows), 1000):
            session.execute(insert(model.__table__).values(rows[start : start + 1000]))
        # Fresh tables otherwise retain empty-table estimates until autovacuum,
        # which can make immediate station/evidence joins take minutes.
        session.execute(text(f'ANALYZE "{model.__tablename__}"'))
    return {
        "days": len(per_day),
        "orders": len(orders),
        "lines": len(items),
        "status_events": len(events),
        "discounts": len(discounts),
        "payments": len(payments),
    }


def fingerprint(session: Session, spec: History) -> str:
    orders = select(db.Order.id).where(
        db.Order.restaurant_id == R, db.Order.business_date.between(spec.start, spec.end)
    )
    lines = select(db.OrderItem.id).where(
        db.OrderItem.restaurant_id == R, db.OrderItem.order_id.in_(orders)
    )
    sources = [
        (db.Order, db.Order.id.in_(orders)),
        (db.OrderItem, db.OrderItem.id.in_(lines)),
        (db.OrderItemStatusEvent, db.OrderItemStatusEvent.order_item_id.in_(lines)),
        (db.OrderDiscount, db.OrderDiscount.order_id.in_(orders)),
        (db.Payment, db.Payment.order_id.in_(orders)),
        (db.OrderNumberCounter, db.OrderNumberCounter.business_date.between(spec.start, spec.end)),
        (db.MenuItemUnavailability, db.MenuItemUnavailability.id == history_id("sold-out")),
        (
            db.IngredientCostChange,
            (db.IngredientCostChange.changed_at >= local(session, spec.start, 4))
            & (
                db.IngredientCostChange.changed_at < local(session, spec.end + timedelta(days=1), 4)
            ),
        ),
        (db.MenuItemPrice, db.MenuItemPrice.id == history_id("bowl-price")),
        (db.ExchangeRate, db.ExchangeRate.id == history_id("rate")),
    ]
    facts = {}
    for model, criterion in sources:
        # Live catalog edits and closing an old menu price do not rewrite archived sales.
        columns = [
            column
            for column in model.__table__.columns
            if column.identity is None
            and not (model is db.MenuItemPrice and column.name == "valid_to")
        ]
        rows = session.execute(
            select(*columns).where(model.restaurant_id == R, criterion)
        ).mappings()
        values = []
        for row in rows:
            value = dict(row)
            # Rows created before supplier invoices have no source line. Preserve their digest.
            if model is db.IngredientCostChange and value.get("invoice_line_id") is None:
                value.pop("invoice_line_id", None)
            values.append(canonical(value))
        facts[model.__tablename__] = sorted(values)
    return checksum(facts)


def _setup_rises(session: Session, spec: History) -> list[dict]:
    """Recognize the two baseline setup events; refuse any other overlapping cost history."""
    start, end = local(session, spec.start, 4), local(session, spec.end + timedelta(days=1), 4)
    known = set()
    report = []
    for key, multiplier in [("chicken", Decimal("1.20")), ("bread", Decimal("1.02"))]:
        change = session.scalar(
            select(db.IngredientCostChange)
            .where(
                db.IngredientCostChange.restaurant_id == R,
                db.IngredientCostChange.ingredient_id == demo_id(key),
            )
            .order_by(db.IngredientCostChange.id)
            .limit(1)
        )
        old = Decimal(INGREDIENTS[key][2])
        if change and (change.old_unit_cost, change.new_unit_cost, change.changed_by) == (
            old,
            old * multiplier,
            OWNER,
        ):
            known.add(change.id)
            report.append(
                dict(
                    ingredient_id=demo_id(key),
                    ingredient=INGREDIENTS[key][0],
                    old_unit_cost_usd=change.old_unit_cost,
                    new_unit_cost_usd=change.new_unit_cost,
                    rise_percent=(multiplier - 1) * 100,
                    changed_at=change.changed_at,
                    in_period=start <= change.changed_at < end,
                )
            )
    overlapping = session.scalar(
        select(db.IngredientCostChange.id)
        .where(
            db.IngredientCostChange.restaurant_id == R,
            db.IngredientCostChange.changed_at >= start,
            db.IngredientCostChange.changed_at < end,
            db.IngredientCostChange.id.not_in(known),
        )
        .limit(1)
    )
    if overlapping is not None:
        raise ValueError(
            "Requested history overlaps existing ingredient cost changes; "
            "use a fresh demo database."
        )
    return report


def _reserve_rate_window(session: Session, spec: History) -> None:
    """Keep seed rate lookups unambiguous before, during and after the archive."""
    start, end = local(session, spec.start, 4), local(session, spec.end + timedelta(days=1), 4)
    rates = list(
        session.scalars(
            select(db.ExchangeRate).where(
                db.ExchangeRate.restaurant_id == R,
                db.ExchangeRate.valid_from < end,
                or_(db.ExchangeRate.valid_to.is_(None), db.ExchangeRate.valid_to > start),
            )
        )
    )
    for rate in rates:
        if rate.id != seed_id("exchange-rate:initial") or rate.valid_from >= start:
            raise ValueError(
                "Requested history overlaps existing exchange rates; use a fresh demo database."
            )
        old_end = rate.valid_to
        rate.valid_to = start
        session.flush()  # Close an open rate before inserting its current continuation.
        if old_end is None or old_end > end:
            session.add(
                db.ExchangeRate(
                    id=history_id("rate:resume"),
                    restaurant_id=R,
                    lbp_per_usd=rate.lbp_per_usd,
                    set_by=rate.set_by,
                    valid_from=end,
                    valid_to=old_end,
                    created_at=end,
                )
            )
    session.flush()


def generate(
    engine: Engine, *, seed: int = 42, end: date | None = None, password: str | None = None
) -> dict:
    existing = preflight(engine)
    # Validate inputs/future dates before creating even the baseline demo records.
    with Session(engine) as session:
        today = session.scalar(
            text("SELECT ((now() AT TIME ZONE :zone) - interval '4 hours')::date"),
            {"zone": db.DEFAULT_TIMEZONE},
        )
        manifest = session.get(db.StaffAudit, MANIFEST) if existing else None
        previous = json.loads(manifest.detail) if manifest else None
    spec = History(
        seed,
        end or (date.fromisoformat(previous["end"]) if previous else today - timedelta(days=1)),
    )
    if spec.end >= today:
        raise ValueError("History must end before the current restaurant business day.")
    if not existing and password is None:
        raise ValueError("Provide DEMO_PASSWORD for the initial demo-only accounts.")
    with Session(engine) as session, session.begin():
        session.execute(text("SELECT pg_advisory_xact_lock(153, 1)"))
        existing = _check_existing(session, allow_plain_seed=True)
        manifest = session.get(db.StaffAudit, MANIFEST)
        if manifest:
            saved = json.loads(manifest.detail)
            if any(saved[key] != value for key, value in spec.parameters().items()):
                raise ValueError(
                    "History parameters differ; use a fresh demo database for another seed/date."
                )
            if saved["sha256"] != fingerprint(session, spec):
                raise ValueError(
                    "Stored history changed; existing records were preserved. "
                    "Use a fresh demo database."
                )
            return {**saved, "created": False}
        if session.scalar(
            select(db.Order.id)
            .where(
                db.Order.restaurant_id == R, db.Order.business_date.between(spec.start, spec.end)
            )
            .limit(1)
        ) or session.get(db.MenuItem, history_id("bowl")):
            raise ValueError(
                "Requested history overlaps existing records; use a fresh demo database."
            )
        setup_rises = _setup_rises(session, spec)
        if not existing:
            setup_in_session(
                session,
                password,
                allow_plain_seed=True,
                cost_change_at=local(session, spec.start - timedelta(days=1), 12),
            )
            setup_rises = _setup_rises(session, spec)
        _reserve_rate_window(session, spec)
        _fixture(session, spec)
        counts = _facts(session, spec)
        session.flush()
        report = json.loads(
            canonical(
                {
                    "synthetic": True,
                    "restaurant_id": R,
                    **spec.parameters(),
                    "timezone": db.DEFAULT_TIMEZONE,
                    "counts": counts,
                    "planted_events": spec.events(),
                    "setup_price_rises": setup_rises,
                    "sha256": fingerprint(session, spec),
                    "scope": (
                        "Synthetic archived sales/kitchen/payment facts; "
                        "current stock is preserved. "
                        "No real-model quality result."
                    ),
                }
            )
        )
        session.add(
            db.StaffAudit(
                id=MANIFEST,
                restaurant_id=R,
                actor_id=OWNER,
                action="demo.history",
                outcome="allowed",
                detail=canonical(report),
                created_at=local(session, spec.end + timedelta(days=1), 4),
            )
        )
    return {**report, "created": True}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--migrate", action="store_true", help="Apply this checkout's migrations first."
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--end-date",
        type=date.fromisoformat,
        help="Last completed business date; pinned on first run.",
    )
    args = parser.parse_args(argv)
    engine = get_engine()
    try:
        existing = preflight(engine)
        # Input checks also precede any migrations.
        History(args.seed, args.end_date or date(2000, 4, 1))
        if args.end_date:
            with Session(engine) as session:
                today = session.scalar(
                    text("SELECT ((now() AT TIME ZONE :zone) - interval '4 hours')::date"),
                    {"zone": db.DEFAULT_TIMEZONE},
                )
            if args.end_date >= today:
                raise ValueError("History must end before the current restaurant business day.")
        if args.migrate:
            backend = Path(__file__).resolve().parents[1]
            config = Config(str(backend / "alembic.ini"))
            config.set_main_option("script_location", str(backend / "alembic"))
            config.attributes["database_url"] = engine.url.render_as_string(hide_password=False)
            command.upgrade(config, "head")
        password = (
            None
            if existing
            else (
                os.getenv("DEMO_PASSWORD")
                or getpass.getpass("Demo-only password (12-128 characters): ")
            )
        )
        print(
            json.dumps(
                generate(engine, seed=args.seed, end=args.end_date, password=password), indent=2
            )
        )
        return 0
    except ValueError as error:
        print(str(error))
        return 2
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
