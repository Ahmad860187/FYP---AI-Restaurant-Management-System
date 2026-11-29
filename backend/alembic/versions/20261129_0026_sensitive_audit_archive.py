"""Archive sensitive staff events in an append-only table (SCRUM-123).

Revision ID: 0026
Revises: 0025
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SENSITIVE_ACTIONS = """
    'menu.prices.update', 'discounts.apply', 'staff.grants', 'staff.enroll',
    'staff.membership', 'staff.memberships.read', 'exchange_rate.update',
    'staff.schedule.read', 'staff.schedule.publish'
"""
AUDIT_COLUMNS = "id, restaurant_id, actor_id, action, outcome, target, detail, created_at"


def upgrade() -> None:
    # Retain tenant and actor IDs when source tables are archived or reset.
    op.execute("CREATE TABLE staff_sensitive_events (LIKE staff_access_events INCLUDING DEFAULTS)")
    op.create_primary_key(op.f("pk_staff_sensitive_events"), "staff_sensitive_events", ["id"])
    op.create_index(
        "ix_staff_sensitive_events_tenant_time",
        "staff_sensitive_events",
        ["restaurant_id", "created_at"],
    )
    op.execute(f"""
        CREATE FUNCTION archive_sensitive_staff_event() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            INSERT INTO public.staff_sensitive_events ({AUDIT_COLUMNS})
            VALUES (NEW.id, NEW.restaurant_id, NEW.actor_id, NEW.action,
                    NEW.outcome, NEW.target, NEW.detail, now());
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
    op.execute("REVOKE EXECUTE ON FUNCTION archive_sensitive_staff_event() FROM PUBLIC")
    op.execute(f"""
        INSERT INTO staff_sensitive_events ({AUDIT_COLUMNS})
        SELECT {AUDIT_COLUMNS} FROM staff_access_events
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
    op.execute("""
        CREATE TRIGGER reject_staff_event_reclassification
        BEFORE UPDATE OF action, outcome ON staff_access_events FOR EACH ROW
        WHEN (OLD.action IS DISTINCT FROM NEW.action OR OLD.outcome IS DISTINCT FROM NEW.outcome)
        EXECUTE FUNCTION reject_sensitive_staff_event_edits()
    """)


def downgrade() -> None:
    op.execute("LOCK TABLE staff_sensitive_events IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM staff_sensitive_events) THEN
                RAISE EXCEPTION 'Cannot downgrade: sensitive audit records must be retained.'
                USING ERRCODE = '55000';
            END IF;
        END;
        $$;
    """)
    op.execute("DROP TRIGGER reject_staff_event_reclassification ON staff_access_events")
    op.execute("DROP TRIGGER archive_sensitive_staff_event ON staff_access_events")
    op.execute("DROP FUNCTION archive_sensitive_staff_event()")
    op.drop_table("staff_sensitive_events")
    op.execute("DROP FUNCTION reject_sensitive_staff_event_edits()")
