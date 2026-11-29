"""SCRUM-108: warn when a kitchen station is overloaded, against PostgreSQL."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models import Order, OrderItem, OrderItemStatusEvent
from app.station_load import MIN_ARRIVALS
from scripts.seed import RESTAURANT_ID, seed_id
from tests.test_kitchen_live import station
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api

CHICKEN = seed_id("menu:chicken")
HUMMUS = seed_id("menu:hummus")


def no_open_lines(engine):
    """Serve the seed's open lines, so each test controls what is open."""
    with Session(engine) as session:
        session.execute(OrderItem.__table__.update().values(status="served"))
        session.commit()


def history(engine, station_id, count, *, every=10, takes=20):
    """`count` finished chicken lines, one every `every` minutes, each ready after `takes`.

    With a line arriving every 10 minutes and taking 20, two lines are open each time
    one arrives (itself and the one before), so the normal level is 2.
    """
    start = datetime.now(UTC) - timedelta(days=5)
    with Session(engine) as session:
        for n in range(count):
            arrived = start + timedelta(minutes=every * n)
            order = Order(
                id=uuid4(),
                restaurant_id=RESTAURANT_ID,
                idempotency_key=uuid4(),
                request_hash="a" * 64,
                channel="dine_in",
                table_label=f"H{n}",
                business_date=date(2000, 1, 1) + timedelta(days=n),
                display_number=1,
                currency="USD",
                created_at=arrived,
            )
            line = OrderItem(
                id=uuid4(),
                restaurant_id=RESTAURANT_ID,
                order_id=order.id,
                menu_item_id=CHICKEN,
                station_id=station_id,
                item_name="Lemon herb chicken",
                quantity=1,
                unit_price=Decimal("12.00"),
                currency="USD",
                status="ready",
                status_changed_at=arrived + timedelta(minutes=takes),
                created_at=arrived,
            )
            session.add(order)
            session.flush()
            session.add(line)
            session.flush()
            for before, after, minutes in (
                (None, "queued", 0),
                ("queued", "preparing", 1),
                ("preparing", "ready", takes),
            ):
                session.add(
                    OrderItemStatusEvent(
                        restaurant_id=RESTAURANT_ID,
                        order_item_id=line.id,
                        from_status=before,
                        to_status=after,
                        changed_at=arrived + timedelta(minutes=minutes),
                    )
                )
        session.commit()


def place(client, item, table):
    response = client.post(
        BASE + "/orders",
        headers={"Idempotency-Key": str(uuid4())},
        json={
            "channel": "dine_in",
            "table_label": table,
            "lines": [{"menu_item_id": str(item), "quantity": 1}],
        },
    )
    assert response.status_code == 201, response.text


def loads(client):
    response = client.get(BASE + "/stations/load")
    assert response.status_code == 200, response.text
    return {entry["name"]: entry for entry in response.json()}


def test_an_overloaded_station_gives_one_warning_with_tables_and_delay(staff_api):
    client, engine = staff_api
    login(client)
    no_open_lines(engine)
    history(engine, station(client, "Grill"), 60)
    for table in ("T1", "T2", "T2", "T3", "T4"):
        place(client, CHICKEN, table)

    grill = loads(client)["Grill"]
    # AC1: 5 open against a normal of 2; 3 extra lines at 20 minutes per 2 lines = 30 min.
    assert grill == {
        "station_id": grill["station_id"],
        "name": "Grill",
        "state": "overloaded",
        "open_items": 5,
        "normal_items": 2.0,
        "tables": ["T1", "T2", "T3", "T4"],
        "expected_delay_minutes": 30,
    }


def test_a_station_at_its_normal_level_raises_nothing(staff_api):
    client, engine = staff_api
    login(client)
    no_open_lines(engine)
    history(engine, station(client, "Grill"), 60)
    place(client, CHICKEN, "T1")
    place(client, CHICKEN, "T2")
    grill = loads(client)["Grill"]
    assert grill["state"] == "normal"
    assert grill["open_items"] == 2 and grill["tables"] == []
    assert grill["expected_delay_minutes"] is None


def test_too_little_timing_data_raises_no_warning_and_says_it_is_learning(staff_api):
    client, engine = staff_api
    login(client)
    no_open_lines(engine)
    history(engine, station(client, "Grill"), MIN_ARRIVALS - 1)
    for table in ("T1", "T2", "T3", "T4", "T5", "T6"):
        place(client, CHICKEN, table)
        place(client, HUMMUS, table)

    # AC2: one finished line short for the grill, and no history at all for cold mezze.
    for name in ("Grill", "Cold mezze"):
        entry = loads(client)[name]
        assert entry["state"] == "learning"
        assert entry["open_items"] == 6
        assert entry["normal_items"] is None and entry["expected_delay_minutes"] is None


def test_history_older_than_the_window_is_not_used(staff_api):
    client, engine = staff_api
    login(client)
    grill = station(client, "Grill")
    history(engine, grill, 60)
    with Session(engine) as session:
        session.execute(
            OrderItem.__table__.update().values(
                created_at=OrderItem.created_at - timedelta(days=30)
            )
        )
        session.commit()
    assert loads(client)["Grill"]["state"] == "learning"


def test_open_lines_from_an_earlier_business_day_are_not_load(staff_api):
    client, engine = staff_api
    login(client)
    no_open_lines(engine)
    history(engine, station(client, "Grill"), 60)
    for table in ("T1", "T2", "T3"):
        place(client, CHICKEN, table)
    # Three tickets nobody bumped, left over from three days ago.
    with Session(engine) as session:
        session.execute(
            Order.__table__.update()
            .where(Order.table_label.in_(["T1", "T2", "T3"]))
            .values(business_date=Order.business_date - timedelta(days=3))
        )
        session.commit()
    grill = loads(client)["Grill"]
    assert grill["state"] == "normal" and grill["open_items"] == 0


def test_station_load_needs_kitchen_read(staff_api):
    client, _ = staff_api
    login(client)
    enroll(client, "Waiter")
    login(client, "test.waiter")
    assert client.get(BASE + "/stations/load").status_code == 403
