"""Tenant-scoped staff time clocks and the payroll read grant (SCRUM-51).

Revision ID: 0028
Revises: 0030
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0028"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KEYS = (
    "'discounts.apply','orders.void','payments.refund','menu.prices.update','reports.read',"
    "'orders.read','orders.create','kitchen.read','kitchen.update','staff.schedule.manage'"
)
PAYROLL = "staff.payroll.read"


def _grants(keys: str) -> None:
    name = op.f("ck_staff_roles_permissions_known")
    op.drop_constraint(name, "staff_roles", type_="check")
    op.create_check_constraint(name, "staff_roles", f"permissions <@ ARRAY[{keys}]::varchar[]")


def upgrade() -> None:
    _grants(f"{OLD_KEYS},'{PAYROLL}'")
    op.create_table(
        "staff_clock_entries",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("member_id", sa.UUID(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_staff_clock_entries")),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "member_id"],
            ["staff_memberships.restaurant_id", "staff_memberships.id"],
            name=op.f("fk_staff_clock_entries_restaurant_id_staff_memberships"),
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "restaurant_id",
            "member_id",
            "version",
            name=op.f("uq_staff_clock_entries_restaurant_id_member_id_version"),
        ),
        sa.CheckConstraint(
            "ends_at IS NULL OR ends_at >= starts_at",
            name=op.f("ck_staff_clock_entries_end_after_start"),
        ),
        sa.CheckConstraint("version > 0", name=op.f("ck_staff_clock_entries_version_positive")),
    )
    op.create_index(
        "ix_staff_clock_entries_open",
        "staff_clock_entries",
        ["restaurant_id", "member_id"],
        unique=True,
        postgresql_where=sa.text("ends_at IS NULL"),
    )
    op.create_index(
        "ix_staff_clock_entries_tenant_start",
        "staff_clock_entries",
        ["restaurant_id", "starts_at"],
    )
    op.execute(f"""
        CREATE TRIGGER archive_staff_time_clock_event
        AFTER INSERT ON staff_access_events FOR EACH ROW
        WHEN (
            NEW.outcome = 'allowed'
            AND NEW.action IN (
                'staff.time_clock.read', 'staff.time_clock.update', '{PAYROLL}'
            )
        )
        EXECUTE FUNCTION archive_sensitive_staff_event()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER archive_staff_time_clock_event ON staff_access_events")
    op.drop_table("staff_clock_entries")
    op.execute(f"""
        UPDATE staff_roles SET permissions = array_remove(permissions, '{PAYROLL}'),
                               version = version + 1
        WHERE '{PAYROLL}' = ANY(permissions)
    """)
    _grants(OLD_KEYS)
