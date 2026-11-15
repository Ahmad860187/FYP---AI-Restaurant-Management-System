"""Ingredient cost history (SCRUM-42, US-011b): every price change is recorded.

One append-only row per change of an ingredient's unit cost: old and new cost, who
made it and when. Dish costs stay computed on read (SCRUM-41), so recording the new
cost is what recalculates them; app/recipes.py reports each affected dish's cost
before and after. Written to match app/models.py; tests/test_schema.py checks they
stay equal.

0011 is open in another PR and also revises main's head (0010); whichever merges
later points its ``down_revision`` at the one merged before it.

Revision ID: 0012
Revises: 0010
Create Date: 2026-11-11 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0012"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ingredient_cost_changes",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("ingredient_id", sa.UUID(), nullable=False),
        sa.Column("old_unit_cost", sa.Numeric(precision=14, scale=6), nullable=False),
        sa.Column("new_unit_cost", sa.Numeric(precision=14, scale=6), nullable=False),
        sa.Column("changed_by", sa.UUID(), nullable=True),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "old_unit_cost >= 0",
            name=op.f("ck_ingredient_cost_changes_old_unit_cost_not_negative"),
        ),
        sa.CheckConstraint(
            "new_unit_cost >= 0",
            name=op.f("ck_ingredient_cost_changes_new_unit_cost_not_negative"),
        ),
        sa.CheckConstraint(
            "old_unit_cost <> new_unit_cost",
            name=op.f("ck_ingredient_cost_changes_cost_changes"),
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "ingredient_id"],
            ["ingredients.restaurant_id", "ingredients.id"],
            name=op.f("fk_ingredient_cost_changes_restaurant_id_ingredients"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by"],
            ["staff_users.id"],
            name=op.f("fk_ingredient_cost_changes_changed_by_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ingredient_cost_changes")),
    )
    op.create_index(
        "ix_ingredient_cost_changes_ingredient_time",
        "ingredient_cost_changes",
        ["restaurant_id", "ingredient_id", "changed_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_ingredient_cost_changes_ingredient_time", table_name="ingredient_cost_changes"
    )
    op.drop_table("ingredient_cost_changes")
