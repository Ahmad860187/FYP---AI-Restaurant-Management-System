"""Confirmed supplier invoice evidence (SCRUM-72).

Revision ID: 0029
Revises: 0021
Create Date: 2026-11-29 04:38:11.598957
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0029"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "supplier_invoices",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("supplier", sa.String(length=200), nullable=False),
        sa.Column("invoice_date", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("idempotency_key", sa.UUID(), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("confirmed_by", sa.UUID(), nullable=False),
        sa.Column(
            "confirmed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "btrim(supplier) <> ''", name=op.f("ck_supplier_invoices_supplier_not_blank")
        ),
        sa.CheckConstraint(
            "request_hash ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_supplier_invoices_request_hash_sha256_hex"),
        ),
        sa.ForeignKeyConstraint(
            ["confirmed_by"],
            ["staff_users.id"],
            name=op.f("fk_supplier_invoices_confirmed_by_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "currency"],
            ["restaurants.id", "restaurants.menu_currency"],
            name=op.f("fk_supplier_invoices_restaurant_id_restaurants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_supplier_invoices")),
        sa.UniqueConstraint(
            "restaurant_id", "id", name=op.f("uq_supplier_invoices_restaurant_id_id")
        ),
        sa.UniqueConstraint(
            "restaurant_id",
            "idempotency_key",
            name=op.f("uq_supplier_invoices_restaurant_id_idempotency_key"),
        ),
    )
    op.create_table(
        "supplier_invoice_lines",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("invoice_id", sa.UUID(), nullable=False),
        sa.Column("ingredient_id", sa.UUID(), nullable=False),
        sa.Column("base_unit", sa.String(length=10), nullable=False),
        sa.Column("unit", sa.String(length=10), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("unit_cost", sa.Numeric(precision=14, scale=6), nullable=False),
        sa.CheckConstraint(
            "base_unit IN ('g', 'ml', 'piece')",
            name=op.f("ck_supplier_invoice_lines_base_unit_known"),
        ),
        sa.CheckConstraint(
            "unit IN ('g', 'kg', 'ml', 'l', 'piece')",
            name=op.f("ck_supplier_invoice_lines_unit_known"),
        ),
        sa.CheckConstraint(
            "quantity > 0", name=op.f("ck_supplier_invoice_lines_quantity_positive")
        ),
        sa.CheckConstraint(
            "unit_cost >= 0", name=op.f("ck_supplier_invoice_lines_unit_cost_not_negative")
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "ingredient_id"],
            ["ingredients.restaurant_id", "ingredients.id"],
            name=op.f("fk_supplier_invoice_lines_restaurant_id_ingredients"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "invoice_id"],
            ["supplier_invoices.restaurant_id", "supplier_invoices.id"],
            name=op.f("fk_supplier_invoice_lines_restaurant_id_supplier_invoices"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_supplier_invoice_lines")),
        sa.UniqueConstraint(
            "restaurant_id",
            "ingredient_id",
            "id",
            name=op.f("uq_supplier_invoice_lines_restaurant_id_ingredient_id_id"),
        ),
        sa.UniqueConstraint(
            "restaurant_id",
            "invoice_id",
            "ingredient_id",
            name=op.f("uq_supplier_invoice_lines_restaurant_id_invoice_id_ingredient_id"),
        ),
    )
    op.add_column("ingredient_cost_changes", sa.Column("invoice_line_id", sa.UUID(), nullable=True))
    op.create_unique_constraint(
        op.f("uq_ingredient_cost_changes_invoice_line_id"),
        "ingredient_cost_changes",
        ["invoice_line_id"],
    )
    op.create_foreign_key(
        op.f("fk_ingredient_cost_changes_restaurant_id_supplier_invoice_lines"),
        "ingredient_cost_changes",
        "supplier_invoice_lines",
        ["restaurant_id", "ingredient_id", "invoice_line_id"],
        ["restaurant_id", "ingredient_id", "id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_ingredient_cost_changes_restaurant_id_supplier_invoice_lines"),
        "ingredient_cost_changes",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("uq_ingredient_cost_changes_invoice_line_id"),
        "ingredient_cost_changes",
        type_="unique",
    )
    op.drop_column("ingredient_cost_changes", "invoice_line_id")
    op.drop_table("supplier_invoice_lines")
    op.drop_table("supplier_invoices")
