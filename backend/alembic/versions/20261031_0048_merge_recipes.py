"""Merge the existing staff and recipe migration branches without rewriting either.

Revision ID: 0048_merge_recipes
Revises: 0048, 0003
"""

revision = "0048_merge_recipes"
down_revision = ("0048", "0003")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
