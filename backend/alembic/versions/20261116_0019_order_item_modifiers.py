"""Modifiers chosen on order lines (SCRUM-39, US-010a AC2).

Each order line keeps the modifiers chosen for it, with a name snapshot and the order
they were chosen in. The line's allergen snapshot is computed with them applied, and
stock deduction (SCRUM-44) reads them. Written to match app/models.py;
tests/test_schema.py checks they stay equal.

Follows 0018 (payment tips, SCRUM-150), main's head when this was last updated; whichever PR
merges later points its ``down_revision`` at the head merged before it.

Revision ID: 0019
Revises: 0018
Create Date: 2026-11-16 02:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "order_item_modifiers",
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("order_item_id", sa.UUID(), nullable=False),
        sa.Column("modifier_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.CheckConstraint(
            "position BETWEEN 0 AND 9", name=op.f("ck_order_item_modifiers_position_range")
        ),
        sa.CheckConstraint(
            "btrim(name) <> ''", name=op.f("ck_order_item_modifiers_name_not_blank")
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "order_item_id"],
            ["order_items.restaurant_id", "order_items.id"],
            name=op.f("fk_order_item_modifiers_restaurant_id_order_items"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "modifier_id"],
            ["modifiers.restaurant_id", "modifiers.id"],
            name=op.f("fk_order_item_modifiers_restaurant_id_modifiers"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "restaurant_id",
            "order_item_id",
            "modifier_id",
            name=op.f("pk_order_item_modifiers"),
        ),
        sa.UniqueConstraint(
            "order_item_id",
            "position",
            name=op.f("uq_order_item_modifiers_order_item_id_position"),
        ),
    )


def downgrade() -> None:
    op.drop_table("order_item_modifiers")
