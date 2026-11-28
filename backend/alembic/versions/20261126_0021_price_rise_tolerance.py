"""Price-rise tolerance per restaurant (SCRUM-88).

An ingredient cost rise above ``restaurants.price_rise_tolerance_percent`` is reported
as a finding by app/insights/price_rises.py. Existing restaurants get the default, 5%.
Written to match app/models.py; tests/test_schema.py checks they stay equal.

Follows 0022 (default preparation time, SCRUM-145), which merged first and left 0021
to this PR.

Revision ID: 0021
Revises: 0022
Create Date: 2026-11-26 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0021"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "restaurants",
        sa.Column(
            "price_rise_tolerance_percent",
            sa.Numeric(precision=5, scale=2),
            server_default=sa.text("5.00"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_restaurants_price_rise_tolerance_not_negative"),
        "restaurants",
        "price_rise_tolerance_percent >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_restaurants_price_rise_tolerance_not_negative"), "restaurants", type_="check"
    )
    op.drop_column("restaurants", "price_rise_tolerance_percent")
