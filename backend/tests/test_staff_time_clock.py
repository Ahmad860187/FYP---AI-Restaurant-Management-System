"""Time clock retries, scheduled/actual comparison and payroll permission."""

import json
from datetime import datetime, time, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import event, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models import Restaurant, StaffAudit, StaffClockEntry, StaffMember, StaffSensitiveAudit
from scripts.seed import RESTAURANT_ID
from scripts.staff import bootstrap
from tests.conftest import alembic_config
from tests.test_staff_access import BASE, PASSWORD, enroll, login
from tests.test_staff_access import staff_api as staff_api

CLOCK = BASE + "/staff/time-clock"
PAYROLL = BASE + "/staff/payroll"


def test_clock_retries_are_idempotent_and_payroll_requires_a_grant(staff_api, request):
    client, engine = staff_api

    def use_restaurant_timezone(connection):
        connection.exec_driver_sql("SET LOCAL TIME ZONE 'Asia/Beirut'")

    event.listen(engine, "begin", use_restaurant_timezone)
    request.addfinalizer(lambda: event.remove(engine, "begin", use_restaurant_timezone))
    owner_actor = UUID(login(client).json()["user_id"])
    _, employee = enroll(client)
    schedule = BASE + "/staff/schedule"
    current = client.get(schedule).json()
    week = datetime.fromisoformat(current["week_start"]).date() + timedelta(weeks=1)
    starts_at = datetime.combine(week, time(20))
    ends_at = starts_at + timedelta(hours=5)
    sent = client.put(
        schedule,
        json={
            "week_start": week.isoformat(),
            "version": 0,
            "shifts": [
                {
                    "member_id": employee["id"],
                    "starts_at": starts_at.isoformat(),
                    "ends_at": ends_at.isoformat(),
                }
            ],
        },
    )
    assert sent.status_code == 200, sent.text
    login(client, "test.waiter")

    period = {"start_date": week.isoformat(), "end_date": week.isoformat()}
    fresh = client.get(CLOCK).json()
    assert fresh == {"version": 0, "clocked_in": False, "starts_at": None, "ends_at": None}
    body = {"clocked_in": True, "version": 0}
    opened = client.put(CLOCK, json=body)
    assert opened.status_code == 200, opened.text
    assert opened.json()["clocked_in"] is True
    assert opened.json()["starts_at"].endswith("Z")
    assert client.put(CLOCK, json=body).json() == opened.json()
    assert client.get(CLOCK).json() == opened.json()
    close_body = {"clocked_in": False, "version": 1}
    closed = client.put(CLOCK, json=close_body)
    assert closed.status_code == 200, closed.text
    assert closed.json()["ends_at"].endswith("Z")
    assert closed.json()["version"] == 2
    assert client.put(CLOCK, json=close_body).json() == closed.json()
    assert client.put(CLOCK, json=body).status_code == 409
    assert client.get(PAYROLL, params=period).status_code == 403
    scope = {**period, "member_id": employee["id"]}
    assert client.get(PAYROLL + "/evidence", params=scope).status_code == 403

    zone = ZoneInfo(current["timezone"])
    with engine.begin() as conn:
        conn.execute(
            update(StaffClockEntry)
            .where(StaffClockEntry.member_id == employee["id"])
            .values(
                starts_at=starts_at.replace(tzinfo=zone) + timedelta(hours=1),
                ends_at=ends_at.replace(tzinfo=zone),
            )
        )
    login(client)
    totals = client.get(PAYROLL, params=period)
    assert totals.status_code == 200, totals.text
    row = next(row for row in totals.json()["rows"] if row["login"] == "test.waiter")
    assert row["scheduled_seconds"] == 4 * 3600
    assert row["actual_seconds"] == 3 * 3600
    assert row["open_punch"] is False

    with Session(engine) as session:
        for event_model in (StaffAudit, StaffSensitiveAudit):
            assert not session.scalar(
                select(event_model.id)
                .where(
                    event_model.target == employee["id"],
                    event_model.action == "staff.time_clock.read",
                )
                .limit(1)
            )
        punches = session.scalars(
            select(StaffSensitiveAudit).where(
                StaffSensitiveAudit.target == employee["id"],
                StaffSensitiveAudit.action == "staff.time_clock.update",
            )
        )
        snapshots = {
            data["after"]["version"]: data for data in (json.loads(p.detail) for p in punches)
        }
        [audit] = session.scalars(
            select(StaffSensitiveAudit).where(
                StaffSensitiveAudit.actor_id == owner_actor,
                StaffSensitiveAudit.action == "staff.payroll.read",
            )
        )
        members = session.scalars(
            select(StaffMember.id).where(StaffMember.restaurant_id == RESTAURANT_ID)
        ).all()
    assert snapshots == {
        1: {"before": fresh, "after": opened.json()},
        2: {"before": opened.json(), "after": closed.json()},
    }
    assert audit.target == f"{week.isoformat()}..{week.isoformat()}"
    assert set(json.loads(audit.detail)["members"]) == {str(member) for member in members}
    page = client.get(PAYROLL + "/evidence", params={**scope, "limit": 1})
    assert page.status_code == 200, page.text
    assert page.headers["Cache-Control"] == "no-store"
    first = page.json()
    assert first["row"] == row and first["record_count"] == 2 and first["next_offset"] == 1
    [planned] = first["records"]
    second = client.get(PAYROLL + "/evidence", params={**scope, "offset": 1}).json()
    [worked] = second["records"]
    assert second["next_offset"] is None
    assert planned["kind"] == "shift"
    assert worked["kind"] == "punch"
    assert planned["counted_until"] == worked["counted_until"]
    assert planned["ends_at"] == worked["ends_at"] != planned["counted_until"]
    assert planned["counted_microseconds"] // 1_000_000 == row["scheduled_seconds"]
    assert worked["counted_microseconds"] // 1_000_000 == row["actual_seconds"]


