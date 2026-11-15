"""Allergen requirements on order lines (SCRUM-39, US-010a).

A guest's stated allergens are stored on each order line so the station display can
show them until the line is served. Existing lines get an empty list. Written to match
app/models.py; tests/test_schema.py checks they stay equal.

Numbered 0015 because 0011 and 0014 are taken by open PRs (#38, #36). It follows
0013 (#35), main's head when this was last updated; whichever PR merges later points
its ``down_revision`` at the head merged before it.

Revision ID: 0015
Revises: 0013
Create Date: 2026-11-15 01:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0015"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "order_items",
        sa.Column(
            "allergen_requirements",
            postgresql.ARRAY(sa.String(length=50)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_order_items_allergen_requirements_no_nulls"),
        "order_items",
        "array_position(allergen_requirements, NULL) IS NULL",
    )
    op.create_check_constraint(
        op.f("ck_order_items_allergen_requirements_count"),
        "order_items",
        "cardinality(allergen_requirements) <= 14",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_order_items_allergen_requirements_count"), "order_items", type_="check"
    )
    op.drop_constraint(
        op.f("ck_order_items_allergen_requirements_no_nulls"), "order_items", type_="check"
    )
    op.drop_column("order_items", "allergen_requirements")
