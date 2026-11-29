"""Prevent reconfirming the same supplier invoice reference (SCRUM-72).

Revision ID: 0032
Revises: 0029
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0032"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("supplier_invoices", sa.Column("supplier_reference", sa.String(100)))
    op.create_unique_constraint(
        "uq_supplier_invoices_supplier_reference",
        "supplier_invoices",
        ["restaurant_id", "supplier", "supplier_reference"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_supplier_invoices_supplier_reference", "supplier_invoices", type_="unique"
    )
    op.drop_column("supplier_invoices", "supplier_reference")
