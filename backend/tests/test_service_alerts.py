"""SCRUM-105: warn the manager on duty about a deteriorating table, against PostgreSQL."""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import service_alerts
from app.models import (
    Order,
    OrderItem,
    OrderItemStatusEvent,
    Payment,
    ServiceAlert,
    StaffMember,
    TableServiceIncident,
)
from app.service_alerts import MIN_SAMPLES
from scripts.seed import RESTAURANT_ID, seed_id
from tests.test_kitchen_live import station
from tests.test_payments import pay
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


def backdate(engine, *orders, as_of=None):
    as_of = as_of or datetime.now(UTC)
    with Session(engine) as session:
        for order, minutes_ago in orders:
            session.execute(
                text("UPDATE orders SET created_at = :at WHERE id = :id"),
                {"at": as_of - timedelta(minutes=minutes_ago), "id": order["id"]},
            )
        session.commit()


def punch(client, clocked_in):
    endpoint = BASE + "/staff/time-clock"
    current = client.get(endpoint).json()
    response = client.put(endpoint, json={"version": current["version"], "clocked_in": clocked_in})
    assert response.status_code == 200, response.text


def manager_login(client, name="test.owner"):
    login(client, name)
    punch(client, True)


def log_incident(client, order, kind, key=None):
    return client.post(
        BASE + f"/orders/{order[0]['id']}/table-incidents",
        json={"kind": kind},
        headers={"Idempotency-Key": str(key or uuid4())},
    )


def alerts(client):
    response = client.get(BASE + "/service-alerts")
    assert response.status_code == 200, response.text
    return response.json()


