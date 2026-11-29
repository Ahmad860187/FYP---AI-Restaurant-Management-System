"""Persist explicit daily suggestion decisions and archive their audit events."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0037"
down_revision: str | None = "0036"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "suggestion_decisions",
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("decision", sa.String(8), nullable=False),
        sa.Column("execution_status", sa.String(20), nullable=False),
        sa.Column("price_approval_id", sa.UUID()),
        sa.Column("reason", sa.String(240)),
        sa.Column("proposal", JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint(
            "restaurant_id", "fingerprint", name=op.f("pk_suggestion_decisions")
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            ondelete="CASCADE",
            name=op.f("fk_suggestion_decisions_restaurant_id_restaurants"),
        ),
        sa.ForeignKeyConstraint(
            ["price_approval_id"],
            ["price_change_approvals.id"],
            ondelete="RESTRICT",
            name=op.f("fk_suggestion_decisions_price_approval_id_price_change_approvals"),
        ),
        sa.UniqueConstraint(
            "price_approval_id", name=op.f("uq_suggestion_decisions_price_approval_id")
        ),
        sa.CheckConstraint(
            "(decision = 'approved' AND reason IS NULL AND "
            "((execution_status = 'manual' AND price_approval_id IS NULL) OR "
            "(execution_status = 'applied' AND price_approval_id IS NOT NULL))) OR "
            "(decision = 'declined' AND execution_status = 'not_requested' "
            "AND price_approval_id IS NULL)",
            name=op.f("ck_suggestion_decisions_valid_decision"),
        ),
    )
    op.execute("""
        CREATE FUNCTION reject_suggestion_decision_changes() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Daily suggestion decisions are append-only' USING ERRCODE = '55000';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER suggestion_decisions_append_only
        BEFORE UPDATE OR DELETE ON suggestion_decisions FOR EACH ROW
        EXECUTE FUNCTION reject_suggestion_decision_changes()
    """)
    op.execute("""
        CREATE TRIGGER archive_suggestion_decision
        AFTER INSERT ON staff_access_events FOR EACH ROW
        WHEN (NEW.outcome = 'allowed' AND NEW.action = 'suggestions.decide')
        EXECUTE FUNCTION archive_sensitive_staff_event()
    """)


def downgrade() -> None:
    op.execute("LOCK TABLE suggestion_decisions IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $suggestion_guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM suggestion_decisions) THEN
                RAISE EXCEPTION 'Cannot downgrade with daily suggestion decisions recorded'
                    USING ERRCODE = '55000';
            END IF;
        END;
        $suggestion_guard$;
    """)
    op.execute("DROP TRIGGER archive_suggestion_decision ON staff_access_events")
    op.drop_table("suggestion_decisions")
    op.execute("DROP FUNCTION reject_suggestion_decision_changes()")
