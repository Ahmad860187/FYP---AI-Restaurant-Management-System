"""Discount reasons (SCRUM-24, US-003a): each discount on an order carries a reason.

A restaurant keeps a short list of reasons; a discount must pick one of them when it
is given. Discounts are append-only financial records. Written to match
app/models.py; tests/test_schema.py checks they stay equal.

0007-0009 are open in other PRs and also revise 0006; whichever merges later points
its ``down_revision`` at the one merged before it.

Revision ID: 0010
Revises: 0006
Create Date: 2026-11-14 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0010"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "discount_reasons",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("label", sa.String(length=60), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("btrim(label) <> ''", name=op.f("ck_discount_reasons_label_not_blank")),
        sa.CheckConstraint(
            "sort_order >= 0", name=op.f("ck_discount_reasons_sort_order_not_negative")
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_discount_reasons_restaurant_id_restaurants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_discount_reasons")),
        sa.UniqueConstraint(
            "restaurant_id", "id", name=op.f("uq_discount_reasons_restaurant_id_id")
        ),
        sa.UniqueConstraint(
            "restaurant_id", "label", name=op.f("uq_discount_reasons_restaurant_id_label")
        ),
    )
    op.create_table(
        "order_discounts",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("reason_id", sa.UUID(), nullable=False),
        sa.Column("reason_label", sa.String(length=60), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("percent", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("applied_by", sa.UUID(), nullable=False),
        sa.Column("idempotency_key", sa.UUID(), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(kind = 'percent' AND percent IS NOT NULL AND percent > 0 AND percent <= 100) OR (kind = 'amount' AND percent IS NULL)",
            name=op.f("ck_order_discounts_percent_matches_kind"),
        ),
        sa.CheckConstraint(
            "btrim(reason_label) <> ''", name=op.f("ck_order_discounts_reason_label_not_blank")
        ),
        sa.CheckConstraint(
            "currency IN ('USD', 'LBP')", name=op.f("ck_order_discounts_currency_supported")
        ),
        sa.CheckConstraint(
            "kind IN ('percent', 'amount')", name=op.f("ck_order_discounts_kind_known")
        ),
        sa.CheckConstraint(
            "request_hash ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_order_discounts_request_hash_sha256_hex"),
        ),
        sa.CheckConstraint("amount > 0", name=op.f("ck_order_discounts_amount_positive")),
        sa.ForeignKeyConstraint(
            ["applied_by"],
            ["staff_users.id"],
            name=op.f("fk_order_discounts_applied_by_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "order_id", "currency"],
            ["orders.restaurant_id", "orders.id", "orders.currency"],
            name=op.f("fk_order_discounts_restaurant_id_orders"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "reason_id"],
            ["discount_reasons.restaurant_id", "discount_reasons.id"],
            name=op.f("fk_order_discounts_restaurant_id_discount_reasons"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_discounts")),
        sa.UniqueConstraint(
            "restaurant_id", "id", name=op.f("uq_order_discounts_restaurant_id_id")
        ),
        sa.UniqueConstraint(
            "restaurant_id",
            "idempotency_key",
            name=op.f("uq_order_discounts_restaurant_id_idempotency_key"),
        ),
    )
    op.create_index("ix_order_discounts_order_id", "order_discounts", ["order_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_order_discounts_order_id", table_name="order_discounts")
    op.drop_table("order_discounts")
    op.drop_table("discount_reasons")