def test_a_table_beyond_its_normal_range_is_one_short_warning(staff_api):
    client, engine = staff_api
    manager_login(client)
    served_history(engine, station(client, "Cold mezze"))
    backdate(engine, place(client, "T4", 25), place(client, "T5", 5))

    first = alerts(client)
    assert first["learning"] is False
    # AC1: only T4 (25 min against a normal 15) is warned; T5 is within its range.
    [alert] = first["alerts"]
    assert {key: alert[key] for key in alert if key not in ("id", "detected_at")} == {
        "table_label": "T4",
        "kind": "wait",
        "incident_count": None,
        "usual_count": None,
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
    manager_login(client)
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
    manager_login(client)
    served_history(engine, station(client, "Cold mezze"), count=MIN_SAMPLES - 1)
    backdate(engine, place(client, "T4", 90))
    result = alerts(client)
    assert result["alerts"] == [] and result["learning"] is True


def test_takeaway_orders_are_not_table_visits(staff_api):
    client, engine = staff_api
    manager_login(client)
    served_history(engine, station(client, "Cold mezze"))
    backdate(engine, place(client, None, 40, channel="takeaway"))
    assert alerts(client)["alerts"] == []


def serve(client, order):
    for line in order[0]["lines"]:
        for state in ("preparing", "ready", "served"):
            response = client.patch(BASE + f"/order-lines/{line['id']}", json={"status": state})
            assert response.status_code == 200, response.text


def test_a_later_party_at_the_same_table_is_warned_again(staff_api):
    client, engine = staff_api
    manager_login(client)
    served_history(engine, station(client, "Cold mezze"))
    lunch = place(client, "T4", 85)
    backdate(engine, lunch)
    [first] = alerts(client)["alerts"]
    # Lunch was warned an hour ago and has been served since.
    with Session(engine) as session:
        session.execute(
            text("UPDATE service_alerts SET detected_at = :at"),
            {"at": datetime.now(UTC) - timedelta(minutes=60)},
        )
        session.commit()
    serve(client, lunch)
    with Session(engine) as session:
        # Lunch was served 50 minutes ago, so the table was clear before the next order.
        session.execute(
            text(
                "UPDATE order_item_status_events SET changed_at = :at WHERE to_status = 'served'"
                " AND order_item_id IN (SELECT id FROM order_items WHERE order_id = :order)"
            ),
            {"at": datetime.now(UTC) - timedelta(minutes=50), "order": lunch[0]["id"]},
        )
        session.commit()
    # A new party at T4 ordered 40 minutes ago, after that warning, and is waiting.
    backdate(engine, place(client, "T4", 40))
    result = alerts(client)["alerts"]
    assert [a["table_label"] for a in result] == ["T4", "T4"]
    assert result[1]["id"] == first["id"] and result[0]["waited_minutes"] == 40


def test_the_same_visit_is_not_warned_twice(staff_api):
    client, engine = staff_api
    manager_login(client)
    served_history(engine, station(client, "Cold mezze"))
    first, second = place(client, "T4", 30), place(client, "T4", 26)
    backdate(engine, first, second)
    assert len(alerts(client)["alerts"]) == 1
    # The first line is served; the second, ordered before the warning, still waits.
    serve(client, first)
    assert len(alerts(client)["alerts"]) == 1


def test_a_second_course_ordered_while_the_first_is_open_is_the_same_visit(staff_api):
    client, engine = staff_api
    manager_login(client)
    served_history(engine, station(client, "Cold mezze"))
    first = place(client, "T4", 85)
    backdate(engine, first)
    assert len(alerts(client)["alerts"]) == 1
    with Session(engine) as session:
        session.execute(
            text("UPDATE service_alerts SET detected_at = :at"),
            {"at": datetime.now(UTC) - timedelta(minutes=60)},
        )
        session.commit()
    # A second course is ordered after the warning while the first is still open, then
    # the first is served: the table never cleared, so it is still one visit.
    backdate(engine, place(client, "T4", 40))
    serve(client, first)
    assert len(alerts(client)["alerts"]) == 1


def test_a_wait_that_rounds_to_the_usual_time_is_not_shown_as_longer(staff_api):
    client, engine = staff_api
    manager_login(client)
    served_history(engine, station(client, "Cold mezze"))
    # 15.9 minutes against a usual 15: shown as 15 against 15, so no warning yet.
    backdate(engine, place(client, "T4", 15.9))
    assert alerts(client)["alerts"] == []


def test_the_default_manager_role_sees_table_warnings(staff_api):
    client, engine = staff_api
    login(client)
    served_history(engine, station(client, "Cold mezze"))
    backdate(engine, place(client, "T4", 25))
    enroll(client, "Manager")
    client.cookies.clear()
    manager_login(client, "test.waiter")
    assert [a["table_label"] for a in alerts(client)["alerts"]] == ["T4"]


def test_only_the_manager_on_duty_sees_table_warnings(staff_api):
    client, _ = staff_api
    manager_login(client)
    enroll(client, "Waiter")
    login(client, "test.waiter")
    assert client.get(BASE + "/service-alerts").status_code == 403

    client.cookies.clear()
    manager_login(client)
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
    manager_login(client)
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


def test_dinner_has_its_own_warning_budget_after_lunch_reaches_the_cap(staff_api, monkeypatch):
    client, engine = staff_api
    login(client)
    served_history(engine, station(client, "Cold mezze"))

    lunch = [place(client, f"L{n}", 30) for n in range(5)]
    lunch += [place(client, f"F{n}", 2) for n in range(6)]
    with Session(engine) as session:
        business_date = service_alerts.business_date(session, RESTAURANT_ID)
    zone = ZoneInfo("Asia/Beirut")
    lunch_at = datetime.combine(business_date, time(16, 59), zone).astimezone(UTC)
    dinner_at = lunch_at + timedelta(minutes=1)
    checked_at = lunch_at

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz):
            return checked_at.astimezone(tz)

    monkeypatch.setattr(service_alerts, "datetime", FixedClock)
    backdate(engine, *lunch, as_of=lunch_at)
    lunch_alerts = alerts(client)
    assert {a["table_label"] for a in lunch_alerts["alerts"]} == {f"L{n}" for n in range(5)}
    with Session(engine) as session:
        # Close the lunch lines without adding new timing samples.
        session.execute(
            OrderItem.__table__.update()
            .where(OrderItem.restaurant_id == RESTAURANT_ID)
            .values(status="served")
        )
        session.commit()

    slow = [place(client, f"D{n}", 20 + n) for n in range(6)]
    fine = [place(client, f"F{n}", 2) for n in range(7)]
    backdate(engine, *slow, *fine, as_of=dinner_at)
    # The remake and the long waits draw from the same warning budget.
    assert log_incident(client, fine[0], "remake").status_code == 204
    checked_at = dinner_at
    dinner = alerts(client)
    assert dinner["business_date"] == lunch_alerts["business_date"]
    expected = {(f"D{n}", "wait") for n in range(2, 6)}
    expected.add(("F0", "remake"))
    assert {
        (a["table_label"], a["kind"])
        for a in dinner["alerts"]
        if datetime.fromisoformat(a["detected_at"]) == dinner_at
    } == expected
    assert len(dinner["alerts"]) == 10
    assert dinner["not_notified"] == 2
    assert alerts(client) == dinner


