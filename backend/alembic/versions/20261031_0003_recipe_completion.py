"""Recipe completion (SCRUM-43): derived allergens replace typed ones only for finished recipes.

A dish's allergens are derived from its recipe only once the recipe, and every
sub-recipe it uses, is marked complete. Until then the menu item keeps its
hand-entered labels, so a half-entered recipe can never remove a declared allergen.

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-31 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "recipes",
        sa.Column("is_complete", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("recipes", "is_complete")
