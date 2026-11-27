"""SCRUM-105: warn the manager on duty about a deteriorating table, against PostgreSQL."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models import Order, OrderItem, OrderItemStatusEvent, ServiceAlert
from app.service_alerts import MIN_SAMPLES
from scripts.seed import RESTAURANT_ID, seed_id
from tests.test_kitchen_live import station
from tests.test_staff_access import BASE, PASSWORD, enroll, login
from tests.test_staff_access import staff_api as staff_api

HUMMUS = seed_id("menu:hummus")


def served_history(engine, station_id, count=MIN_SAMPLES, minutes=15):
    """`count` past hummus orders, each served `minutes` after it was ordered."""
    start = datetime.now(UTC) - timedelta(days=3)
    with Session(engine) as session:
        # Serve the seed's open lines, so each test controls which tables are open.
        session.execute(OrderItem.__table__.update().values(status="served"))
        for n in range(count):
            ordered = start + timedelta(minutes=30 * n)
            order = Order(
                id=uuid4(),
                restaurant_id=RESTAURANT_ID,
                idempotency_key=uuid4(),
                request_hash="b" * 64,
                channel="dine_in",
                table_label=f"H{n}",
                business_date=date(2001, 1, 1) + timedelta(days=n),
                display_number=1,
                currency="USD",
                created_at=ordered,
            )
            session.add(order)
            session.flush()
            line = OrderItem(
                id=uuid4(),
                restaurant_id=RESTAURANT_ID,
                order_id=order.id,
                menu_item_id=HUMMUS,
                station_id=station_id,
                item_name="Hummus & warm pita",
                quantity=1,
                unit_price=Decimal("6.50"),
                currency="USD",
                status="served",
                status_changed_at=ordered + timedelta(minutes=minutes),
                created_at=ordered,
            )
            session.add(line)
            session.flush()
            for before, after, at in (
                (None, "queued", 0),
                ("queued", "preparing", 1),
                ("preparing", "ready", minutes - 1),
                ("ready", "served", minutes),
            ):
                session.add(
                    OrderItemStatusEvent(
                        restaurant_id=RESTAURANT_ID,
                        order_item_id=line.id,
                        from_status=before,
                        to_status=after,
                        changed_at=ordered + timedelta(minutes=at),
                    )
                )
        session.commit()


def place(client, table, minutes_ago, channel="dine_in"):
    body = {"channel": channel, "lines": [{"menu_item_id": str(HUMMUS), "quantity": 1}]}
    if channel == "dine_in":
        body["table_label"] = table
    response = client.post(BASE + "/orders", headers={"Idempotency-Key": str(uuid4())}, json=body)
    assert response.status_code == 201, response.text
    order = response.json()
    return order, minutes_ago


def backdate(engine, *orders):
    with Session(engine) as session:
        for order, minutes_ago in orders:
            session.execute(
                text("UPDATE orders SET created_at = :at WHERE id = :id"),
                {"at": datetime.now(UTC) - timedelta(minutes=minutes_ago), "id": order["id"]},
            )
        session.commit()


def alerts(client):
    response = client.get(BASE + "/service-alerts")
    assert response.status_code == 200, response.text
    return response.json()


def test_a_table_beyond_its_normal_range_is_one_short_warning(staff_api):
    client, engine = staff_api
    login(client)
    served_history(engine, station(client, "Cold mezze"))
    backdate(engine, place(client, "T4", 25), place(client, "T5", 5))

    first = alerts(client)
    assert first["learning"] is False
    # AC1: only T4 (25 min against a normal 15) is warned; T5 is within its range.
    [alert] = first["alerts"]
    assert {key: alert[key] for key in alert if key not in ("id", "detected_at")} == {
        "table_label": "T4",
        "item_name": "Hummus & warm pita",
        "station_name": "Cold mezze",
        "waited_minutes": 25,
        "usual_minutes": 15,
        "suggestion": "check_station",
        "action": None,
        "acted_at": None,
    }
    # One notification per visit, however often the screen checks.
    assert alerts(client)["alerts"] == first["alerts"]
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(ServiceAlert)) == 1


def test_a_dish_waiting_at_the_pass_suggests_serving_it(staff_api):
    client, engine = staff_api
    login(client)
    served_history(engine, station(client, "Cold mezze"))
    order = place(client, "T7", 20)
    backdate(engine, order)
    line = order[0]["lines"][0]["id"]
    for state in ("preparing", "ready"):
        assert (
            client.patch(BASE + f"/order-lines/{line}", json={"status": state}).status_code == 200
        )
    # AC2: the one suggested action fits what is actually wrong.
    assert alerts(client)["alerts"][0]["suggestion"] == "serve_ready"


def test_dishes_without_enough_history_are_not_judged(staff_api):
    client, engine = staff_api
    login(client)
    served_history(engine, station(client, "Cold mezze"), count=MIN_SAMPLES - 1)
    backdate(engine, place(client, "T4", 90))
    result = alerts(client)
    assert result["alerts"] == [] and result["learning"] is True


def test_takeaway_orders_are_not_table_visits(staff_api):
    client, engine = staff_api
    login(client)
    served_history(engine, station(client, "Cold mezze"))
    backdate(engine, place(client, None, 40, channel="takeaway"))
    assert alerts(client)["alerts"] == []


def test_only_the_manager_on_duty_sees_table_warnings(staff_api):
    client, _ = staff_api
    login(client)
    enroll(client, "Waiter")
    login(client, "test.waiter")
    assert client.get(BASE + "/service-alerts").status_code == 403

    client.cookies.clear()
    login(client)
    roles = client.get(BASE + "/staff/roles").json()
    kitchen = next(r for r in roles if r["name"] == "Kitchen")
    response = client.post(
        BASE + "/staff/memberships",
        json={"login": "test.cook", "password": PASSWORD, "role_id": kitchen["id"]},
    )
    assert response.status_code == 201, response.text
    login(client, "test.cook")
    assert client.get(BASE + "/service-alerts").status_code == 403


def test_warnings_are_capped_per_service_worst_first(staff_api):
    client, engine = staff_api
    login(client)
    served_history(engine, station(client, "Cold mezze"))
    # 7 slow tables among 15 that can be judged: not the whole restaurant, so capped.
    slow = [place(client, f"S{n}", 20 + n) for n in range(7)]
    fine = [place(client, f"F{n}", 2) for n in range(8)]
    backdate(engine, *slow, *fine)

    result = alerts(client)
    assert result["service_note"] is None
    # AC3: 5 warnings per service, the tables waiting longest first; 2 are held back.
    assert sorted(a["table_label"] for a in result["alerts"]) == ["S2", "S3", "S4", "S5", "S6"]
    assert result["not_notified"] == 2
    assert len(alerts(client)["alerts"]) == 5


def test_a_slow_restaurant_gets_one_service_wide_note_instead(staff_api):
    client, engine = staff_api
    login(client)
    served_history(engine, station(client, "Cold mezze"))
    # 3 of the 4 open tables are slow at once: the whole restaurant is slow.
    backdate(
        engine,
        place(client, "T1", 25),
        place(client, "T2", 30),
        place(client, "T3", 40),
        place(client, "T4", 2),
    )
    first = alerts(client)
    assert first["alerts"] == []
    assert first["not_notified"] == 3
    note = first["service_note"]
    assert (note["slow_tables"], note["open_tables"]) == (3, 4)
    # Once per business day.
    assert alerts(client)["service_note"] == note


def test_two_slow_tables_are_still_warned_one_by_one(staff_api):
    client, engine = staff_api
    login(client)
    served_history(engine, station(client, "Cold mezze"))
    backdate(engine, place(client, "T1", 25), place(client, "T2", 30))
    result = alerts(client)
    assert result["service_note"] is None
    assert sorted(a["table_label"] for a in result["alerts"]) == ["T1", "T2"]


def test_one_touch_records_the_managers_action_on_the_visit(staff_api):
    from app.models import StaffUser

    client, engine = staff_api
    login(client)
    served_history(engine, station(client, "Cold mezze"))
    backdate(engine, place(client, "T4", 25))
    [alert] = alerts(client)["alerts"]
    assert alert["action"] is None and alert["acted_at"] is None

    path = BASE + f"/service-alerts/{alert['id']}/action"
    done = client.post(path, json={"action": "check_station"})
    assert done.status_code == 200, done.text
    assert done.json()["action"] == "check_station" and done.json()["acted_at"]
    # A double tap, or another choice afterwards, keeps the first record.
    again = client.post(path, json={"action": "other"})
    assert again.status_code == 200 and again.json() == done.json()
    # AC4: attached to the visit's warning, and listed with it.
    assert alerts(client)["alerts"][0]["action"] == "check_station"
    with Session(engine) as session:
        owner = session.scalar(select(StaffUser.id).where(StaffUser.login == "test.owner"))
        assert session.scalar(select(ServiceAlert.acted_by)) == owner

    assert client.post(path, json={"action": "comped"}).status_code == 422
    missing = BASE + f"/service-alerts/{uuid4()}/action"
    assert client.post(missing, json={"action": "other"}).json()["code"] == "alert_not_found"


def test_only_the_manager_on_duty_records_actions(staff_api):
    client, engine = staff_api
    login(client)
    served_history(engine, station(client, "Cold mezze"))
    backdate(engine, place(client, "T4", 25))
    [alert] = alerts(client)["alerts"]
    enroll(client, "Waiter")
    login(client, "test.waiter")
    path = BASE + f"/service-alerts/{alert['id']}/action"
    assert client.post(path, json={"action": "other"}).status_code == 403