def test_a_slow_restaurant_gets_one_service_wide_note_instead(staff_api):
    client, engine = staff_api
    manager_login(client)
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
    manager_login(client)
    served_history(engine, station(client, "Cold mezze"))
    backdate(engine, place(client, "T1", 25), place(client, "T2", 30))
    result = alerts(client)
    assert result["service_note"] is None
    assert sorted(a["table_label"] for a in result["alerts"]) == ["T1", "T2"]


def test_the_slow_note_is_shown_only_while_the_restaurant_is_slow(staff_api):
    client, engine = staff_api
    manager_login(client)
    served_history(engine, station(client, "Cold mezze"))
    lunch = [place(client, f"L{n}", 30 + n) for n in range(3)] + [place(client, "L9", 2)]
    backdate(engine, *lunch)
    assert alerts(client)["service_note"]["slow_tables"] == 3
    for order in lunch:
        serve(client, order)
    # Evening: two slow tables are not the whole restaurant, so no stale lunch note,
    # and they are warned one by one.
    backdate(engine, place(client, "E1", 30), place(client, "E2", 35))
    evening = alerts(client)
    assert evening["service_note"] is None
    assert sorted(a["table_label"] for a in evening["alerts"]) == ["E1", "E2"]


def test_an_overlapping_check_waits_for_the_one_in_progress(staff_api):
    """The cap holds across screens: a second check waits for the lock of the first."""
    import threading

    from app.service_alerts import _LOCK, _TODAY

    client, engine = staff_api
    manager_login(client)
    served_history(engine, station(client, "Cold mezze"))
    backdate(engine, *[place(client, f"S{n}", 20 + n) for n in range(7)])
    backdate(engine, *[place(client, f"F{n}", 2) for n in range(8)])
    done = []
    with Session(engine) as holder:
        today = holder.execute(_TODAY, {"restaurant": RESTAURANT_ID}).scalar_one()
        holder.execute(_LOCK, {"restaurant": str(RESTAURANT_ID), "today": today.isoformat()})
        # Another check is mid-way: it has recorded five warnings but not committed.
        reader = threading.Thread(target=lambda: done.append(alerts(client)))
        reader.start()
        reader.join(timeout=1.5)
        assert reader.is_alive()  # blocked on the lock, not counting on its own
        holder.rollback()
    reader.join(timeout=10)
    assert len(done[0]["alerts"]) == 5
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(ServiceAlert)) == 5


def test_one_touch_records_the_managers_action_on_the_visit(staff_api):
    from app.models import StaffUser

    client, engine = staff_api
    manager_login(client)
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
    manager_login(client)
    served_history(engine, station(client, "Cold mezze"))
    backdate(engine, place(client, "T4", 25))
    [alert] = alerts(client)["alerts"]
    enroll(client, "Waiter")
    login(client, "test.waiter")
    path = BASE + f"/service-alerts/{alert['id']}/action"
    assert client.post(path, json={"action": "other"}).status_code == 403


