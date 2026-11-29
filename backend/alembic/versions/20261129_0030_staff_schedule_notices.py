"""Track schedule updates and acknowledgements per employee (SCRUM-50)."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0030"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "staff_schedule_notices",
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("member_id", sa.UUID(), nullable=False),
        sa.Column("week_start", sa.Date(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("seen_version", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.PrimaryKeyConstraint(
            "restaurant_id", "member_id", "week_start", name=op.f("pk_staff_schedule_notices")
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "week_start"],
            ["staff_weeks.restaurant_id", "staff_weeks.week_start"],
            name=op.f("fk_staff_schedule_notices_restaurant_id_staff_weeks"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "member_id"],
            ["staff_memberships.restaurant_id", "staff_memberships.id"],
            name=op.f("fk_staff_schedule_notices_restaurant_id_staff_memberships"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "version > 0 AND seen_version >= 0 AND seen_version <= version",
            name=op.f("ck_staff_schedule_notices_valid_versions"),
        ),
    )
    op.execute("""
        INSERT INTO staff_schedule_notices (restaurant_id, member_id, week_start, version)
        SELECT DISTINCT shift.restaurant_id, shift.member_id, shift.week_start, week.version
        FROM staff_shifts shift JOIN staff_weeks week
        ON (week.restaurant_id, week.week_start) = (shift.restaurant_id, shift.week_start)
    """)


def downgrade() -> None:
    op.drop_table("staff_schedule_notices")
