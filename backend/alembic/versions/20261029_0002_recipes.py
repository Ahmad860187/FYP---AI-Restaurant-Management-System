"""Recipes (SCRUM-41): ingredients, recipes and sub-recipes, and recipe components.

Ingredients carry a cost per base unit (in the restaurant's menu currency) and
allergen labels. A recipe is a dish recipe (linked to one menu item) or a
sub-recipe; each component is an ingredient or a sub-recipe with a quantity,
unit and yield percent. Costs are computed by app/recipes.py, not stored.
Generated from app/models.py with autogenerate and reviewed by hand;
tests/test_schema.py checks they stay equal.

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-29 20:09:52.300421
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ingredients",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("base_unit", sa.String(length=10), nullable=False),
        sa.Column("unit_cost", sa.Numeric(precision=14, scale=6), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "allergens",
            postgresql.ARRAY(sa.String(length=50)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "base_unit IN ('g', 'ml', 'piece')", name=op.f("ck_ingredients_base_unit_known")
        ),
        sa.CheckConstraint("btrim(name) <> ''", name=op.f("ck_ingredients_name_not_blank")),
        sa.CheckConstraint(
            "currency IN ('USD', 'LBP')", name=op.f("ck_ingredients_currency_supported")
        ),
        sa.CheckConstraint(
            "array_position(allergens, NULL) IS NULL",
            name=op.f("ck_ingredients_allergens_no_nulls"),
        ),
        sa.CheckConstraint("unit_cost >= 0", name=op.f("ck_ingredients_unit_cost_not_negative")),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "currency"],
            ["restaurants.id", "restaurants.menu_currency"],
            name=op.f("fk_ingredients_restaurant_id_restaurants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ingredients")),
        sa.UniqueConstraint("restaurant_id", "id", name=op.f("uq_ingredients_restaurant_id_id")),
        sa.UniqueConstraint(
            "restaurant_id", "name", name=op.f("uq_ingredients_restaurant_id_name")
        ),
    )
    op.create_table(
        "recipes",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("menu_item_id", sa.UUID(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("yield_quantity", sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column("yield_unit", sa.String(length=10), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("btrim(name) <> ''", name=op.f("ck_recipes_name_not_blank")),
        sa.CheckConstraint(
            "yield_unit IN ('g', 'kg', 'ml', 'l', 'piece')",
            name=op.f("ck_recipes_yield_unit_known"),
        ),
        sa.CheckConstraint("yield_quantity > 0", name=op.f("ck_recipes_yield_quantity_positive")),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_recipes_restaurant_id_restaurants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "menu_item_id"],
            ["menu_items.restaurant_id", "menu_items.id"],
            name=op.f("fk_recipes_restaurant_id_menu_items"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recipes")),
        sa.UniqueConstraint("restaurant_id", "id", name=op.f("uq_recipes_restaurant_id_id")),
        sa.UniqueConstraint(
            "restaurant_id", "menu_item_id", name=op.f("uq_recipes_restaurant_id_menu_item_id")
        ),
        sa.UniqueConstraint("restaurant_id", "name", name=op.f("uq_recipes_restaurant_id_name")),
    )
    op.create_table(
        "recipe_components",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("recipe_id", sa.UUID(), nullable=False),
        sa.Column("ingredient_id", sa.UUID(), nullable=True),
        sa.Column("sub_recipe_id", sa.UUID(), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column("unit", sa.String(length=10), nullable=False),
        sa.Column(
            "yield_percent",
            sa.Numeric(precision=5, scale=2),
            server_default=sa.text("100"),
            nullable=False,
        ),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "unit IN ('g', 'kg', 'ml', 'l', 'piece')", name=op.f("ck_recipe_components_unit_known")
        ),
        sa.CheckConstraint(
            "num_nonnulls(ingredient_id, sub_recipe_id) = 1",
            name=op.f("ck_recipe_components_one_component_kind"),
        ),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_recipe_components_quantity_positive")),
        sa.CheckConstraint(
            "sort_order >= 0", name=op.f("ck_recipe_components_sort_order_not_negative")
        ),
        sa.CheckConstraint(
            "sub_recipe_id IS NULL OR sub_recipe_id <> recipe_id",
            name=op.f("ck_recipe_components_not_self"),
        ),
        sa.CheckConstraint(
            "yield_percent > 0 AND yield_percent <= 100",
            name=op.f("ck_recipe_components_yield_percent_range"),
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "ingredient_id"],
            ["ingredients.restaurant_id", "ingredients.id"],
            name=op.f("fk_recipe_components_restaurant_id_ingredients"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "recipe_id"],
            ["recipes.restaurant_id", "recipes.id"],
            name="fk_recipe_components_recipe_id_recipes",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "sub_recipe_id"],
            ["recipes.restaurant_id", "recipes.id"],
            name="fk_recipe_components_sub_recipe_id_recipes",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recipe_components")),
        sa.UniqueConstraint(
            "recipe_id", "ingredient_id", name=op.f("uq_recipe_components_recipe_id_ingredient_id")
        ),
        sa.UniqueConstraint(
            "recipe_id", "sub_recipe_id", name=op.f("uq_recipe_components_recipe_id_sub_recipe_id")
        ),
        sa.UniqueConstraint(
            "restaurant_id", "id", name=op.f("uq_recipe_components_restaurant_id_id")
        ),
    )
    op.create_index(
        "ix_recipe_components_sub_recipe_id", "recipe_components", ["sub_recipe_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_recipe_components_sub_recipe_id", table_name="recipe_components")
    op.drop_table("recipe_components")
    op.drop_table("recipes")
    op.drop_table("ingredients")
