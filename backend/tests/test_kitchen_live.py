"""Kitchen push and real staff actions against PostgreSQL."""

from time import monotonic
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from app.kitchen_live import hub
from app.models import StaffMember
from app.schemas.kitchen import kitchen_event_adapter
from scripts.seed import RESTAURANT_ID, seed_id
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api


def station(client, name):
    return next(s["id"] for s in client.get(BASE + "/stations").json() if s["name"] == name)


def ws_path(station_id):
    return f"/ws/v1/restaurants/{RESTAURANT_ID}/stations/{station_id}"


def test_websocket_rejects_anonymous_wrong_origin_and_missing_station(staff_api):
    client, _ = staff_api
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(ws_path(uuid4())):
            pass
    login(client)
    cold = station(client, "Cold mezze")
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(ws_path(cold), headers={"Origin": "https://foreign.invalid"}):
            pass
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(ws_path(uuid4())):
            pass


def test_dispatch_routes_only_station_lines_after_commit(staff_api):
    client, engine = staff_api
    login(client)
    cold = station(client, "Cold mezze")
    grill = station(client, "Grill")
    with (
        client.websocket_connect(ws_path(cold)) as cold_ws,
        client.websocket_connect(ws_path(grill)) as grill_ws,
    ):
        key = str(uuid4())
        payload = {
            "channel": "dine_in",
            "table_label": "LIVE",
            "lines": [
                {"menu_item_id": str(seed_id("menu:hummus")), "quantity": 2, "notes": "No garlic"},
                {
                    "menu_item_id": str(seed_id("menu:chicken")),
                    "quantity": 1,
                    "allergen_requirements": ["Peanuts"],
                },
            ],
        }
        start = monotonic()
        order = client.post(BASE + "/orders", headers={"Idempotency-Key": key}, json=payload)
        assert order.status_code == 201, order.text
        cold_event = kitchen_event_adapter.validate_python(cold_ws.receive_json())
        grill_event = kitchen_event_adapter.validate_python(grill_ws.receive_json())
        assert monotonic() - start < 3
        assert [line.name for line in cold_event.ticket.lines] == ["Hummus & warm pita"]
        assert [line.name for line in grill_event.ticket.lines] == ["Lemon herb chicken"]
        assert cold_event.ticket.lines[0].allergens == ["Sesame", "Wheat"]
        assert cold_event.ticket.lines[0].allergen_requirements == []
        assert grill_event.ticket.lines[0].allergen_requirements == ["Peanuts"]
        # A separate session sees the committed order before notification delivery.
        from app.models import Order

        with Session(engine) as session:
            assert session.get(Order, order.json()["id"]) is not None
        assert (
            client.post(
                BASE + "/orders", headers={"Idempotency-Key": key}, json=payload
            ).status_code
            == 200
        )
    assert not hub.rooms


def test_live_connection_closes_after_membership_disable(staff_api):
    client, engine = staff_api
    login(client)
    _, member = enroll(client, "Kitchen")
    login(client, "test.waiter")
    cold = station(client, "Cold mezze")
    with client.websocket_connect(ws_path(cold)) as ws:
        with Session(engine) as session:
            session.get(StaffMember, member["id"]).active = False
            session.commit()
        assert ws.receive()["code"] == 1008
    assert not hub.rooms


def test_dispatch_reads_only_the_new_order_not_the_station_backlog(staff_api, monkeypatch):
    from app import ordering

    client, _ = staff_api
    original = ordering.get_station_queue
    reads = []

    def scoped_queue(session, restaurant, station_id, *, order_id=None):
        result = original(session, restaurant, station_id, order_id=order_id)
        reads.append((order_id, [ticket.order_id for ticket in result.tickets]))
        return result

    monkeypatch.setattr(ordering, "get_station_queue", scoped_queue)
    response = client.post(
        BASE + "/orders",
        headers={"Idempotency-Key": str(uuid4())},
        json={
            "channel": "takeaway",
            "lines": [
                {"menu_item_id": str(seed_id("menu:hummus")), "quantity": 1},
                {"menu_item_id": str(seed_id("menu:chicken")), "quantity": 1},
            ],
        },
    )
    assert response.status_code == 201
    from uuid import UUID

    new_id = UUID(response.json()["id"])
    # The seed includes an existing ticket; neither station read should load it.
    assert len(reads) == 2
    assert all(order_id == new_id and tickets == [new_id] for order_id, tickets in reads)


def test_notification_failure_does_not_fail_or_duplicate_a_committed_order(staff_api, monkeypatch):
    client, _ = staff_api

    def unavailable(*args):
        raise RuntimeError("Synthetic notification failure")

    monkeypatch.setattr(hub, "publish", unavailable)
    key = str(uuid4())
    body = {
        "channel": "takeaway",
        "lines": [{"menu_item_id": str(seed_id("menu:hummus")), "quantity": 1}],
    }
    response = client.post(BASE + "/orders", headers={"Idempotency-Key": key}, json=body)
    assert response.status_code == 201
    order_id = response.json()["id"]
    assert (
        client.get(BASE + "/orders/" + order_id, headers={"Order-Receipt-Key": key}).status_code
        == 200
    )
    replay = client.post(BASE + "/orders", headers={"Idempotency-Key": key}, json=body)
    assert replay.status_code == 200 and replay.json()["id"] == order_id
