"""Dish unavailability periods (SCRUM-38, US-009): when, why and until when.

One row per period a dish could not be sold, opened when the kitchen marks it
unavailable and closed when it is restored, so run-outs can feed the Prep and Waste
Assistant. ``menu_items.is_available`` stays the flag ordering checks; app/availability.py
writes both together. Existing unavailable dishes get an open period with reason
``other`` so the flag and the history agree from the start. Written to match
app/models.py; tests/test_schema.py checks they stay equal.

Follows 0012 (ingredient cost changes, SCRUM-42), the head of main when this merged.
Migrations still open in other PRs point their ``down_revision`` at the head they find.

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-15 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "menu_item_unavailability",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("menu_item_id", sa.UUID(), nullable=False),
        sa.Column("reason", sa.String(length=30), nullable=False),
        sa.Column("note", sa.String(length=140), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_by", sa.UUID(), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_by", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "reason IN ('sold_out', 'missing_ingredient', 'equipment', 'other')",
            name=op.f("ck_menu_item_unavailability_reason_known"),
        ),
        sa.CheckConstraint(
            "note IS NULL OR btrim(note) <> ''",
            name=op.f("ck_menu_item_unavailability_note_not_blank"),
        ),
        sa.CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at",
            name=op.f("ck_menu_item_unavailability_ends_after_start"),
        ),
        sa.CheckConstraint(
            "ended_by IS NULL OR ended_at IS NOT NULL",
            name=op.f("ck_menu_item_unavailability_ended_by_only_when_ended"),
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "menu_item_id"],
            ["menu_items.restaurant_id", "menu_items.id"],
            name=op.f("fk_menu_item_unavailability_restaurant_id_menu_items"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["started_by"],
            ["staff_users.id"],
            name=op.f("fk_menu_item_unavailability_started_by_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["ended_by"],
            ["staff_users.id"],
            name=op.f("fk_menu_item_unavailability_ended_by_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_menu_item_unavailability")),
    )
    op.create_index(
        "uq_menu_item_unavailability_open",
        "menu_item_unavailability",
        ["restaurant_id", "menu_item_id"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.create_index(
        "ix_menu_item_unavailability_item_time",
        "menu_item_unavailability",
        ["restaurant_id", "menu_item_id", "started_at"],
        unique=False,
    )
    op.execute(
        "INSERT INTO menu_item_unavailability (restaurant_id, menu_item_id, reason) "
        "SELECT restaurant_id, id, 'other' FROM menu_items WHERE NOT is_available"
    )


def downgrade() -> None:
    op.drop_index("ix_menu_item_unavailability_item_time", table_name="menu_item_unavailability")
    op.drop_index(
        "uq_menu_item_unavailability_open",
        table_name="menu_item_unavailability",
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.drop_table("menu_item_unavailability")
