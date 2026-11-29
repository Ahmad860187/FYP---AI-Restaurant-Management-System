"""Published weekly staff schedules and the Manager schedule grant (SCRUM-50)."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KEYS = (
    "'discounts.apply','orders.void','payments.refund','menu.prices.update',"
    "'reports.read','orders.read','orders.create','kitchen.read','kitchen.update'"
)
NEW_GRANT = "staff.schedule.manage"


def _grants(keys: str) -> None:
    name = op.f("ck_staff_roles_permissions_known")
    op.drop_constraint(name, "staff_roles", type_="check")
    op.create_check_constraint(name, "staff_roles", f"permissions <@ ARRAY[{keys}]::varchar[]")


def upgrade() -> None:
    _grants(f"{OLD_KEYS},'{NEW_GRANT}'")
    op.execute(f"""
        UPDATE staff_roles SET permissions = array_append(permissions, '{NEW_GRANT}'),
                               version = version + 1
        WHERE name = 'Manager' AND NOT ('{NEW_GRANT}' = ANY(permissions))
    """)
    op.create_unique_constraint(
        op.f("uq_staff_memberships_restaurant_id_id"), "staff_memberships", ["restaurant_id", "id"]
    )
    op.create_table(
        "staff_weeks",
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("week_start", sa.Date(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "published_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("restaurant_id", "week_start", name=op.f("pk_staff_weeks")),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_staff_weeks_restaurant_id_restaurants"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("version > 0", name=op.f("ck_staff_weeks_version_positive")),
        sa.CheckConstraint(
            "extract(isodow from week_start) = 1", name=op.f("ck_staff_weeks_starts_monday")
        ),
    )
    op.create_table(
        "staff_shifts",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("week_start", sa.Date(), nullable=False),
        sa.Column("member_id", sa.UUID(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_staff_shifts")),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "week_start"],
            ["staff_weeks.restaurant_id", "staff_weeks.week_start"],
            name=op.f("fk_staff_shifts_restaurant_id_staff_weeks"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "member_id"],
            ["staff_memberships.restaurant_id", "staff_memberships.id"],
            name=op.f("fk_staff_shifts_restaurant_id_staff_memberships"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("ends_at > starts_at", name=op.f("ck_staff_shifts_end_after_start")),
    )
    op.create_index(
        "ix_staff_shifts_restaurant_week", "staff_shifts", ["restaurant_id", "week_start"]
    )
    op.create_index(
        "ix_staff_shifts_restaurant_member",
        "staff_shifts",
        ["restaurant_id", "member_id", "starts_at"],
    )


def downgrade() -> None:
    op.execute("LOCK TABLE staff_weeks, staff_shifts IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $schedule_guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM staff_shifts) THEN
                RAISE EXCEPTION 'Cannot downgrade staff scheduling with published shifts'
                    USING ERRCODE = '55000';
            END IF;
        END;
        $schedule_guard$;
    """)
    op.drop_table("staff_shifts")
    op.drop_table("staff_weeks")
    op.drop_constraint(
        op.f("uq_staff_memberships_restaurant_id_id"), "staff_memberships", type_="unique"
    )
    op.execute(f"""
        UPDATE staff_roles SET permissions = array_remove(permissions, '{NEW_GRANT}'),
                               version = version + 1
        WHERE '{NEW_GRANT}' = ANY(permissions)
    """)
    _grants(OLD_KEYS)
