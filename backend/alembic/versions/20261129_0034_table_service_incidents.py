"""Record table incidents and address each warning to the manager on duty.

Revision ID: 0034
Revises: 0033
Create Date: 2026-11-29 20:59:47.978740
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


OLD_CHECKS = {
    "waited_beyond_usual": "waited_minutes > usual_minutes",
    "usual_minutes_positive": "usual_minutes > 0",
    "suggestion_known": "suggestion IN ('serve_ready', 'check_station')",
    "action_known": "action IS NULL OR action IN ('serve_ready', 'check_station', 'other')",
}
NEW_CHECKS = {
    "signal_fields": (
        "(kind = 'wait' AND order_item_id IS NOT NULL AND item_name IS NOT NULL"
        " AND station_name IS NOT NULL AND usual_minutes > 0 AND waited_minutes > usual_minutes"
        " AND usual_minutes IS NOT NULL AND waited_minutes IS NOT NULL"
        " AND incident_id IS NULL AND incident_count IS NULL AND usual_count IS NULL)"
        " OR (kind IN ('service_request', 'remake') AND incident_id IS NOT NULL"
        " AND usual_count >= 0 AND incident_count > usual_count"
        " AND usual_count IS NOT NULL AND incident_count IS NOT NULL"
        " AND order_item_id IS NULL AND item_name IS NULL AND station_name IS NULL"
        " AND waited_minutes IS NULL AND usual_minutes IS NULL)"
    ),
    "suggestion_known": (
        "suggestion IN ('serve_ready', 'check_station', 'check_guest', 'confirm_remake')"
    ),
    "action_known": (
        "action IS NULL OR action IN "
        "('serve_ready', 'check_station', 'check_guest', 'confirm_remake', 'other')"
    ),
}


def replace_checks(before: dict[str, str], after: dict[str, str]) -> None:
    for name in before:
        op.drop_constraint(op.f(f"ck_service_alerts_{name}"), "service_alerts", type_="check")
    for name, condition in after.items():
        op.create_check_constraint(op.f(f"ck_service_alerts_{name}"), "service_alerts", condition)


def upgrade() -> None:
    op.create_table(
        "table_service_incidents",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("idempotency_key", sa.UUID(), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("recorded_by", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('service_request', 'remake')",
            name=op.f("ck_table_service_incidents_kind_known"),
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "order_id"],
            ["orders.restaurant_id", "orders.id"],
            name=op.f("fk_table_service_incidents_restaurant_id_orders"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "recorded_by"],
            ["staff_memberships.restaurant_id", "staff_memberships.id"],
            name=op.f("fk_table_service_incidents_restaurant_id_staff_memberships"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_table_service_incidents")),
        sa.UniqueConstraint(
            "restaurant_id", "id", name=op.f("uq_table_service_incidents_restaurant_id_id")
        ),
        sa.UniqueConstraint(
            "restaurant_id",
            "idempotency_key",
            name=op.f("uq_table_service_incidents_restaurant_id_idempotency_key"),
        ),
    )
    op.create_index(
        "ix_table_service_incidents_restaurant_order",
        "table_service_incidents",
        ["restaurant_id", "order_id"],
        unique=False,
    )
    op.add_column("service_alerts", sa.Column("recipient_id", sa.UUID(), nullable=True))
    op.add_column(
        "service_alerts",
        sa.Column("kind", sa.String(length=20), server_default=sa.text("'wait'"), nullable=False),
    )
    op.add_column("service_alerts", sa.Column("incident_id", sa.UUID(), nullable=True))
    op.add_column("service_alerts", sa.Column("incident_count", sa.Integer(), nullable=True))
    op.add_column("service_alerts", sa.Column("usual_count", sa.Integer(), nullable=True))
    op.alter_column("service_alerts", "order_item_id", existing_type=sa.UUID(), nullable=True)
    op.alter_column(
        "service_alerts", "item_name", existing_type=sa.VARCHAR(length=200), nullable=True
    )
    op.alter_column(
        "service_alerts", "station_name", existing_type=sa.VARCHAR(length=100), nullable=True
    )
    op.alter_column("service_alerts", "waited_minutes", existing_type=sa.INTEGER(), nullable=True)
    op.alter_column("service_alerts", "usual_minutes", existing_type=sa.INTEGER(), nullable=True)
    op.create_foreign_key(
        op.f("fk_service_alerts_restaurant_id_table_service_incidents"),
        "service_alerts",
        "table_service_incidents",
        ["restaurant_id", "incident_id"],
        ["restaurant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_service_alerts_restaurant_id_staff_memberships"),
        "service_alerts",
        "staff_memberships",
        ["restaurant_id", "recipient_id"],
        ["restaurant_id", "id"],
        ondelete="RESTRICT",
    )

    replace_checks(OLD_CHECKS, NEW_CHECKS)


def downgrade() -> None:
    # The old schema can keep wait warnings only.
    op.execute("DELETE FROM service_alerts WHERE kind <> 'wait'")
    replace_checks(NEW_CHECKS, OLD_CHECKS)
    op.drop_constraint(
        op.f("fk_service_alerts_restaurant_id_staff_memberships"),
        "service_alerts",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_service_alerts_restaurant_id_table_service_incidents"),
        "service_alerts",
        type_="foreignkey",
    )
    op.alter_column("service_alerts", "usual_minutes", existing_type=sa.INTEGER(), nullable=False)
    op.alter_column("service_alerts", "waited_minutes", existing_type=sa.INTEGER(), nullable=False)
    op.alter_column(
        "service_alerts", "station_name", existing_type=sa.VARCHAR(length=100), nullable=False
    )
    op.alter_column(
        "service_alerts", "item_name", existing_type=sa.VARCHAR(length=200), nullable=False
    )
    op.alter_column("service_alerts", "order_item_id", existing_type=sa.UUID(), nullable=False)
    op.drop_column("service_alerts", "usual_count")
    op.drop_column("service_alerts", "incident_count")
    op.drop_column("service_alerts", "incident_id")
    op.drop_column("service_alerts", "kind")
    op.drop_column("service_alerts", "recipient_id")
    op.drop_index(
        "ix_table_service_incidents_restaurant_order", table_name="table_service_incidents"
    )
    op.drop_table("table_service_incidents")
