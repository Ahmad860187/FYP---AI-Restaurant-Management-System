"""Archive sensitive staff events in an append-only table (SCRUM-123)."""

from collections.abc import Sequence

from alembic import op

revision: str = "0026"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SENSITIVE_ACTIONS = """
    'menu.prices.update', 'discounts.apply', 'staff.grants', 'staff.enroll',
    'staff.membership', 'staff.memberships.read', 'orders.void', 'payments.refund'
"""


def upgrade() -> None:
    # Retain tenant and actor IDs when source tables are archived or reset.
    op.execute(
        "CREATE TABLE staff_sensitive_events (LIKE staff_access_events INCLUDING DEFAULTS)"
    )
    op.create_primary_key(op.f("pk_staff_sensitive_events"), "staff_sensitive_events", ["id"])
    op.create_index(
        "ix_staff_sensitive_events_tenant_time",
        "staff_sensitive_events",
        ["restaurant_id", "created_at"],
    )
    op.execute("""
        CREATE FUNCTION archive_sensitive_staff_event() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO staff_sensitive_events SELECT NEW.*;
            RETURN NEW;
        END;
        $$
    """)
    # Installing the trigger locks writers until the transaction (including backfill) commits.
    op.execute(f"""
        CREATE TRIGGER archive_sensitive_staff_event
        AFTER INSERT ON staff_access_events FOR EACH ROW
        WHEN (NEW.outcome = 'allowed' AND NEW.action IN ({SENSITIVE_ACTIONS}))
        EXECUTE FUNCTION archive_sensitive_staff_event()
    """)
    op.execute(f"""
        INSERT INTO staff_sensitive_events
        SELECT * FROM staff_access_events
        WHERE outcome = 'allowed' AND action IN ({SENSITIVE_ACTIONS})
    """)
    op.execute("""
        CREATE FUNCTION reject_sensitive_staff_event_edits() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Sensitive audit events are append-only' USING ERRCODE = '55000';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER reject_sensitive_staff_event_edits
        BEFORE UPDATE OR DELETE OR TRUNCATE ON staff_sensitive_events FOR EACH STATEMENT
        EXECUTE FUNCTION reject_sensitive_staff_event_edits()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER archive_sensitive_staff_event ON staff_access_events")
    op.execute("DROP FUNCTION archive_sensitive_staff_event()")
    op.drop_table("staff_sensitive_events")
    op.execute("DROP FUNCTION reject_sensitive_staff_event_edits()")
