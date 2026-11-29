"""Real-record brief tests; clock fixed to Saturday after Friday's business day."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app import models as db
from app.insights import metrics
from app.recipes import add_component
from scripts.seed import RESTAURANT_ID as R
from scripts.seed import seed_id
from tests.test_insights import OTHER_ID, add_order, utc
from tests.test_insights import friday as friday
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api

URL = BASE + "/insights/brief"


@pytest.fixture
def saturday(monkeypatch):
    original = metrics._restaurant
    clock = SimpleNamespace(today=date(2026, 11, 14), now=utc("2026-11-14T10:00"))

    def context(session, tenant):
        values = dict(original(session, tenant)._mapping)
        values.update(vars(clock))
        assert session.connection().get_isolation_level() == "REPEATABLE READ"
        return SimpleNamespace(**values)

    monkeypatch.setattr(metrics, "_restaurant", context)
    return clock


def test_brief_uses_completed_business_day_exact_sales_and_no_forecast(friday, saturday):
    client, engine, _ = friday
    response = client.get(URL)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    brief = response.json()
    assert brief["business_date"] == "2026-11-13"
    used = brief["sales"]["interpretation"]["period"]
    assert (used["starts_at"], used["ends_at"]) == ("2026-11-13T02:00:00Z", "2026-11-14T02:00:00Z")
    figures = {m["name"]: m["value"] for m in brief["sales"]["rows"][0]["measures"]}
    assert figures["net_sales"] == "22.25" and figures["orders"] == "2"
    assert brief["sold_out"]["rows"][0]["measures"][1]["value"] == "3.50"
    assert brief["delivery"] == "on_demand"
    assert len(brief["missing_inputs"]) == 4
    assert brief["price_rises"] == [] and brief["price_rise_count"] == 0
    no_forecast = client.get(
        URL + "/demand-evidence",
        params={"business_date": "2026-11-14", "as_of": "2026-11-14", "part": "lunch"},
    ).json()
    assert no_forecast["estimate"] is None and no_forecast["records"] == []
    with Session(engine) as session:
        assert session.scalar(select(db.StaffAudit).where(db.StaffAudit.target == "shift_brief"))


def test_still_sold_out_requires_an_open_sold_out_period(friday, saturday):
    client, engine, _ = friday
    with Session(engine) as session:
        dish = session.get(db.MenuItem, seed_id("menu:hummus"))
        dish_id, dish_name = dish.id, dish.name
        dish.is_available = False
        session.commit()
    # Yesterday's closed sold-out history plus a different current reason must
    # not be labelled as still sold out.
    assert client.get(URL).json()["still_sold_out"] == []
    with Session(engine) as session:
        session.add(
            db.MenuItemUnavailability(
                restaurant_id=R,
                menu_item_id=dish_id,
                reason="sold_out",
                started_at=utc("2026-11-14T09:00"),
            )
        )
        session.commit()
    assert client.get(URL).json()["still_sold_out"] == [dish_name]


def test_scheduled_brief_includes_forecast_prep_and_previous_shift_action(friday, saturday):
    client, engine, orders = friday
    week = date(2026, 11, 9)
    previous_id, next_id, following_id, incident_id = (uuid4() for _ in range(4))
    with Session(engine) as session, session.begin():
        owner = session.scalar(
            select(db.StaffMember).where(db.StaffMember.restaurant_id == R, db.StaffMember.is_owner)
        )
        session.add(db.StaffWeek(restaurant_id=R, week_start=week, version=1))
        session.flush()
        for shift_id, start, end in [
            (previous_id, "2026-11-13T12:00", "2026-11-14T02:00"),
            (next_id, "2026-11-14T10:30", "2026-11-14T19:00"),
            (following_id, "2026-11-15T10:30", "2026-11-15T19:00"),
        ]:
            session.add(
                db.StaffShift(
                    id=shift_id,
                    restaurant_id=R,
                    week_start=week,
                    member_id=owner.id,
                    starts_at=utc(start),
                    ends_at=utc(end),
                )
            )
        hummus = session.get(db.MenuItem, seed_id("menu:hummus"))
        for day, quantity in [("2026-10-24", 2), ("2026-10-31", 4), ("2026-11-07", 6)]:
            add_order(session, R, utc(day + "T11:00"), [(hummus, quantity, "6.50")])
        add_order(session, R, utc("2026-10-17T11:00"), [(hummus, 1, "6.50")])
        add_order(session, R, utc("2026-10-10T07:00"), [(hummus, 1, "6.50")])
        session.add(
            db.MenuItemUnavailability(
                restaurant_id=R,
                menu_item_id=hummus.id,
                reason="sold_out",
                started_at=utc("2026-10-17T10:30"),
                ended_at=utc("2026-10-17T12:00"),
            )
        )
        other_dish = session.scalar(
            select(db.MenuItem).where(db.MenuItem.restaurant_id == OTHER_ID)
        )
        add_order(session, OTHER_ID, utc("2026-10-10T11:00"), [(other_dish, 1, "6.50")])
        dinner_line = session.scalar(
            select(db.OrderItem).where(
                db.OrderItem.order_id == orders["dinner"], db.OrderItem.menu_item_id == hummus.id
            )
        )
        dinner_line_id = dinner_line.id
        session.add(
            db.TableServiceIncident(
                id=incident_id,
                restaurant_id=R,
                idempotency_key=uuid4(),
                order_id=dinner_line.order_id,
                recorded_by=owner.id,
                kind="remake",
                recorded_at=utc("2026-11-13T17:45"),
            )
        )
        session.flush()
        session.add(
            db.ServiceAlert(
                restaurant_id=R,
                business_date=date(2026, 11, 13),
                table_label="T2",
                detected_at=utc("2026-11-13T17:50"),
                incident_id=incident_id,
                kind="remake",
                incident_count=1,
                usual_count=0,
                suggestion="confirm_remake",
            )
        )
        session.add(
            db.ServiceAlert(
                restaurant_id=R,
                business_date=date(2026, 11, 13),
                table_label="T1",
                detected_at=utc("2026-11-13T18:00"),
                order_item_id=dinner_line.id,
                item_name=hummus.name,
                station_name="Cold",
                waited_minutes=30,
                usual_minutes=15,
                suggestion="check_station",
                action="check_station",
                acted_at=utc("2026-11-13T18:05"),
                acted_by=owner.user_id,
            )
        )
        other_line = session.scalar(
            select(db.OrderItem.id).where(db.OrderItem.restaurant_id == OTHER_ID)
        )
        session.add(
            db.ServiceAlert(
                restaurant_id=OTHER_ID,
                business_date=date(2026, 11, 13),
                table_label="Other",
                detected_at=utc("2026-11-13T18:00"),
                order_item_id=other_line,
                item_name="Other restaurant dish",
                station_name="Cold",
                waited_minutes=30,
                usual_minutes=15,
                suggestion="check_station",
            )
        )
        for tenant, slow_tables in [(R, 3), (OTHER_ID, 4)]:
            session.add(
                db.ServiceWideNote(
                    restaurant_id=tenant,
                    business_date=date(2026, 11, 13),
                    detected_at=utc("2026-11-13T18:00"),
                    slow_tables=slow_tables,
                    open_tables=4,
                )
            )

    saturday.now = utc("2026-11-14T09:29")
    assert client.get(URL + "/notice").json() == {"shift": None}
    saturday.now = utc("2026-11-14T09:30")
    notice = client.get(URL + "/notice")
    assert notice.status_code == 200 and notice.json()["shift"]["id"] == str(next_id)
    response = client.get(URL)
    assert response.status_code == 200, response.text
    brief = response.json()
    assert brief["next_shift"] == notice.json()["shift"]
    assert brief["delivery"] == "pre_shift" and brief["missing_inputs"] == []
    assert brief["prep"]["demand"]["lunch"] == {
        "expected_orders": 1,
        "orders_by_date": {
            "2026-10-10": 0,
            "2026-10-17": 1,
            "2026-10-24": 1,
            "2026-10-31": 1,
            "2026-11-07": 1,
        },
    }
    dish = next(
        row for row in brief["prep"]["rows"] if row["item_id"] == str(seed_id("menu:hummus"))
    )
    assert dish["lunch"] == 4
    previous = brief["previous_shift"]
    assert previous["shift"]["id"] == str(previous_id)
    warning, incident_warning = previous["warnings"]
    assert warning["table_label"] == "T1" and warning["action"] == "check_station"
    assert warning["order"]["id"] == str(orders["dinner"])
    assert warning["order_item_id"] == str(dinner_line_id)
    assert incident_warning["kind"] == "remake"
    assert incident_warning["order"]["id"] == str(orders["dinner"])
    assert incident_warning["incident_id"] == str(incident_id)
    assert incident_warning["order_item_id"] is None
    [note] = previous["service_notes"]
    assert (note["slow_tables"], note["open_tables"]) == (3, 4)
    assert note["id"]

    params = {
        "business_date": brief["prep"]["business_date"],
        "as_of": brief["prep"]["today"],
        "part": "lunch",
        "limit": 2,
    }
    demand_path = URL + "/demand-evidence"
    first = client.get(demand_path, params=params)
    assert first.status_code == 200, first.text
    assert first.headers["cache-control"] == "no-store"
    demand = first.json()
    assert demand["estimate"] == brief["prep"]["demand"]["lunch"]
    assert demand["record_count"] == 4 and demand["next_offset"] == 2
    second = client.get(demand_path, params={**params, "offset": 2}).json()
    assert second["next_offset"] is None
    assert [o["business_date"] for o in demand["records"] + second["records"]] == [
        "2026-10-17",
        "2026-10-24",
        "2026-10-31",
        "2026-11-07",
    ]

    prep_path = URL + "/prep-evidence"
    prep_params = {**params, "item_id": dish["item_id"], "limit": 50}
    response = client.get(prep_path, params=prep_params)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    evidence = response.json()
    assert evidence["bookings"] == 0 and evidence["quantity"] == dish["lunch"]
    assert evidence["basis"] == dish["basis"]["lunch"]
    assert evidence["record_count"] == 3 and evidence["next_offset"] is None
    assert [o["dish_quantity"] for o in evidence["records"]] == [2, 4, 6]
    assert [o["business_date"] for o in evidence["stockouts"]] == ["2026-10-17"]

    saturday.now = utc("2026-11-14T10:30")
    assert client.get(URL + "/notice").json() == {"shift": None}

    saturday.now = utc("2026-11-14T10:40")
    response = client.get(URL)
    assert response.status_code == 200, response.text
    active = response.json()
    assert active["next_shift"] == brief["next_shift"]
    assert active["delivery"] == "on_demand"
    assert active["prep"] == brief["prep"]
    assert active["previous_shift"] == previous

    saturday.now = utc("2026-11-14T19:00")
    following = client.get(URL).json()
    assert following["next_shift"]["id"] == str(following_id)
    assert following["previous_shift"]["shift"]["id"] == str(next_id)
    saturday.today = date(2026, 11, 21)
    saturday.now = utc("2026-11-21T10:00")
    assert client.get(demand_path, params=params).json() == demand
    assert client.get(prep_path, params=prep_params).json() == evidence
    assert client.get(demand_path.replace(str(R), str(OTHER_ID)), params=params).status_code == 404
    assert (
        client.get(prep_path.replace(str(R), str(OTHER_ID)), params=prep_params).status_code == 404
    )
    # The chef opens the brief's evidence with brief.read (SCRUM-88), not reports.read.
    enroll(client, "Kitchen")
    login(client, "test.waiter")
    assert client.get(demand_path, params=params).status_code == 200
    assert client.get(prep_path, params=prep_params).status_code == 200


def test_notice_brief_uses_the_announced_shift_during_a_handoff(friday, saturday):
    client, engine, _ = friday
    week = date(2026, 11, 9)
    previous_id, active_id, upcoming_id = uuid4(), uuid4(), uuid4()
    with Session(engine) as session, session.begin():
        owner = session.scalar(
            select(db.StaffMember).where(db.StaffMember.restaurant_id == R, db.StaffMember.is_owner)
        )
        session.add(db.StaffWeek(restaurant_id=R, week_start=week, version=1))
        session.flush()
        for shift_id, start, end in [
            (previous_id, "08:00", "09:00"),
            (active_id, "09:00", "10:30"),
            (upcoming_id, "10:30", "12:00"),
        ]:
            session.add(
                db.StaffShift(
                    id=shift_id,
                    restaurant_id=R,
                    week_start=week,
                    member_id=owner.id,
                    starts_at=utc(f"2026-11-14T{start}"),
                    ends_at=utc(f"2026-11-14T{end}"),
                )
            )

    notice = client.get(URL + "/notice")
    assert notice.status_code == 200, notice.text
    announced_id = notice.json()["shift"]["id"]
    assert announced_id == str(upcoming_id)
    assert client.get(URL).json()["next_shift"]["id"] == str(active_id)

    selected = client.get(URL, params={"shift_id": announced_id})
    assert selected.status_code == 200, selected.text
    assert selected.json()["next_shift"]["id"] == announced_id
    assert selected.json()["delivery"] == "pre_shift"
    assert selected.json()["previous_shift"]["shift"]["id"] == str(previous_id)

    saturday.now = utc("2026-11-14T10:30")
    started = client.get(URL, params={"shift_id": announced_id})
    assert started.status_code == 200, started.text
    assert started.json()["next_shift"]["id"] == announced_id
    assert started.json()["delivery"] == "on_demand"
    assert started.json()["previous_shift"]["shift"]["id"] == str(active_id)
    assert client.get(URL, params={"shift_id": str(active_id)}).status_code == 404


def test_targeted_brief_rejects_shifts_outside_the_signed_in_members_schedule(friday, saturday):
    client, engine, _ = friday
    enroll(client)
    week = date(2026, 11, 9)
    shift_ids = []
    with Session(engine) as session, session.begin():
        coworker = session.scalars(
            select(db.StaffMember)
            .join(db.StaffUser, db.StaffUser.id == db.StaffMember.user_id)
            .where(db.StaffMember.restaurant_id == R, db.StaffUser.login == "test.waiter")
        ).one()
        other_owner = session.scalars(
            select(db.StaffMember).where(
                db.StaffMember.restaurant_id == OTHER_ID, db.StaffMember.is_owner
            )
        ).one()
        for member in (coworker, other_owner):
            session.add(
                db.StaffWeek(restaurant_id=member.restaurant_id, week_start=week, version=1)
            )
            session.flush()
            shift_id = uuid4()
            shift_ids.append(shift_id)
            session.add(
                db.StaffShift(
                    id=shift_id,
                    restaurant_id=member.restaurant_id,
                    week_start=week,
                    member_id=member.id,
                    starts_at=utc("2026-11-14T10:30"),
                    ends_at=utc("2026-11-14T12:00"),
                )
            )

    for shift_id in shift_ids:
        response = client.get(URL, params={"shift_id": str(shift_id)})
        assert response.status_code == 404, response.text
        assert response.json()["code"] == "shift_not_found"


def test_active_shift_keeps_its_prep_date_after_business_day_rollover(friday, saturday):
    client, engine, _ = friday
    week = date(2026, 11, 9)
    shift_id = uuid4()
    with Session(engine) as session, session.begin():
        owner = session.scalar(
            select(db.StaffMember).where(db.StaffMember.restaurant_id == R, db.StaffMember.is_owner)
        )
        session.add(db.StaffWeek(restaurant_id=R, week_start=week, version=1))
        session.flush()
        session.add(
            db.StaffShift(
                id=shift_id,
                restaurant_id=R,
                week_start=week,
                member_id=owner.id,
                starts_at=utc("2026-11-13T20:00"),
                ends_at=utc("2026-11-14T04:00"),
            )
        )

    saturday.now = utc("2026-11-14T02:10")
    response = client.get(URL)
    assert response.status_code == 200, response.text
    brief = response.json()
    assert brief["next_shift"]["id"] == str(shift_id)
    assert brief["prep"]["business_date"] == brief["prep"]["today"] == "2026-11-13"


def test_price_rises_keep_precision_count_limit_and_tenant_scope(friday, saturday):
    client, engine, _ = friday
    with Session(engine) as session:
        ingredients = []
        for tenant in (R, OTHER_ID):
            item = db.Ingredient(
                id=uuid4(),
                restaurant_id=tenant,
                name="Synthetic ingredient",
                base_unit="g",
                unit_cost=Decimal("0.500000"),
                currency="USD",
            )
            session.add(item)
            session.flush()
            ingredients.append(item)
            for hour in (10, 11, 12, 13):
                session.add(
                    db.IngredientCostChange(
                        restaurant_id=tenant,
                        ingredient_id=item.id,
                        old_unit_cost=Decimal("0.123456"),
                        new_unit_cost=Decimal("0.234567"),
                        changed_at=utc(f"2026-11-13T{hour}:00"),
                    )
                )
        # A price reduction and a rise within the restaurant's tolerance (exactly 5%,
        # SCRUM-88) are not reported. A rise this morning, before the shift, is: the
        # brief covers yesterday's start up to now, so it is never missed.
        for at, old, new in [
            ("2026-11-14T02:00", "1", "2"),  # Saturday 04:00, before "now" (10:00 UTC)
            ("2026-11-14T11:00", "1", "3"),  # after "now" (10:00 UTC): not yet
            ("2026-11-13T14:00", "2", "1"),
            ("2026-11-13T15:00", "1", "1.05"),
        ]:
            session.add(
                db.IngredientCostChange(
                    restaurant_id=R,
                    ingredient_id=ingredients[0].id,
                    old_unit_cost=Decimal(old),
                    new_unit_cost=Decimal(new),
                    changed_at=utc(at),
                )
            )
        other_id = str(ingredients[1].id)
        session.commit()
    brief = client.get(URL).json()
    assert brief["price_rise_count"] == 5 and len(brief["price_rises"]) == 3
    assert [rise["changed_at"] for rise in brief["price_rises"]] == [
        "2026-11-14T02:00:00Z",  # this morning's rise comes first
        "2026-11-13T13:00:00Z",
        "2026-11-13T12:00:00Z",
    ]
    assert (brief["price_rises_since"], brief["price_rises_until"]) == (
        "2026-11-13T02:00:00Z",
        "2026-11-14T10:00:00Z",
    )
    assert other_id not in str(brief)
    assert brief["can_open_sales_records"] is True  # the owner
    # The evidence pages cover exactly the brief's window when given its end.
    until = brief["price_rises_until"]
    same = client.get(
        URL + "/price-evidence", params={"business_date": "2026-11-13", "until": until}
    )
    assert (same.json()["starts_at"], same.json()["ends_at"]) == (brief["price_rises_since"], until)
    assert same.json()["record_count"] == brief["price_rise_count"]
    earlier = client.get(
        URL + "/price-evidence",
        params={"business_date": "2026-11-13", "until": "2026-11-14T02:00:00Z"},
    ).json()
    assert earlier["record_count"] == 4  # this morning's 04:00 rise is not yet included
    before_start = client.get(
        URL + "/price-evidence",
        params={"business_date": "2026-11-13", "until": "2026-11-12T00:00:00Z"},
    )
    assert before_start.status_code == 422
    first = client.get(URL + "/price-evidence?business_date=2026-11-13&limit=2")
    assert first.status_code == 200, first.text
    assert first.headers["cache-control"] == "no-store"
    second = client.get(URL + "/price-evidence?business_date=2026-11-13&limit=2&offset=2").json()
    page = first.json()
    assert page["record_count"] == 5 and page["next_offset"] == 2
    third = client.get(URL + "/price-evidence?business_date=2026-11-13&limit=2&offset=4").json()
    assert second["next_offset"] == 4 and third["next_offset"] is None
    records = page["records"] + second["records"] + third["records"]
    assert records[:3] == brief["price_rises"]
    assert len({r["source_id"] for r in records}) == 5
    assert other_id not in str(records)
    assert all(r["old_unit_cost"] == "0.123456" for r in records[1:])
    assert page["timezone"] == "Asia/Beirut"
    with Session(engine) as session:
        assert session.scalar(
            select(db.StaffAudit).where(db.StaffAudit.target == "evidence:brief_prices")
        )


def test_missing_records_produce_no_sales_figures(staff_api, saturday):
    client, _ = staff_api
    login(client)
    brief = client.get(URL).json()
    assert brief["sales"]["status"] == "unavailable" and brief["sales"]["rows"] == []
    assert brief["sold_out"]["rows"] == [] and brief["price_rises"] == []
    assert brief["daily_findings"]["status"] == "unavailable"
    assert brief["daily_findings"]["findings"] == []


def test_daily_finding_reconciles_target_and_all_eight_baseline_days(staff_api, saturday):
    client, engine = staff_api
    login(client)
    target = date(2026, 11, 13)
    weeks = [target - timedelta(weeks=n) for n in range(8, 0, -1)]
    zone = ZoneInfo("Asia/Beirut")
    with Session(engine) as session, session.begin():
        item = session.get(db.MenuItem, seed_id("menu:chicken"))
        actor = session.scalar(select(db.StaffUser.id).where(db.StaffUser.login == "test.owner"))
        for day in [*weeks, target]:
            # An after-midnight sale is still part of the previous business day.
            placed = datetime.combine(day + timedelta(days=1), time(1, 30), zone)
            add_order(
                session,
                R,
                placed,
                [(item, 1, "30.00" if day == target else "100.00")],
                discount="5.00" if day == target else None,
                by=actor,
            )
        # An order from a different hour must never enter the source page.
        add_order(
            session, R, datetime.combine(target, time(12), zone), [(item, 1, "5.00")], by=actor
        )
    daily = client.get(URL).json()["daily_findings"]
    assert daily["status"] == "unusual"
    finding = next(row for row in daily["findings"] if row["hour"] == 1)
    assert [Decimal(finding[k]) for k in ("observed", "expected", "difference")] == [25, 100, -75]
    assert [sample["business_date"] for sample in finding["history"]] == [
        day.isoformat() for day in weeks
    ]
    path = URL + "/daily-sales-evidence"
    params = {"business_date": target.isoformat(), "hour": 1, "limit": 8}
    first = client.get(path, params=params)
    assert first.status_code == 200, first.text
    assert first.headers["Cache-Control"] == "no-store"
    page = first.json()
    assert page["finding"] == finding
    assert page["record_count"] == 9 and page["next_offset"] == 8
    assert [Decimal(order["net_sales"]) for order in page["records"]] == [100] * 8
    second = client.get(path, params={**params, "offset": 8}).json()
    [record] = second["records"]
    assert second["next_offset"] is None
    assert record["business_date"] == target.isoformat()
    assert [Decimal(record[k]) for k in ("gross_sales", "discounts", "net_sales")] == [30, 5, 25]

    assert client.get(path, params={**params, "hour": 24}).status_code == 422
    assert client.get(path, params={**params, "business_date": "2026-11-14"}).status_code == 422
    assert client.get(path.replace(str(R), str(OTHER_ID)), params=params).status_code == 404
    enroll(client)
    login(client, "test.waiter")
    assert client.get(path, params=params).status_code == 403


def test_daily_missing_history_has_no_published_figure(friday, saturday):
    client, _, _ = friday
    result = client.get(URL).json()["daily_findings"]
    assert result["status"] == "insufficient_history"
    assert len(result["missing_dates"]) == 8
    assert result["findings"] == []


def test_brief_requires_report_permission_and_rejects_another_tenant(staff_api):
    client, _ = staff_api
    assert client.get(URL).status_code == 401
    assert client.get(URL + "/notice").status_code == 401
    login(client)
    assert client.get(f"/api/v1/restaurants/{OTHER_ID}/insights/brief").status_code == 404
    enroll(client)
    login(client, "test.waiter")
    assert client.get(URL).status_code == 403
    assert client.get(URL + "/notice").status_code == 403


def test_price_evidence_permissions_dates_empty_and_bounds(staff_api, saturday):
    client, _ = staff_api
    path = URL + "/price-evidence?business_date=2026-11-13"
    assert client.get(path).status_code == 401
    login(client)
    assert client.get(path).json()["records"] == []
    for suffix in ("&limit=0", "&limit=101", "&offset=-1", "&offset=2147483648"):
        assert client.get(path + suffix).status_code == 422
    assert client.get(URL + "/price-evidence?business_date=bad").status_code == 422
    assert client.get(URL + "/price-evidence?business_date=2027-01-01").status_code == 422
    assert client.get(path.replace(str(R), str(OTHER_ID))).status_code == 404
    enroll(client)
    login(client, "test.waiter")
    assert client.get(path).status_code == 403


def test_brief_metric_evidence_reproduces_its_figures_across_pages(friday, saturday):
    client, _, _ = friday
    brief = client.get(URL).json()
    for key in ("sales", "sold_out"):
        result = brief[key]
        body = result["evidence"]["recompute"]
        assert body["period"]["start_date"] == "2026-11-13"
        records = []
        offset = 0
        while offset is not None:
            response = client.post(BASE + f"/insights/evidence?limit=1&offset={offset}", json=body)
            assert response.status_code == 200, response.text
            page = response.json()
            assert page["rows"] == result["rows"]
            records.extend(page["records"])
            offset = page["next_offset"]
        assert len(records) == result["evidence"]["record_count"]
        if key == "sales":
            assert sum(Decimal(r["values"]["net_sales"]) for r in records) == Decimal("22.25")
        else:
            assert sum(Decimal(r["values"]["counted_hours"]) for r in records) == Decimal("3.5")


def test_price_evidence_reaches_records_beyond_fifty_with_stable_timestamp_ties(friday, saturday):
    client, engine, _ = friday
    with Session(engine) as session, session.begin():
        ingredient = db.Ingredient(
            restaurant_id=R,
            name="Synthetic paging ingredient",
            base_unit="g",
            unit_cost=Decimal("1.000061"),
            currency="USD",
        )
        session.add(ingredient)
        # These rises are tiny, so report every rise: tolerance 0.
        session.get(db.Restaurant, R).price_rise_tolerance_percent = Decimal(0)
        session.flush()
        for index in range(61):
            old = Decimal(1) + Decimal(index) / 1_000_000
            session.add(
                db.IngredientCostChange(
                    restaurant_id=R,
                    ingredient_id=ingredient.id,
                    old_unit_cost=old,
                    new_unit_cost=old + Decimal("0.000001"),
                    changed_at=utc("2026-11-13T10:00"),
                )
            )
    first = client.get(URL + "/price-evidence?business_date=2026-11-13").json()
    last = client.get(URL + "/price-evidence?business_date=2026-11-13&offset=50").json()
    assert first["record_count"] == last["record_count"] == 61
    assert len(first["records"]) == 50 and len(last["records"]) == 11
    assert first["next_offset"] == 50 and last["next_offset"] is None
    records = first["records"] + last["records"]
    ids = [record["source_id"] for record in records]
    assert len(set(ids)) == 61 and ids == sorted(ids, reverse=True)
    assert records[0]["new_unit_cost"] == "1.000061"
    assert records[-1]["old_unit_cost"] == "1.000000"
    assert records[:3] == client.get(URL).json()["price_rises"]


def test_price_evidence_runs_from_the_business_day_start_up_to_now(friday, saturday):
    client, engine, _ = friday
    with Session(engine) as session, session.begin():
        ingredient = db.Ingredient(
            restaurant_id=R,
            name="Synthetic boundary ingredient",
            base_unit="piece",
            unit_cost=Decimal(5),
            currency="USD",
        )
        session.add(ingredient)
        session.flush()
        for stamp in (
            "2026-11-13T01:59:59",  # Thursday's business day: out
            "2026-11-13T02:00",  # Friday 04:00: in
            "2026-11-14T01:59:59",
            "2026-11-14T02:00",  # Saturday morning, before the shift: in (SCRUM-88)
            "2026-11-14T10:00",  # exactly "now": not yet (exclusive end)
        ):
            session.add(
                db.IngredientCostChange(
                    restaurant_id=R,
                    ingredient_id=ingredient.id,
                    old_unit_cost=Decimal(1),
                    new_unit_cost=Decimal(2),
                    changed_at=utc(stamp),
                )
            )
    page = client.get(URL + "/price-evidence?business_date=2026-11-13").json()
    assert page["record_count"] == 3
    assert {record["changed_at"] for record in page["records"]} == {
        "2026-11-13T02:00:00Z",
        "2026-11-14T01:59:59Z",
        "2026-11-14T02:00:00Z",
    }


@pytest.fixture
def friday_recipes(friday):
    """Recipes and ingredients this test commits are removed afterwards."""
    yield friday
    with friday[1].begin() as connection:
        connection.execute(text("TRUNCATE recipes, ingredients CASCADE"))


def test_price_rises_show_the_rise_and_the_dishes_they_hit(friday_recipes, saturday):
    client, engine, _ = friday_recipes
    chicken_item = seed_id("menu:chicken")
    with Session(engine) as session:
        garlic = db.Ingredient(
            restaurant_id=R,
            name="Garlic",
            base_unit="g",
            unit_cost=Decimal("0.125"),
            currency="USD",
        )
        salt = db.Ingredient(
            restaurant_id=R, name="Salt", base_unit="g", unit_cost=Decimal("0.01"), currency="USD"
        )
        plate = db.Recipe(
            restaurant_id=R,
            name="Chicken plate",
            yield_quantity=1,
            yield_unit="piece",
            menu_item_id=chicken_item,
        )
        session.add_all([garlic, salt, plate])
        session.flush()
        add_component(session, R, plate.id, ingredient_id=garlic.id, quantity=Decimal(5), unit="g")
        for item, old, new, hour in [(garlic, "0.1", "0.125", 10), (salt, "0", "0.01", 11)]:
            session.add(
                db.IngredientCostChange(
                    restaurant_id=R,
                    ingredient_id=item.id,
                    old_unit_cost=Decimal(old),
                    new_unit_cost=Decimal(new),
                    changed_at=utc(f"2026-11-13T{hour}:00"),
                )
            )
        session.commit()

    brief = client.get(URL).json()
    evidence = client.get(URL + "/price-evidence?business_date=2026-11-13").json()

    by_name = {rise["name"]: rise for rise in brief["price_rises"]}
    # The same rounding and dishes as …/insights/price-rises (SCRUM-88).
    assert by_name["Garlic"]["rise_percent"] == "25.00"
    assert by_name["Garlic"]["dishes"] == [
        {"menu_item_id": str(chicken_item), "name": "Chicken plate"}
    ]
    assert (by_name["Salt"]["rise_percent"], by_name["Salt"]["dishes"]) == (None, [])
    assert evidence["records"] == brief["price_rises"]


def test_the_kitchen_role_reads_the_brief_but_not_the_owner_reports(friday, saturday):
    client, engine, _ = friday
    enroll(client, "Kitchen")
    login(client, "test.waiter")  # the enrolled member, here with the Kitchen role

    brief = client.get(URL)
    assert brief.status_code == 200
    # Sales and sold-out records still need reports.read, so the screen hides them.
    assert brief.json()["can_open_sales_records"] is False
    evidence = client.get(URL + "/price-evidence?business_date=2026-11-13")
    assert evidence.status_code == 200, evidence.text
    # Older supplier costs are report data: outside the brief's window they need reports.read.
    with Session(engine) as session, session.begin():
        item = db.Ingredient(
            restaurant_id=R, name="Sumac", base_unit="g", unit_cost=Decimal("0.3"), currency="USD"
        )
        session.add(item)
        session.flush()
        session.add(
            db.IngredientCostChange(
                restaurant_id=R,
                ingredient_id=item.id,
                old_unit_cost=Decimal("0.1"),
                new_unit_cost=Decimal("0.3"),
                changed_at=utc("2026-11-05T12:00"),
            )
        )
    for params in (
        {"business_date": "2026-11-05"},
        {"business_date": "2026-11-13", "since": "2026-11-04T02:00:00Z"},
        {
            "business_date": brief.json()["business_date"],
            "since": "2026-11-04T02:00:00Z",
            "until": brief.json()["price_rises_until"],
            "brief_id": brief.json()["price_evidence_brief_id"],
        },
    ):
        older = client.get(URL + "/price-evidence", params=params)
        assert older.status_code == 403, params
        assert older.json()["code"] == "permission_denied"
    with Session(engine) as session:
        denials = session.scalars(
            select(db.StaffAudit)
            .join(db.StaffUser, db.StaffAudit.actor_id == db.StaffUser.id)
            .where(
                db.StaffUser.login == "test.waiter",
                db.StaffAudit.restaurant_id == R,
                db.StaffAudit.action == "reports.read",
                db.StaffAudit.outcome == "denied",
                db.StaffAudit.target == "evidence:brief_prices",
            )
        ).all()
        assert len(denials) == 3
    # Order-level sales of any past hour still need reports.read, even inside the brief.
    historical = client.get(
        URL + "/daily-sales-evidence", params={"business_date": "2026-11-10", "hour": 20}
    )
    assert historical.status_code == 403
    # brief.read opens only the brief: the owner reports still need reports.read.
    assert client.get(BASE + "/insights/giveaways").status_code == 403
    assert client.get(BASE + "/insights/price-rises").status_code == 403


def test_a_waiter_still_cannot_read_the_brief(friday, saturday):
    client, _, _ = friday
    enroll(client, "Waiter")
    login(client, "test.waiter")

    assert client.get(URL).status_code == 403


@pytest.mark.parametrize(
    ("last_service", "rise_at", "expected_start"),
    [
        (date(2026, 11, 14), "2026-11-14T20:00", "2026-11-14T02:00:00Z"),
        (date(2026, 10, 10), "2026-11-16T20:00", "2026-10-17T09:45:00Z"),
    ],
    ids=["chef_rotation", "31_day_window"],
)
def test_a_rise_after_the_last_service_is_in_another_chefs_first_brief(
    friday, saturday, last_service, rise_at, expected_start
):
    client, engine, _ = friday
    _, chef = enroll(client, "Kitchen")
    week = last_service - timedelta(days=last_service.weekday())
    with Session(engine) as session, session.begin():
        owner = session.scalar(
            select(db.StaffMember).where(db.StaffMember.restaurant_id == R, db.StaffMember.is_owner)
        )
        session.add(db.StaffWeek(restaurant_id=R, week_start=week, version=1))
        session.flush()
        # Tuesday is the Kitchen chef's first shift. Another shift is in progress
        # when the chef opens the notice and must not count as a completed service.
        session.add(db.StaffWeek(restaurant_id=R, week_start=date(2026, 11, 16), version=1))
        session.flush()
        session.add(
            db.StaffShift(
                restaurant_id=R,
                week_start=date(2026, 11, 16),
                member_id=chef["id"],
                starts_at=utc("2026-11-17T10:30"),
                ends_at=utc("2026-11-17T19:00"),
            )
        )
        session.add(
            db.StaffShift(
                restaurant_id=R,
                week_start=date(2026, 11, 16),
                member_id=owner.id,
                starts_at=utc("2026-11-17T09:30"),
                ends_at=utc("2026-11-17T10:15"),
            )
        )
        session.add(
            db.StaffShift(
                restaurant_id=R,
                week_start=week,
                member_id=owner.id,
                starts_at=utc(f"{last_service}T10:30"),
                ends_at=utc(f"{last_service}T19:00"),
            )
        )
        item = db.Ingredient(
            restaurant_id=R, name="Tahini", base_unit="g", unit_cost=Decimal("0.2"), currency="USD"
        )
        session.add(item)
        session.flush()
        session.add(
            db.IngredientCostChange(
                restaurant_id=R,
                ingredient_id=item.id,
                old_unit_cost=Decimal("0.1"),
                new_unit_cost=Decimal("0.2"),
                changed_at=utc(rise_at),
            )
        )
    saturday.today = date(2026, 11, 17)  # Tuesday
    saturday.now = utc("2026-11-17T09:45")
    login(client, "test.waiter")  # the Kitchen chef, who has no earlier shift

    notice = client.get(URL + "/notice").json()
    brief = client.get(URL, params={"shift_id": notice["shift"]["id"]}).json()

    # The window reaches back to the restaurant's previous service, not just Monday.
    assert brief["previous_shift"] is None
    assert brief["price_rises_since"] == expected_start
    assert [rise["changed_at"] for rise in brief["price_rises"]] == [rise_at + ":00Z"]
    window = {
        "business_date": brief["business_date"],
        "since": brief["price_rises_since"],
        "until": brief["price_rises_until"],
    }
    current = client.get(URL + "/price-evidence", params=window)
    assert current.status_code == 200, current.text

    # Opening evidence later, including after another shift ends, uses the issued window.
    window["brief_id"] = brief["price_evidence_brief_id"]
    for now in (saturday.now + timedelta(seconds=1), utc("2026-11-17T10:16")):
        saturday.now = now
        response = client.get(URL + "/price-evidence", params=window)
        assert response.status_code == 200, response.text
        assert response.json()["records"] == brief["price_rises"]
    evidence = response.json()
    assert evidence["record_count"] == brief["price_rise_count"] == 1
    assert (evidence["starts_at"], evidence["ends_at"]) == (
        brief["price_rises_since"],
        brief["price_rises_until"],
    )
