"""Persist explicit daily suggestion decisions and archive their audit events."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0034"
down_revision: str | None = "0033"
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
        sa.CheckConstraint(
            "(decision = 'approved' AND reason IS NULL AND "
            "execution_status IN ('manual', 'pending_integration')) OR "
            "(decision = 'declined' AND execution_status = 'not_requested')",
            name=op.f("ck_suggestion_decisions_valid_decision"),
        ),
    )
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
