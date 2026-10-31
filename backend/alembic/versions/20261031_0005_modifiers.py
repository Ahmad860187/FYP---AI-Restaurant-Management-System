"""Modifiers (SCRUM-29): a dish's modifiers, recorded by their effect on its recipe.

A modifier belongs to one menu item. Each effect adds an ingredient or sub-recipe
(quantity + unit per dish) or removes one of the dish recipe's own components, so
the modifier's effect on cost and allergens is computed by app/modifiers.py rather
than typed as a label. Generated from app/models.py with autogenerate and reviewed
by hand; tests/test_schema.py checks they stay equal.

Revision ID: 0005
Revises: 0048_merge_recipes
Create Date: 2026-10-31 17:45:02.799918
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005"
down_revision: str | None = "0048_merge_recipes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "modifiers",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("menu_item_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("btrim(name) <> ''", name=op.f("ck_modifiers_name_not_blank")),
        sa.CheckConstraint("sort_order >= 0", name=op.f("ck_modifiers_sort_order_not_negative")),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "menu_item_id"],
            ["menu_items.restaurant_id", "menu_items.id"],
            name=op.f("fk_modifiers_restaurant_id_menu_items"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_modifiers")),
        sa.UniqueConstraint("restaurant_id", "id", name=op.f("uq_modifiers_restaurant_id_id")),
        sa.UniqueConstraint(
            "restaurant_id",
            "menu_item_id",
            "name",
            name=op.f("uq_modifiers_restaurant_id_menu_item_id_name"),
        ),
    )
    op.create_table(
        "modifier_effects",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("modifier_id", sa.UUID(), nullable=False),
        sa.Column("action", sa.String(length=10), nullable=False),
        sa.Column("ingredient_id", sa.UUID(), nullable=True),
        sa.Column("sub_recipe_id", sa.UUID(), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("unit", sa.String(length=10), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(action = 'add' AND quantity IS NOT NULL AND quantity > 0 AND unit IS NOT NULL)"
            " OR (action = 'remove' AND quantity IS NULL AND unit IS NULL)",
            name=op.f("ck_modifier_effects_quantity_matches_action"),
        ),
        sa.CheckConstraint(
            "action IN ('add', 'remove')", name=op.f("ck_modifier_effects_action_known")
        ),
        sa.CheckConstraint(
            "unit IS NULL OR unit IN ('g', 'kg', 'ml', 'l', 'piece')",
            name=op.f("ck_modifier_effects_unit_known"),
        ),
        sa.CheckConstraint(
            "num_nonnulls(ingredient_id, sub_recipe_id) = 1",
            name=op.f("ck_modifier_effects_one_component_kind"),
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "ingredient_id"],
            ["ingredients.restaurant_id", "ingredients.id"],
            name=op.f("fk_modifier_effects_restaurant_id_ingredients"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "modifier_id"],
            ["modifiers.restaurant_id", "modifiers.id"],
            name=op.f("fk_modifier_effects_restaurant_id_modifiers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "sub_recipe_id"],
            ["recipes.restaurant_id", "recipes.id"],
            name=op.f("fk_modifier_effects_restaurant_id_recipes"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_modifier_effects")),
        sa.UniqueConstraint(
            "modifier_id",
            "ingredient_id",
            name=op.f("uq_modifier_effects_modifier_id_ingredient_id"),
        ),
        sa.UniqueConstraint(
            "modifier_id",
            "sub_recipe_id",
            name=op.f("uq_modifier_effects_modifier_id_sub_recipe_id"),
        ),
        sa.UniqueConstraint(
            "restaurant_id", "id", name=op.f("uq_modifier_effects_restaurant_id_id")
        ),
    )
    op.create_index(
        "ix_modifier_effects_sub_recipe_id", "modifier_effects", ["sub_recipe_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_modifier_effects_sub_recipe_id", table_name="modifier_effects")
    op.drop_table("modifier_effects")
    op.drop_table("modifiers")
