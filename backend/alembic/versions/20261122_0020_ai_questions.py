"""AI question log (SCRUM-65 part 2, ADR-0004 Rule 2).

One row per owner question to the runtime model: its business day, outcome, model calls,
tokens and cost. app/ai/usage.py counts the rows to enforce the daily question limit per
restaurant and sums the cost to stop calling at the monthly server budget. No question
text and no staff id are stored (the request audit already records who asked). Written to
match app/models.py; tests/test_schema.py checks they stay equal.

Follows 0019 (order item modifiers, SCRUM-39), main's head when this was last updated.

Revision ID: 0020
Revises: 0019
Create Date: 2026-11-22 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_questions",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column(
            "asked_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("outcome", sa.String(length=20), nullable=False),
        sa.Column("metric", sa.String(length=40), nullable=True),
        sa.Column("model_calls", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("input_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("output_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "cost_usd",
            sa.Numeric(precision=12, scale=6),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "outcome IN ('pending', 'answered', 'not_supported', 'unavailable')",
            name=op.f("ck_ai_questions_outcome_known"),
        ),
        sa.CheckConstraint(
            "model_calls BETWEEN 0 AND 3", name=op.f("ck_ai_questions_model_calls_range")
        ),
        sa.CheckConstraint(
            "input_tokens >= 0", name=op.f("ck_ai_questions_input_tokens_not_negative")
        ),
        sa.CheckConstraint(
            "output_tokens >= 0", name=op.f("ck_ai_questions_output_tokens_not_negative")
        ),
        sa.CheckConstraint("cost_usd >= 0", name=op.f("ck_ai_questions_cost_not_negative")),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_ai_questions_restaurant_id_restaurants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_questions")),
    )
    op.create_index(
        "ix_ai_questions_restaurant_id_business_date",
        "ai_questions",
        ["restaurant_id", "business_date"],
        unique=False,
    )
    op.create_index("ix_ai_questions_asked_at", "ai_questions", ["asked_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_ai_questions_asked_at", table_name="ai_questions")
    op.drop_index("ix_ai_questions_restaurant_id_business_date", table_name="ai_questions")
    op.drop_table("ai_questions")
