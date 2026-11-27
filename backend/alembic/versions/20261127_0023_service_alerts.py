"""Warnings about deteriorating table visits (SCRUM-105).

One row per dine-in table visit (table and business day) whose waiting time left its
normal range, so the manager on duty is told once. Written to match app/models.py;
tests/test_schema.py checks they stay equal.

Numbered 0023 because 0021 and 0022 are taken by open PRs (#56 and SCRUM-145). It
follows 0020, main's head when this was last updated; whichever PR merges later points
its ``down_revision`` at the head merged before it.

Revision ID: 0023
Revises: 0020
Create Date: 2026-11-27 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0023"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "service_alerts",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("table_label", sa.String(length=20), nullable=False),
        sa.Column(
            "detected_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("order_item_id", sa.UUID(), nullable=False),
        sa.Column("item_name", sa.String(length=200), nullable=False),
        sa.Column("station_name", sa.String(length=100), nullable=False),
        sa.Column("waited_minutes", sa.Integer(), nullable=False),
        sa.Column("usual_minutes", sa.Integer(), nullable=False),
        sa.Column("suggestion", sa.String(length=30), nullable=False),
        sa.CheckConstraint(
            "btrim(table_label) <> ''", name=op.f("ck_service_alerts_table_label_not_blank")
        ),
        sa.CheckConstraint(
            "waited_minutes > usual_minutes", name=op.f("ck_service_alerts_waited_beyond_usual")
        ),
        sa.CheckConstraint(
            "usual_minutes > 0", name=op.f("ck_service_alerts_usual_minutes_positive")
        ),
        sa.CheckConstraint(
            "suggestion IN ('serve_ready', 'check_station')",
            name=op.f("ck_service_alerts_suggestion_known"),
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_service_alerts_restaurant_id_restaurants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "order_item_id"],
            ["order_items.restaurant_id", "order_items.id"],
            name=op.f("fk_service_alerts_restaurant_id_order_items"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_service_alerts")),
        sa.UniqueConstraint(
            "restaurant_id",
            "business_date",
            "table_label",
            name=op.f("uq_service_alerts_restaurant_id_business_date_table_label"),
        ),
    )


def downgrade() -> None:
    op.drop_table("service_alerts")
