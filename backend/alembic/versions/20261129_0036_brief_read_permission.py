"""A narrow permission for the pre-shift brief (SCRUM-88).

The brief used to need ``reports.read``, which also opens every owner report, so the
default Kitchen role (the head chef of SCRUM-88) could not see its price rises. This adds
``brief.read`` and grants it to the Kitchen, Head Chef and Manager roles and to every
role that can already read reports, so nobody who sees the brief today loses it.

Renumber on merge: Sidra's #81 (price change approvals) also adds a 0036 on 0035;
whichever of the two merges later moves to 0037.

Revision ID: 0036
Revises: 0035
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KEYS = (
    "'discounts.apply','orders.void','payments.refund','menu.prices.update','reports.read',"
    "'orders.read','orders.create','kitchen.read','kitchen.update','staff.schedule.manage',"
    "'staff.payroll.read','menu.recipes.manage'"
)
NEW_GRANT = "brief.read"


def _grants(keys: str) -> None:
    name = op.f("ck_staff_roles_permissions_known")
    op.drop_constraint(name, "staff_roles", type_="check")
    op.create_check_constraint(name, "staff_roles", f"permissions <@ ARRAY[{keys}]::varchar[]")


def upgrade() -> None:
    _grants(f"{OLD_KEYS},'{NEW_GRANT}'")
    op.execute(f"""
        UPDATE staff_roles SET permissions = array_append(permissions, '{NEW_GRANT}'),
                               version = version + 1
        WHERE (name IN ('Kitchen', 'Head Chef', 'Manager') OR 'reports.read' = ANY(permissions))
          AND NOT ('{NEW_GRANT}' = ANY(permissions))
    """)


def downgrade() -> None:
    op.execute(f"""
        UPDATE staff_roles SET permissions = array_remove(permissions, '{NEW_GRANT}'),
                               version = version + 1
        WHERE '{NEW_GRANT}' = ANY(permissions)
    """)
    _grants(OLD_KEYS)