def test_an_action_through_another_restaurant_or_without_csrf_changes_nothing(staff_api):
    client, engine = staff_api
    manager_login(client)
    served_history(engine, station(client, "Cold mezze"))
    backdate(engine, place(client, "T4", 25))
    [alert] = alerts(client)["alerts"]
    other = f"/api/v1/restaurants/{uuid4()}/service-alerts/{alert['id']}/action"
    assert client.post(other, json={"action": "other"}).status_code == 404
    path = BASE + f"/service-alerts/{alert['id']}/action"
    token = client.headers.pop("X-CSRF-Token")
    assert client.post(path, json={"action": "other"}).status_code == 403
    client.headers["X-CSRF-Token"] = token
    wrong = client.post(path, json={"action": "other"}, headers={"Origin": "https://evil.test"})
    assert wrong.status_code == 403
    with Session(engine) as session:
        assert session.scalar(select(ServiceAlert.action)) is None


def test_table_service_requests_and_remakes_warn_even_after_food_is_served(staff_api):
    client, engine = staff_api
    manager_login(client)
    served_history(engine, station(client, "Cold mezze"), count=0)
    first = place(client, "T4", 4)
    backdate(engine, first)
    serve(client, first)

    key = uuid4()
    assert log_incident(client, first, "service_request", key).status_code == 204
    assert log_incident(client, first, "service_request", key).status_code == 204
    misuse = log_incident(client, first, "remake", key)
    assert misuse.status_code == 409 and misuse.json()["code"] == "idempotency_key_reused"
    assert alerts(client)["alerts"] == []

    assert log_incident(client, first, "service_request").status_code == 204
    [warning] = alerts(client)["alerts"]
    assert (warning["kind"], warning["incident_count"], warning["usual_count"]) == (
        "service_request",
        2,
        1,
    )
    assert warning["suggestion"] == "check_guest"
    result = client.post(
        BASE + f"/service-alerts/{warning['id']}/action", json={"action": "check_guest"}
    )
    assert result.status_code == 200 and result.json()["action"] == "check_guest"
    assert log_incident(client, first, "remake").status_code == 204
    assert len(alerts(client)["alerts"]) == 1

    second = place(client, "T5", 4)
    serve(client, second)
    assert log_incident(client, second, "remake").status_code == 204
    [remake, request] = alerts(client)["alerts"]
    assert remake["kind"] == "remake"
    assert remake["suggestion"] == "confirm_remake"
    assert remake["incident_count"] == 1 and remake["usual_count"] == 0
    assert request["id"] == warning["id"]


def test_a_request_on_a_served_earlier_bill_counts_when_dessert_is_ordered(staff_api):
    client, _ = staff_api
    manager_login(client)
    mains = place(client, "T4", 4)
    assert log_incident(client, mains, "service_request").status_code == 204
    serve(client, mains)
    dessert = place(client, "T4", 1)
    assert log_incident(client, dessert, "service_request").status_code == 204

    [warning] = alerts(client)["alerts"]
    assert (warning["table_label"], warning["kind"], warning["incident_count"]) == (
        "T4",
        "service_request",
        2,
    )
    assert log_incident(client, mains, "remake").status_code == 204
    assert alerts(client)["alerts"] == [warning]


def test_managers_can_receive_and_act_when_nobody_is_clocked_in(staff_api):
    client, engine = staff_api
    login(client)
    enroll(client, "Manager")
    served_history(engine, station(client, "Cold mezze"))
    backdate(engine, place(client, "T4", 25))
    fallback = alerts(client)
    assert fallback["on_duty"] is True
    [warning] = fallback["alerts"]
    with Session(engine) as session:
        assert session.scalar(select(ServiceAlert.recipient_id)) is None

    login(client, "test.waiter")
    assert alerts(client)["alerts"] == [warning]
    response = client.post(
        BASE + f"/service-alerts/{warning['id']}/action", json={"action": "other"}
    )
    assert response.status_code == 200 and response.json()["action"] == "other"


