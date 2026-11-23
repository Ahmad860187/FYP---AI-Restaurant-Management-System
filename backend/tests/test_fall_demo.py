"""SCRUM-153: fall demo fixtures must be consistent and safe to rerun."""
from decimal import Decimal

from sqlalchemy import Connection, func, select
from sqlalchemy.orm import Session

from app.models import Ingredient, Modifier, ModifierEffect, Recipe, RecipeComponent, StockMovement
from scripts import seed_fall_demo
from scripts.seed import RESTAURANT_ID, seed_id


def test_demo_seed_is_idempotent(connection: Connection):
    with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
        seed_fall_demo.seed_demo(session)
        session.flush()

        def snapshot():
            return {
                "ingredients": session.scalar(
                    select(func.count()).select_from(Ingredient).where(
                        Ingredient.restaurant_id == RESTAURANT_ID
                    )
                ),
                "recipe_components": session.scalar(
                    select(func.count()).select_from(RecipeComponent).where(
                        RecipeComponent.restaurant_id == RESTAURANT_ID
                    )
                ),
                "modifiers": session.scalar(
                    select(func.count()).select_from(Modifier).where(
                        Modifier.restaurant_id == RESTAURANT_ID
                    )
                ),
                "stock_movements": session.scalar(
                    select(func.count()).select_from(StockMovement).where(
                        StockMovement.restaurant_id == RESTAURANT_ID
                    )
                ),
            }

        first = snapshot()
        seed_fall_demo.seed_demo(session)
        session.flush()
        assert snapshot() == first
        assert first == {
            "ingredients": 3,
            "recipe_components": 2,
            "modifiers": 2,
            "stock_movements": 3,
        }


def test_demo_recipe_modifiers_and_opening_stock(connection: Connection):
    with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
        seed_fall_demo.seed_demo(session)
        session.flush()
        recipe = session.get(Recipe, seed_id(seed_fall_demo.RECIPE_KEY))
        assert recipe is not None
        assert recipe.menu_item_id == seed_id("menu:chicken")
        assert recipe.is_complete
        effects = list(
            session.scalars(
                select(ModifierEffect).where(ModifierEffect.restaurant_id == RESTAURANT_ID)
            )
        )
        assert len(effects) == 2
        assert {e.action for e in effects} == {"add", "remove"}
        assert next(e.quantity for e in effects if e.action == "add") == Decimal("50")
        for key, (_, _, _, _, opening) in seed_fall_demo.INGREDIENTS.items():
            ingredient_id = seed_id(f"demo:ingredient:{key}")
            assert session.get(Ingredient, ingredient_id) is not None
            total = session.scalar(
                select(func.sum(StockMovement.quantity)).where(
                    StockMovement.restaurant_id == RESTAURANT_ID,
                    StockMovement.ingredient_id == ingredient_id,
                )
            )
            assert total == Decimal(opening)
