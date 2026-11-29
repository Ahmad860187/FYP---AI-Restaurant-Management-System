"""SCRUM-145: start times so a table's dishes are ready together, against PostgreSQL."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.kitchen_timing import MIN_SAMPLES
from app.models import MenuItem, StaffAudit
from app.permissions import PREP_TIME_MANAGE
from app.schemas.kitchen import kitchen_event_adapter
from scripts.seed import seed_id
from tests.conftest import reset_demo_rows
from tests.test_kitchen_live import station, ws_path
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api

HUMMUS = str(seed_id("menu:hummus"))
CHICKEN = str(seed_id("menu:chicken"))


def place(client, *items, table="T1"):
    response = client.post(
        BASE + "/orders",
        headers={"Idempotency-Key": str(uuid4())},
        json={
            "channel": "dine_in",
            "table_label": table,
            "lines": [{"menu_item_id": item, "quantity": 1} for item in items],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def advance(client, line_id, *states):
    for state in states:
        response = client.patch(BASE + f"/order-lines/{line_id}", json={"status": state})
        assert response.status_code == 200, response.text


def history(client, engine, item, minutes, count=MIN_SAMPLES):
    """`count` past preparations of `item`, each taking `minutes` from start to ready."""
    for _ in range(count):
        line = place(client, item)["lines"][0]["id"]
        advance(client, line, "preparing", "ready", "served")
        with Session(engine) as session:
            session.execute(
                text(
                    "UPDATE order_item_status_events ready SET changed_at ="
                    " started.changed_at + make_interval(mins => :minutes)"
                    " FROM order_item_status_events started"
                    " WHERE ready.order_item_id = :line AND started.order_item_id = :line"
                    " AND ready.to_status = 'ready' AND started.to_status = 'preparing'"
                ),
                {"minutes": minutes, "line": line},
            )
            session.commit()


def queued_line(client, station_id, order_id):
    queue = client.get(BASE + f"/stations/{station_id}/queue").json()
    ticket = next(t for t in queue["tickets"] if t["order_id"] == order_id)
    return ticket["lines"][0], datetime.fromisoformat(queue["generated_at"])


def minutes_from(moment, start_at):
    return (datetime.fromisoformat(start_at) - moment) / timedelta(minutes=1)


def test_measured_times_plan_starts_so_the_order_is_ready_together(staff_api):
    client, engine = staff_api
    login(client)
    history(client, engine, HUMMUS, 4)
    history(client, engine, CHICKEN, 12)
    cold, grill = station(client, "Cold mezze"), station(client, "Grill")

    order = place(client, HUMMUS, CHICKEN)
    hummus, at = queued_line(client, cold, order["id"])
    chicken, _ = queued_line(client, grill, order["id"])

    # AC1: chicken (12 min) starts now; hummus (4 min) waits 8 minutes, so both finish together.
    assert not hummus["start_time_estimated"] and not chicken["start_time_estimated"]
    assert abs(minutes_from(at, chicken["start_at"])) < 0.2
    assert abs(minutes_from(at, hummus["start_at"]) - 8) < 0.2


def test_a_late_start_moves_the_other_start_times_and_tells_their_station(staff_api):
    client, engine = staff_api
    login(client)
    history(client, engine, HUMMUS, 4)
    history(client, engine, CHICKEN, 12)
    cold = station(client, "Cold mezze")
    order = place(client, HUMMUS, CHICKEN)
    chicken_line = next(line["id"] for line in order["lines"] if line["menu_item_id"] == CHICKEN)

    with client.websocket_connect(ws_path(cold)) as cold_ws:
        advance(client, chicken_line, "preparing")
        # AC2: the cold station hears of the grill's start, so its screen reloads at once.
        event = kitchen_event_adapter.validate_python(cold_ws.receive_json())
        assert event.order_line_id == UUID(chicken_line)
        assert event.status.value == "preparing"

    # The grill started 3 minutes ago: chicken is ready in 9 minutes, so hummus starts in 5.
    with Session(engine) as session:
        session.execute(
            text("UPDATE order_items SET status_changed_at = :at WHERE id = :line"),
            {"at": datetime.now(UTC) - timedelta(minutes=3), "line": chicken_line},
        )
        session.commit()
    hummus, at = queued_line(client, cold, order["id"])
    assert abs(minutes_from(at, hummus["start_at"]) - 5) < 0.2

    # AC4: advice only, one touch still starts the hummus at once.
    advance(client, hummus["order_line_id"], "preparing")
    hummus, _ = queued_line(client, cold, order["id"])
    assert hummus["status"] == "preparing" and hummus["start_at"] is None


def test_too_little_history_uses_the_chefs_default_and_says_it_is_an_estimate(staff_api):
    client, engine = staff_api
    login(client)
    history(client, engine, CHICKEN, 12)
    history(client, engine, HUMMUS, 4, count=MIN_SAMPLES - 1)
    cold = station(client, "Cold mezze")

    # AC3: hummus has 4 records, one too few, so the 10-minute fallback is used: it starts
    # 2 minutes in, after the 12-minute chicken has started.
    order = place(client, HUMMUS, CHICKEN)
    hummus, at = queued_line(client, cold, order["id"])
    assert hummus["start_time_estimated"]
    assert abs(minutes_from(at, hummus["start_at"]) - 2) < 0.2

    # The head chef sets hummus to 3 minutes: it now starts 9 minutes in, still an estimate.
    enroll(client, "Head Chef")
    actor = login(client, "test.waiter").json()["user_id"]
    path = BASE + f"/menu-items/{HUMMUS}/default-prep-time"
    response = client.put(path, json={"minutes": 3})
    assert response.status_code == 200, response.text
    assert response.json() == {"menu_item_id": HUMMUS, "minutes": 3}
    with Session(engine) as session:
        event = session.scalars(
            select(StaffAudit).where(StaffAudit.action == PREP_TIME_MANAGE)
        ).one()
        assert (str(event.actor_id), event.target, event.outcome) == (actor, HUMMUS, "allowed")
    hummus, at = queued_line(client, cold, order["id"])
    assert hummus["start_time_estimated"]
    assert abs(minutes_from(at, hummus["start_at"]) - 9) < 0.2

    for bad in (0, 241, 2.5, "3"):
        assert client.put(path, json={"minutes": bad}).status_code == 422
    assert client.put(path, json={}).status_code == 422
    missing = BASE + f"/menu-items/{uuid4()}/default-prep-time"
    assert client.put(missing, json={"minutes": 3}).json()["code"] == "menu_item_not_found"
    cleared = client.put(path, json={"minutes": None})
    assert cleared.status_code == 200 and cleared.json()["minutes"] is None


@pytest.fixture
def prep_permission_api(staff_api):
    """Remove the committed orders and prep defaults after each permission case."""
    _, engine = staff_api
    try:
        yield staff_api
    finally:
        with engine.begin() as connection:
            reset_demo_rows(connection)


@pytest.mark.parametrize(
    ("role_name", "start_status"), [("Kitchen", 200), ("Manager", 200), ("Waiter", 403)]
)
def test_kitchen_updates_do_not_grant_prep_time_edits(prep_permission_api, role_name, start_status):
    client, engine = prep_permission_api
    login(client)
    path = BASE + f"/menu-items/{HUMMUS}/default-prep-time"
    assert client.put(path, json={"minutes": 7}).status_code == 200  # owner access
    line = place(client, HUMMUS)["lines"][0]["id"]
    enroll(client, role_name)
    login(client, "test.waiter")

    response = client.put(path, json={"minutes": 3})
    assert response.status_code == 403 and response.json()["code"] == "permission_denied"
    with Session(engine) as session:
        assert session.get(MenuItem, UUID(HUMMUS)).default_prep_minutes == 7
    advance_route = BASE + f"/order-lines/{line}"
    assert client.patch(advance_route, json={"status": "preparing"}).status_code == start_status
