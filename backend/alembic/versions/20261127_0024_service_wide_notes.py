"""One service-wide note when the whole restaurant is slow (SCRUM-106).

Written to match app/models.py; tests/test_schema.py checks they stay equal.

Revision ID: 0024
Revises: 0023
Create Date: 2026-11-27 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "service_wide_notes",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column(
            "detected_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("slow_tables", sa.Integer(), nullable=False),
        sa.Column("open_tables", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "slow_tables > 0", name=op.f("ck_service_wide_notes_slow_tables_positive")
        ),
        sa.CheckConstraint(
            "open_tables >= slow_tables",
            name=op.f("ck_service_wide_notes_open_tables_cover_slow"),
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_service_wide_notes_restaurant_id_restaurants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_service_wide_notes")),
        sa.UniqueConstraint(
            "restaurant_id",
            "business_date",
            name=op.f("uq_service_wide_notes_restaurant_id_business_date"),
        ),
    )


def downgrade() -> None:
    op.drop_table("service_wide_notes")