def test_only_one_clocked_in_manager_receives_warnings_across_handoff(staff_api):
    client, engine = staff_api
    login(client)
    enroll(client, "Manager")
    served_history(engine, station(client, "Cold mezze"))
    backdate(engine, place(client, "T4", 25))
    punch(client, True)
    manager_login(client, "test.waiter")
    assert alerts(client)["on_duty"] is False
    login(client)
    result = alerts(client)
    assert result["on_duty"] is True
    [warning] = result["alerts"]
    path = BASE + f"/service-alerts/{warning['id']}/action"

    punch(client, False)
    assert alerts(client)["alerts"] == []
    assert client.post(path, json={"action": "other"}).status_code == 403
    login(client, "test.waiter")
    delegated = alerts(client)
    assert delegated["on_duty"] is True and delegated["alerts"] == [warning]
    done = client.post(path, json={"action": "other"})
    assert done.status_code == 200 and done.json()["action"] == "other"
    again = client.post(path, json={"action": "check_station"})
    assert again.status_code == 200 and again.json() == done.json()
    backdate(engine, place(client, "T5", 24))
    assert [a["table_label"] for a in alerts(client)["alerts"]] == ["T5", "T4"]


def test_logging_rejects_closed_and_takeaway_bills_but_honors_a_retry(staff_api):
    client, _ = staff_api
    manager_login(client)
    dine_in = place(client, "T4", 4)
    takeaway = place(client, None, 4, channel="takeaway")
    assert log_incident(client, takeaway, "remake").status_code == 404
    key = uuid4()
    assert log_incident(client, dine_in, "remake", key).status_code == 204
    payment = pay(client, dine_in[0]["id"], "cash", "USD", "6.50")
    assert payment.status_code == 201, payment.text
    assert log_incident(client, dine_in, "remake", key).status_code == 204
    response = log_incident(client, dine_in, "remake")
    assert response.status_code == 409 and response.json()["code"] == "table_order_closed"
    assert alerts(client)["alerts"] == []


def test_request_threshold_learns_from_the_restaurants_completed_bills(staff_api):
    client, engine = staff_api
    manager_login(client)
    served_history(engine, station(client, "Cold mezze"), count=MIN_SAMPLES + 1)
    with Session(engine) as session:
        owner = session.scalar(select(StaffMember).where(StaffMember.is_owner))
        history = session.scalars(
            select(Order).where(Order.table_label.like("H%")).order_by(Order.created_at)
        ).all()
        for past in history:
            session.add(
                Payment(
                    restaurant_id=RESTAURANT_ID,
                    order_id=past.id,
                    order_currency="USD",
                    method="cash",
                    currency="USD",
                    tendered=Decimal("6.50"),
                    applied=Decimal("6.50"),
                    recorded_by=owner.user_id,
                    idempotency_key=uuid4(),
                    request_hash="b" * 64,
                )
            )
            session.add_all(
                TableServiceIncident(
                    restaurant_id=RESTAURANT_ID,
                    order_id=past.id,
                    recorded_by=owner.id,
                    idempotency_key=uuid4(),
                    kind="service_request",
                    recorded_at=past.created_at + timedelta(minutes=minute),
                )
                for minute in range(1, 4)
            )
        session.commit()

    current = place(client, "T4", 0)
    for _ in range(3):
        assert log_incident(client, current, "service_request").status_code == 204
    assert alerts(client)["alerts"] == []
    assert log_incident(client, current, "service_request").status_code == 204
    [warning] = alerts(client)["alerts"]
    assert warning["usual_count"] == 3 and warning["incident_count"] == 4
