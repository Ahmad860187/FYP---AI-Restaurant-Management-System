"""Sensitive events survive a change to the ordinary log and reject destructive DML."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from scripts.seed import seed_id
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
    assert client.get(BASE + "/staff/memberships").status_code == 200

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
    [read] = [
        event
        for event in events
        if event["action"] == "staff.memberships.read" and event["target"] == member["id"]
    ]
    assert read["detail"] is None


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
