"""Head chef's default preparation time per dish (SCRUM-145).

Start times on the station screens use each dish's measured preparation time. A dish
with too little history uses this default instead, and the screen marks it as an
estimate. NULL means the chef has not set one. Written to match app/models.py;
tests/test_schema.py checks they stay equal.

Numbered 0022 because 0021 is taken by an open PR (#56). It follows 0020, main's head
when this was last updated; whichever PR merges later points its ``down_revision`` at
the head merged before it.

Revision ID: 0022
Revises: 0020
Create Date: 2026-11-27 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0022"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("menu_items", sa.Column("default_prep_minutes", sa.SmallInteger()))
    op.create_check_constraint(
        op.f("ck_menu_items_default_prep_minutes_range"),
        "menu_items",
        "default_prep_minutes IS NULL OR default_prep_minutes BETWEEN 1 AND 240",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_menu_items_default_prep_minutes_range"), "menu_items", type_="check"
    )
    op.drop_column("menu_items", "default_prep_minutes")
