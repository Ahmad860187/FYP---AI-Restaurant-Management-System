"""Approved menu price changes and how long they are measured (SCRUM-92).

Revision ID: 0034
Revises: 0033
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "price_change_approvals",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("menu_item_id", sa.UUID(), nullable=False),
        sa.Column("price_id", sa.UUID(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("old_price", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("new_price", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("suggested_price", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("cost_per_dish", sa.Numeric(precision=14, scale=6), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("measure_days", sa.SmallInteger(), server_default=sa.text("14"), nullable=False),
        sa.Column("approved_by", sa.UUID(), nullable=False),
        sa.Column(
            "approved_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "currency IN ('USD', 'LBP')",
            name=op.f("ck_price_change_approvals_currency_supported"),
        ),
        sa.CheckConstraint(
            "new_price >= 0 AND suggested_price >= 0 AND cost_per_dish >= 0",
            name=op.f("ck_price_change_approvals_prices_not_negative"),
        ),
        sa.CheckConstraint(
            "new_price <> old_price", name=op.f("ck_price_change_approvals_price_changes")
        ),
        sa.CheckConstraint(
            "period_end >= period_start", name=op.f("ck_price_change_approvals_period_ordered")
        ),
        sa.CheckConstraint(
            "measure_days BETWEEN 7 AND 56",
            name=op.f("ck_price_change_approvals_measure_days_range"),
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "menu_item_id"],
            ["menu_items.restaurant_id", "menu_items.id"],
            name=op.f("fk_price_change_approvals_restaurant_id_menu_items"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["price_id"],
            ["menu_item_prices.id"],
            name=op.f("fk_price_change_approvals_price_id_menu_item_prices"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["approved_by"],
            ["staff_users.id"],
            name=op.f("fk_price_change_approvals_approved_by_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_price_change_approvals")),
        sa.UniqueConstraint("price_id", name=op.f("uq_price_change_approvals_price_id")),
    )
    op.create_index(
        "ix_price_change_approvals_item",
        "price_change_approvals",
        ["restaurant_id", "menu_item_id", "approved_at"],
    )


def downgrade() -> None:
    # Approvals are the owner's decisions and the basis of every measured effect.
    op.execute("LOCK TABLE price_change_approvals IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $approval_guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM price_change_approvals) THEN
                RAISE EXCEPTION 'Cannot downgrade with approved price changes recorded'
                    USING ERRCODE = '55000';
            END IF;
        END;
        $approval_guard$;
    """)
    op.drop_index("ix_price_change_approvals_item", table_name="price_change_approvals")
    op.drop_table("price_change_approvals")
