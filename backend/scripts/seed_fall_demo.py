"""Additional, repeatable fall-demo fixtures for SCRUM-153.

Run only against the isolated restaurant_fall_demo database. This builds on the
regular synthetic seed; no account, password, or production data is created.
"""
import os
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db import get_engine
from app.models import (
    Ingredient,
    Modifier,
    ModifierEffect,
    Recipe,
    RecipeComponent,
    StockMovement,
)
from scripts.seed import RESTAURANT_ID, seed, seed_id

DEMO_DB = "restaurant_fall_demo"
# Ingredient key -> (display name, unit, cost per unit, allergens, opening stock).
INGREDIENTS = {
    "chicken": ("Chicken breast (demo)", "g", "0.012000", (), "5000"),
    "onion": ("Red onion (demo)", "g", "0.003000", (), "1000"),
    "halloumi": ("Halloumi (demo)", "g", "0.020000", ("Milk",), "800"),
}
RECIPE_KEY = "demo:recipe:chicken"
# Quantity consumed by one Lemon herb chicken dish.
COMPONENTS = (("chicken", "250"), ("onion", "50"))
MODIFIERS = {
    "no-onions": ("No onions", "remove", "onion", None),
    "extra-halloumi": ("Extra halloumi", "add", "halloumi", "50"),
}


def _insert_missing(session: Session, model: type, rows: list[dict]) -> None:
    if rows:
        session.execute(insert(model).values(rows).on_conflict_do_nothing())


def seed_demo(session: Session) -> None:
    """Idempotent fixtures; never reset existing orders, stock, or staff."""
    seed(session)
    _insert_missing(
        session,
        Ingredient,
        [
            {
                "id": seed_id(f"demo:ingredient:{key}"),
                "restaurant_id": RESTAURANT_ID,
                "name": name,
                "base_unit": unit,
                "unit_cost": Decimal(cost),
                "currency": "USD",
                "allergens": list(allergens),
            }
            for key, (name, unit, cost, allergens, _) in INGREDIENTS.items()
        ],
    )
    _insert_missing(
        session,
        Recipe,
        [
            {
                "id": seed_id(RECIPE_KEY),
                "restaurant_id": RESTAURANT_ID,
                "menu_item_id": seed_id("menu:chicken"),
                "name": "Lemon herb chicken (demo recipe)",
                "yield_quantity": Decimal(1),
                "yield_unit": "piece",
                "is_complete": True,
            }
        ],
    )
    _insert_missing(
        session,
        RecipeComponent,
        [
            {
                "id": seed_id(f"demo:component:{key}"),
                "restaurant_id": RESTAURANT_ID,
                "recipe_id": seed_id(RECIPE_KEY),
                "ingredient_id": seed_id(f"demo:ingredient:{key}"),
                "quantity": Decimal(quantity),
                "unit": "g",
                "sort_order": index,
            }
            for index, (key, quantity) in enumerate(COMPONENTS)
        ],
    )
    _insert_missing(
        session,
        Modifier,
        [
            {
                "id": seed_id(f"demo:modifier:{key}"),
                "restaurant_id": RESTAURANT_ID,
                "menu_item_id": seed_id("menu:chicken"),
                "name": name,
                "sort_order": index,
            }
            for index, (key, (name, _, _, _)) in enumerate(MODIFIERS.items())
        ],
    )
    _insert_missing(
        session,
        ModifierEffect,
        [
            {
                "id": seed_id(f"demo:modifier-effect:{key}"),
                "restaurant_id": RESTAURANT_ID,
                "modifier_id": seed_id(f"demo:modifier:{key}"),
                "action": action,
                "ingredient_id": seed_id(f"demo:ingredient:{ingredient}"),
                "quantity": Decimal(quantity) if quantity is not None else None,
                "unit": "g" if quantity is not None else None,
            }
            for key, (_, action, ingredient, quantity) in MODIFIERS.items()
        ],
    )
    # Stock movements use an identity PK, so we check for each opening delivery.
    # Rerunning must never increase stock or erase later consumption.
    for key, (_, _, _, _, stock) in INGREDIENTS.items():
        ingredient_id = seed_id(f"demo:ingredient:{key}")
        delivered = session.scalar(
            select(StockMovement.id).where(
                StockMovement.restaurant_id == RESTAURANT_ID,
                StockMovement.ingredient_id == ingredient_id,
                StockMovement.kind == "delivery",
            ).limit(1)
        )
        if delivered is None:
            session.add(
                StockMovement(
                    restaurant_id=RESTAURANT_ID,
                    ingredient_id=ingredient_id,
                    kind="delivery",
                    quantity=Decimal(stock),
                )
            )
    session.flush()


def main() -> None:
    engine = get_engine()
    if (
        engine.url.database != DEMO_DB
        or os.getenv("APP_ENV", "development") != "development"
        or os.getenv("DEMO_SEED_ACK") != "synthetic-only"
    ):
        raise SystemExit(
            "Refusing to seed: use the isolated restaurant_fall_demo database "
            "in development with DEMO_SEED_ACK=synthetic-only."
        )
    with Session(engine) as session, session.begin():
        seed_demo(session)
    print("Synthetic fall-demo fixtures seeded (no staff passwords).")


if __name__ == "__main__":
    main()
