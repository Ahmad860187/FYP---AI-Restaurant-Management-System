"""Allow staff to manage recipes and retire modifiers without deleting order history."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KEYS = (
    "'discounts.apply','orders.void','payments.refund','menu.prices.update',"
    "'reports.read','orders.read','orders.create','kitchen.read','kitchen.update',"
    "'staff.schedule.manage','staff.payroll.read'"
)
GRANT = "menu.recipes.manage"


def _set_grants(keys: str) -> None:
    name = op.f("ck_staff_roles_permissions_known")
    op.drop_constraint(name, "staff_roles", type_="check")
    op.create_check_constraint(name, "staff_roles", f"permissions <@ ARRAY[{keys}]::varchar[]")


def upgrade() -> None:
    _set_grants(f"{OLD_KEYS},'{GRANT}'")
    op.execute(
        f"""
        INSERT INTO staff_roles (restaurant_id, name, permissions)
        SELECT id, 'Head Chef', ARRAY['kitchen.read','kitchen.update','{GRANT}']::varchar[]
        FROM restaurants
        WHERE EXISTS (
            SELECT 1 FROM staff_memberships
            WHERE restaurant_id = restaurants.id AND is_owner
        )
        ON CONFLICT (restaurant_id, name) DO NOTHING
        """
    )
    op.execute(
        f"UPDATE staff_roles SET permissions = array_append(permissions, '{GRANT}'), "
        "version = version + 1 WHERE name IN ('Manager', 'Head Chef') "
        f"AND NOT ('{GRANT}' = ANY(permissions))"
    )
    for table in ("recipes", "modifiers"):
        op.add_column(table, sa.Column("version", sa.Integer(), server_default="1", nullable=False))
    op.add_column(
        "modifiers",
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
    )


def downgrade() -> None:
    op.execute("LOCK TABLE modifiers IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $modifier_guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM modifiers WHERE NOT is_active) THEN
                RAISE EXCEPTION 'Cannot downgrade while modifiers are inactive'
                    USING ERRCODE = '55000';
            END IF;
        END;
        $modifier_guard$;
    """)
    op.drop_column("modifiers", "is_active")
    for table in ("modifiers", "recipes"):
        op.drop_column(table, "version")
    op.execute(
        f"UPDATE staff_roles SET permissions = array_remove(permissions, '{GRANT}'), "
        f"version = version + 1 WHERE '{GRANT}' = ANY(permissions)"
    )
    _set_grants(OLD_KEYS)
