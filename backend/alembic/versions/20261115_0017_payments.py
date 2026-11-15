"""Payments (SCRUM-22, US-002a): settle a bill in cash or card, in USD or LBP.

A payment in the bill's other currency stores the LBP-per-USD rate it used, so the
receipt prints it. Exchange rates keep their history like menu prices. Written to
match app/models.py; tests/test_schema.py checks they stay equal.

First numbered 0011. Migrations 0012-0016 merged to main before this PR, so it is
renumbered 0017 and follows 0016 (stock movements, SCRUM-44), the head of main when
this was last updated, to keep a single head.

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-14 19:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "exchange_rates",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("lbp_per_usd", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column(
            "valid_from",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("set_by", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("lbp_per_usd > 0", name=op.f("ck_exchange_rates_rate_positive")),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_to > valid_from", name=op.f("ck_exchange_rates_valid_range")
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_exchange_rates_restaurant_id_restaurants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["set_by"],
            ["staff_users.id"],
            name=op.f("fk_exchange_rates_set_by_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_exchange_rates")),
        sa.UniqueConstraint("restaurant_id", "id", name=op.f("uq_exchange_rates_restaurant_id_id")),
    )
    op.create_index(
        "uq_exchange_rates_current",
        "exchange_rates",
        ["restaurant_id"],
        unique=True,
        postgresql_where=sa.text("valid_to IS NULL"),
    )
    op.create_table(
        "payments",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("order_currency", sa.String(length=3), nullable=False),
        sa.Column("method", sa.String(length=10), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("tendered", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("exchange_rate", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("applied", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "change_given",
            sa.Numeric(precision=14, scale=2),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("recorded_by", sa.UUID(), nullable=False),
        sa.Column("idempotency_key", sa.UUID(), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "currency IN ('USD', 'LBP')", name=op.f("ck_payments_currency_supported")
        ),
        sa.CheckConstraint(
            "method = 'cash' OR change_given = 0", name=op.f("ck_payments_change_only_for_cash")
        ),
        sa.CheckConstraint("method IN ('cash', 'card')", name=op.f("ck_payments_method_known")),
        sa.CheckConstraint(
            "order_currency IN ('USD', 'LBP')", name=op.f("ck_payments_order_currency_supported")
        ),
        sa.CheckConstraint(
            "request_hash ~ '^[0-9a-f]{64}$'", name=op.f("ck_payments_request_hash_sha256_hex")
        ),
        sa.CheckConstraint(
            "(currency = order_currency AND exchange_rate IS NULL) OR (currency <> order_currency AND exchange_rate IS NOT NULL AND exchange_rate > 0)",
            name=op.f("ck_payments_exchange_rate_matches_currency"),
        ),
        sa.CheckConstraint("applied > 0", name=op.f("ck_payments_applied_positive")),
        sa.CheckConstraint("change_given >= 0", name=op.f("ck_payments_change_not_negative")),
        sa.CheckConstraint("tendered > 0", name=op.f("ck_payments_tendered_positive")),
        sa.ForeignKeyConstraint(
            ["recorded_by"],
            ["staff_users.id"],
            name=op.f("fk_payments_recorded_by_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "order_id", "order_currency"],
            ["orders.restaurant_id", "orders.id", "orders.currency"],
            name=op.f("fk_payments_restaurant_id_orders"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payments")),
        sa.UniqueConstraint("restaurant_id", "id", name=op.f("uq_payments_restaurant_id_id")),
        sa.UniqueConstraint(
            "restaurant_id",
            "idempotency_key",
            name=op.f("uq_payments_restaurant_id_idempotency_key"),
        ),
    )
    op.create_index("ix_payments_order_id", "payments", ["order_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_payments_order_id", table_name="payments")
    op.drop_table("payments")
    op.drop_index(
        "uq_exchange_rates_current",
        table_name="exchange_rates",
        postgresql_where=sa.text("valid_to IS NULL"),
    )
    op.drop_table("exchange_rates")
