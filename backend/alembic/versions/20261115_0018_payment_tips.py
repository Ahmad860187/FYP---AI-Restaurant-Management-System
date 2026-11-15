"""Explicit voluntary tips, separate from sales (SCRUM-150).

Revision ID: 0018
Revises: 0017
"""

import sqlalchemy as sa

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "payments", sa.Column("tip", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0"))
    )
    op.drop_constraint(op.f("ck_payments_applied_positive"), "payments", type_="check")
    op.create_check_constraint(
        op.f("ck_payments_applied_positive"),
        "payments",
        "applied >= 0 AND (applied > 0 OR tip > 0)",
    )
    op.create_check_constraint(
        op.f("ck_payments_tip_within_tendered"),
        "payments",
        "tip >= 0 AND tip <= tendered AND tip + change_given <= tendered",
    )


def downgrade() -> None:
    # A tip-only row cannot be represented by the old schema. Refuse rather than
    # deleting financial history; the operator must retain the new schema.
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM payments WHERE tip > 0)")):
        raise RuntimeError("Cannot downgrade: recorded tips must be retained.")
    op.drop_constraint(op.f("ck_payments_tip_within_tendered"), "payments", type_="check")
    op.drop_constraint(op.f("ck_payments_applied_positive"), "payments", type_="check")
    op.create_check_constraint(op.f("ck_payments_applied_positive"), "payments", "applied > 0")
    op.drop_column("payments", "tip")
