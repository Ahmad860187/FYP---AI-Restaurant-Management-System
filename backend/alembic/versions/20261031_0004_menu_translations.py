"""Menu translations (SCRUM-116, US-049): dish and category text per interface language.

One row per (restaurant, dish or category, language). A missing language shows the
original menu text. Written to match app/models.py; tests/test_schema.py checks
they stay equal.

Revision ID: 0004
Revises: 0048_merge_recipes
Create Date: 2026-10-31 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004"
down_revision: str | None = "0048_merge_recipes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "menu_category_translations",
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("category_id", sa.UUID(), nullable=False),
        sa.Column("language", sa.String(length=2), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.CheckConstraint(
            "language IN ('en', 'ar', 'fr')",
            name=op.f("ck_menu_category_translations_language_supported"),
        ),
        sa.CheckConstraint(
            "btrim(name) <> ''", name=op.f("ck_menu_category_translations_name_not_blank")
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "category_id"],
            ["menu_categories.restaurant_id", "menu_categories.id"],
            name=op.f("fk_menu_category_translations_restaurant_id_menu_categories"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "restaurant_id",
            "category_id",
            "language",
            name=op.f("pk_menu_category_translations"),
        ),
    )
    op.create_table(
        "menu_item_translations",
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("menu_item_id", sa.UUID(), nullable=False),
        sa.Column("language", sa.String(length=2), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "language IN ('en', 'ar', 'fr')",
            name=op.f("ck_menu_item_translations_language_supported"),
        ),
        sa.CheckConstraint(
            "btrim(name) <> ''", name=op.f("ck_menu_item_translations_name_not_blank")
        ),
        sa.CheckConstraint(
            "description IS NULL OR btrim(description) <> ''",
            name=op.f("ck_menu_item_translations_description_not_blank"),
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "menu_item_id"],
            ["menu_items.restaurant_id", "menu_items.id"],
            name=op.f("fk_menu_item_translations_restaurant_id_menu_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "restaurant_id",
            "menu_item_id",
            "language",
            name=op.f("pk_menu_item_translations"),
        ),
    )


def downgrade() -> None:
    op.drop_table("menu_item_translations")
    op.drop_table("menu_category_translations")
