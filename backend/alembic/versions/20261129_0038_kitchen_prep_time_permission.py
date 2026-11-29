"""Give the default Head Chef role control over dish prep-time defaults (SCRUM-145)."""

from collections.abc import Sequence

from alembic import op

revision: str = "0038"
down_revision: str | None = "0036"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KEYS = (
    "'discounts.apply','orders.void','payments.refund','menu.prices.update',"
    "'reports.read','orders.read','orders.create','kitchen.read','kitchen.update',"
    "'staff.schedule.manage','staff.payroll.read','menu.recipes.manage'"
)
GRANT = "kitchen.prep_time.manage"
OLD_HEAD_CHEF = "ARRAY['kitchen.read','kitchen.update','menu.recipes.manage']::varchar[]"


def _replace_constraint(keys: str) -> None:
    name = op.f("ck_staff_roles_permissions_known")
    op.drop_constraint(name, "staff_roles", type_="check")
    op.create_check_constraint(name, "staff_roles", f"permissions <@ ARRAY[{keys}]::varchar[]")


def upgrade() -> None:
    _replace_constraint(f"{OLD_KEYS},'{GRANT}'")
    op.execute(f"""
        UPDATE staff_roles
        SET permissions = array_append(permissions, '{GRANT}'), version = version + 1
        WHERE name = 'Head Chef'
          AND permissions @> {OLD_HEAD_CHEF} AND permissions <@ {OLD_HEAD_CHEF}
    """)


def downgrade() -> None:
    """Remove the prep-time permission from every role, including grants made by the owner."""
    op.execute(f"""
        UPDATE staff_roles
        SET permissions = array_remove(permissions, '{GRANT}'), version = version + 1
        WHERE '{GRANT}' = ANY(permissions)
    """)
    _replace_constraint(OLD_KEYS)
