"""Stock ledger (SCRUM-44, US-011d): stock moves as dishes sell.

Append-only ``stock_movements`` per ingredient, in its base unit; on-hand stock is
the sum. A ``sale`` row records what one order line used (recipe components through
sub-recipes, with the line's modifiers), written once per order line and ingredient
by app/stock.py in the order's transaction. ``stock_processed_order_lines`` marks
every order line whose deduction is done, including lines that used nothing, so a
retry never deducts a past sale against a changed recipe. Written to match
app/models.py; tests/test_schema.py checks they stay equal.

Follows 0012 (ingredient cost changes, SCRUM-42), the head of main when this was last
updated. 0013 (SCRUM-38) is open in another PR and also revises 0012; whichever merges
later points its ``down_revision`` at the one merged before it.

Revision ID: 0014
Revises: 0012
Create Date: 2026-11-15 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0014"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "stock_movements",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("ingredient_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("order_item_id", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('sale', 'delivery', 'adjustment')",
            name=op.f("ck_stock_movements_kind_known"),
        ),
        sa.CheckConstraint("quantity <> 0", name=op.f("ck_stock_movements_quantity_not_zero")),
        sa.CheckConstraint(
            "(kind = 'sale' AND order_item_id IS NOT NULL AND quantity < 0)"
            " OR (kind <> 'sale' AND order_item_id IS NULL)",
            name=op.f("ck_stock_movements_sale_matches_order_item"),
        ),
        sa.CheckConstraint(
            "kind <> 'delivery' OR quantity > 0",
            name=op.f("ck_stock_movements_delivery_adds_stock"),
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "ingredient_id"],
            ["ingredients.restaurant_id", "ingredients.id"],
            name=op.f("fk_stock_movements_restaurant_id_ingredients"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "order_item_id"],
            ["order_items.restaurant_id", "order_items.id"],
            name=op.f("fk_stock_movements_restaurant_id_order_items"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_movements")),
    )
    op.create_index(
        "uq_stock_movements_sale",
        "stock_movements",
        ["order_item_id", "ingredient_id"],
        unique=True,
        postgresql_where=sa.text("order_item_id IS NOT NULL"),
    )
    op.create_index(
        "ix_stock_movements_ingredient",
        "stock_movements",
        ["restaurant_id", "ingredient_id"],
        unique=False,
    )
    op.create_table(
        "stock_processed_order_lines",
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("order_item_id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "order_item_id"],
            ["order_items.restaurant_id", "order_items.id"],
            name=op.f("fk_stock_processed_order_lines_restaurant_id_order_items"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "restaurant_id", "order_item_id", name=op.f("pk_stock_processed_order_lines")
        ),
    )


def downgrade() -> None:
    op.drop_table("stock_processed_order_lines")
    op.drop_index("ix_stock_movements_ingredient", table_name="stock_movements")
    op.drop_index(
        "uq_stock_movements_sale",
        table_name="stock_movements",
        postgresql_where=sa.text("order_item_id IS NOT NULL"),
    )
    op.drop_table("stock_movements")
