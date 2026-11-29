"""Warnings about deteriorating table visits (SCRUM-105).

One row per warning about a dine-in table visit whose waiting time left its normal
range, at most one per order line. Written to match app/models.py; tests/test_schema.py
checks they stay equal.

Follows 0021 (price-rise tolerance, SCRUM-88), the head of main when this was last
updated (0020 -> 0022 -> 0021).

Revision ID: 0023
Revises: 0021
Create Date: 2026-11-27 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0023"
down_revision: str | None = "0021"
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
            "order_item_id",
            name=op.f("uq_service_alerts_restaurant_id_order_item_id"),
        ),
    )
    op.create_index(
        op.f("ix_service_alerts_restaurant_id_business_date"),
        "service_alerts",
        ["restaurant_id", "business_date"],
    )


def downgrade() -> None:
    op.drop_table("service_alerts")