def test_payroll_reports_an_open_punch_and_excludes_other_restaurants(staff_api):
    client, engine = staff_api
    login(client)
    enroll(client)
    login(client, "test.waiter")
    opened = client.put(CLOCK, json={"clocked_in": True, "version": 0})
    assert opened.status_code == 200, opened.text
    local = datetime.fromisoformat(opened.json()["starts_at"]).astimezone(ZoneInfo("Asia/Beirut"))
    day = local.date()
    with Session(engine) as session:
        other_tenant = uuid4()
        session.add(
            Restaurant(id=other_tenant, name="Synthetic other restaurant", menu_currency="USD")
        )
        session.flush()
        bootstrap(session, other_tenant, "another.payroll", PASSWORD)
        other_member = session.scalar(
            select(StaffMember.id).where(StaffMember.restaurant_id == other_tenant)
        )
        start = datetime.combine(day, time(9), local.tzinfo)
        session.add(
            StaffClockEntry(
                restaurant_id=other_tenant,
                member_id=other_member,
                version=2,
                starts_at=start,
                ends_at=start + timedelta(hours=8),
            )
        )
        session.commit()

    login(client)
    result = client.get(
        PAYROLL, params={"start_date": day.isoformat(), "end_date": day.isoformat()}
    )
    assert result.status_code == 200, result.text
    rows = {row["login"]: row for row in result.json()["rows"]}
    assert set(rows) == {"test.owner", "test.waiter"}
    assert rows["test.waiter"]["open_punch"] is True
    assert rows["test.waiter"]["actual_seconds"] == 0
    assert rows["test.owner"]["actual_seconds"] == 0
    period = {"start_date": day.isoformat(), "end_date": day.isoformat()}
    response = client.get(
        PAYROLL + "/evidence",
        params={
            **period,
            "member_id": rows["test.waiter"]["member_id"],
        },
    )
    [source] = response.json()["records"]
    assert source["kind"] == "punch" and source["counted_microseconds"] is None
    assert source["ends_at"] is None and response.json()["row"] == rows["test.waiter"]
    other = client.get(PAYROLL + "/evidence", params={**period, "member_id": other_member})
    assert other.status_code == 404


def test_payroll_explains_a_reversed_period(staff_api):
    client, _ = staff_api
    login(client)
    result = client.get(PAYROLL, params={"start_date": "2026-11-29", "end_date": "2026-11-28"})
    assert result.status_code == 422
    assert result.json()["code"] == "invalid_payroll_period"
    assert result.json()["message"] == "The end date must be on or after the start date."


def test_time_clock_downgrade_preserves_punches(staff_api):
    client, engine = staff_api
    login(client)
    assert client.put(CLOCK, json={"clocked_in": True, "version": 0}).status_code == 200
    migration = ScriptDirectory.from_config(alembic_config("")).get_revision("0028").module
    with engine.begin() as connection:
        with (
            pytest.raises(
                DBAPIError, match="Cannot downgrade the time clock with recorded punches"
            ) as refused,
            connection.begin_nested(),
            Operations.context(MigrationContext.configure(connection)),
        ):
            migration.downgrade()
        assert refused.value.orig.sqlstate == "55000"
        assert len(connection.scalars(select(StaffClockEntry.id)).all()) == 1
