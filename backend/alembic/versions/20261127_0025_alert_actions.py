"""The manager's one-touch action on a table warning (SCRUM-107).

Written to match app/models.py; tests/test_schema.py checks they stay equal.

Revision ID: 0025
Revises: 0024
Create Date: 2026-11-27 21:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("service_alerts", sa.Column("action", sa.String(length=30)))
    op.add_column("service_alerts", sa.Column("acted_at", sa.DateTime(timezone=True)))
    op.add_column("service_alerts", sa.Column("acted_by", sa.UUID()))
    op.create_foreign_key(
        op.f("fk_service_alerts_acted_by_staff_users"),
        "service_alerts",
        "staff_users",
        ["acted_by"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        op.f("ck_service_alerts_action_known"),
        "service_alerts",
        "action IS NULL OR action IN ('serve_ready', 'check_station', 'other')",
    )
    op.create_check_constraint(
        op.f("ck_service_alerts_action_recorded_whole"),
        "service_alerts",
        "(action IS NULL AND acted_at IS NULL AND acted_by IS NULL)"
        " OR (action IS NOT NULL AND acted_at IS NOT NULL AND acted_by IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_service_alerts_action_recorded_whole"), "service_alerts", type_="check"
    )
    op.drop_constraint(op.f("ck_service_alerts_action_known"), "service_alerts", type_="check")
    op.drop_constraint(
        op.f("fk_service_alerts_acted_by_staff_users"), "service_alerts", type_="foreignkey"
    )
    op.drop_column("service_alerts", "acted_by")
    op.drop_column("service_alerts", "acted_at")
    op.drop_column("service_alerts", "action")
