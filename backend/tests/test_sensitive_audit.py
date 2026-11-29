"""Sensitive events survive a change to the ordinary log and reject destructive DML."""

import json
from decimal import Decimal
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from scripts.migrate_database import grant_runtime_access
from scripts.seed import seed_id
from tests.conftest import alembic_config
from tests.test_bills import discount, place_order, reason_id
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api


def test_sensitive_values_and_reads_are_archived(staff_api):
    client, engine = staff_api
    actor_id = login(client).json()["user_id"]
    role, member = enroll(client)
    grants = client.put(
        BASE + f"/staff/roles/{role['id']}/permissions",
        json={"version": role["version"], "permissions": ["menu.prices.update"]},
    )
    assert grants.status_code == 200, grants.text
    membership_list = client.get(BASE + "/staff/memberships")
    assert membership_list.status_code == 200

    price_url = BASE + f"/menu-items/{seed_id('menu:hummus')}/price"
    price = client.put(price_url, json={"amount": "7.00"})
    assert price.status_code == 200, price.text
    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM staff_access_events WHERE actor_id = :actor AND action = :action"),
            {"actor": actor_id, "action": "menu.prices.update"},
        )

    response = client.get(BASE + "/staff/access-events")
    assert response.status_code == 200, response.text
    events = [event for event in response.json() if event["actor_id"] == actor_id]
    [price_event] = [event for event in events if event["action"] == "menu.prices.update"]
    assert json.loads(price_event["detail"]) == {"before": "6.50", "after": "7.00"}
    assert price_event["created_at"]
    [permission] = [event for event in events if event["action"] == "staff.grants"]
    assert json.loads(permission["detail"]) == {
        "before": role["permissions"],
        "after": ["menu.prices.update"],
    }
    [read] = [event for event in events if event["action"] == "staff.memberships.read"]
    captured = json.loads(read["detail"])["members"]
    assert member["id"] in captured
    assert captured == [person["id"] for person in membership_list.json()]


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE staff_sensitive_events SET detail = NULL",
        "DELETE FROM staff_sensitive_events",
        "TRUNCATE staff_sensitive_events",
    ],
)
def test_archive_blocks_changes(connection, sql):
    with pytest.raises(DBAPIError) as error, connection.begin_nested():
        connection.execute(text(sql))
    assert error.value.orig.sqlstate == "55000"


def test_runtime_records_events_without_owning_the_archive(connection):
    grant_runtime_access(connection, "synthetic-runtime-test")
    connection.execute(text("SET LOCAL ROLE restaurant_runtime"))
    event_id = connection.scalar(
        text("""
            INSERT INTO staff_access_events (action, outcome, created_at)
            VALUES ('staff.grants', 'allowed', now() - interval '1 year') RETURNING id
        """)
    )
    assert (
        connection.scalar(
            text(
                "SELECT action FROM staff_sensitive_events WHERE id = :id AND created_at = now()"
            ),
            {"id": event_id},
        )
        == "staff.grants"
    )
    assert connection.execute(
        text("""
            SELECT rol.rolsuper, tab.relowner = rol.oid,
                   has_table_privilege(
                       current_user, tab.oid, 'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER'
                   ),
                   has_function_privilege(
                       current_user, 'archive_sensitive_staff_event()', 'EXECUTE'
                   )
            FROM pg_roles rol, pg_class tab
            WHERE rol.rolname = current_user AND tab.oid = 'staff_sensitive_events'::regclass
        """)
    ).one() == (False, False, False, False)


def test_downgrade_preserves_recorded_history(connection):
    connection.execute(
        text("INSERT INTO staff_access_events (action, outcome) VALUES ('staff.grants', 'allowed')")
    )
    scripts = ScriptDirectory.from_config(alembic_config(""))
    migration = scripts.get_revision("0026").module
    with (
        pytest.raises(DBAPIError, match="sensitive audit records must be retained"),
        connection.begin_nested(),
        Operations.context(MigrationContext.configure(connection)),
    ):
        migration.downgrade()
    assert connection.scalar(text("SELECT count(*) FROM staff_sensitive_events")) >= 1


def test_exchange_rate_audit_records_only_changes(staff_api):
    client, _ = staff_api
    actor = login(client).json()["user_id"]
    current = client.get(BASE + "/exchange-rate")
    rate = current.json()["lbp_per_usd"] if current.status_code == 200 else None
    body = {"lbp_per_usd": "91320"}
    assert client.put(BASE + "/exchange-rate", json=body).status_code == 200
    assert client.put(BASE + "/exchange-rate", json=body).status_code == 200
    [entry] = [
        event
        for event in client.get(BASE + "/staff/access-events").json()
        if event["action"] == "exchange_rate.update"
    ]
    assert entry["actor_id"] == actor
    detail = json.loads(entry["detail"])
    assert Decimal(detail["before"]) == Decimal(rate)
    assert Decimal(detail["after"]) == Decimal("91320")


def test_discount_retry_records_original_value_once(staff_api):
    client, _ = staff_api
    login(client)
    order_id = place_order(client, ("lemonade", 1))
    body = {"reason_id": reason_id(), "amount": "1.00"}
    key = uuid4()
    assert discount(client, order_id, body, key).status_code == 201
    assert discount(client, order_id, body, key).status_code == 200
    events = client.get(BASE + "/staff/access-events").json()
    [entry] = [
        event
        for event in events
        if event["action"] == "discounts.apply" and event["target"] == order_id
    ]
    assert json.loads(entry["detail"]) == {
        "before": {"amount": "0.00", "currency": "USD"},
        "after": {"amount": "1.00", "currency": "USD"},
    }
