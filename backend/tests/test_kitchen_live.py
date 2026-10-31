"""Kitchen push and real staff actions against PostgreSQL."""

from time import monotonic
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from app.kitchen_live import hub
from app.models import OrderItemStatusEvent, StaffMember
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


def test_push_routes_only_station_lines_and_real_one_touch_records_time(staff_api):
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
                {"menu_item_id": str(seed_id("menu:chicken")), "quantity": 1},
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
        line_id = str(cold_event.ticket.lines[0].order_line_id)
        before = None
        for state in ["preparing", "ready", "served"]:
            response = client.patch(BASE + f"/order-lines/{line_id}", json={"status": state})
            assert response.status_code == 200, response.text
            event = kitchen_event_adapter.validate_python(cold_ws.receive_json())
            assert event.status.value == state
            assert (
                event.occurred_at.isoformat().replace("+00:00", "Z")
                == response.json()["updated_at"]
            )
            if before:
                assert event.occurred_at > before
            before = event.occurred_at
        replay = client.patch(BASE + f"/order-lines/{line_id}", json={"status": "served"})
        assert replay.status_code == 200
        with Session(engine) as session:
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(OrderItemStatusEvent)
                    .where(OrderItemStatusEvent.order_item_id == line_id)
                )
                == 4
            )
        assert all(
            str(line["order_line_id"]) != line_id
            for t in client.get(BASE + f"/stations/{cold}/queue").json()["tickets"]
            for line in t["lines"]
        )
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
