"""Time clock retries, scheduled/actual comparison and payroll permission."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import event, select, update

from app.models import StaffClockEntry, StaffSensitiveAudit
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api


def test_clock_retries_are_idempotent_and_payroll_requires_a_grant(staff_api, request):
    client, engine = staff_api

    def use_restaurant_timezone(connection):
        connection.exec_driver_sql("SET LOCAL TIME ZONE 'Asia/Beirut'")

    event.listen(engine, "begin", use_restaurant_timezone)
    request.addfinalizer(lambda: event.remove(engine, "begin", use_restaurant_timezone))
    login(client)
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

    url = BASE + "/staff/time-clock"
    report = BASE + "/staff/payroll"
    period = {"start_date": week.isoformat(), "end_date": week.isoformat()}
    fresh = client.get(url).json()
    assert fresh == {"version": 0, "clocked_in": False, "starts_at": None, "ends_at": None}
    body = {"clocked_in": True, "version": 0}
    opened = client.put(url, json=body)
    assert opened.status_code == 200, opened.text
    assert opened.json()["clocked_in"] is True
    assert opened.json()["starts_at"].endswith("Z")
    assert client.put(url, json=body).json() == opened.json()
    close_body = {"clocked_in": False, "version": 1}
    closed = client.put(url, json=close_body)
    assert closed.status_code == 200, closed.text
    assert closed.json()["ends_at"].endswith("Z")
    assert closed.json()["version"] == 2
    assert client.put(url, json=close_body).json() == closed.json()
    assert client.put(url, json=body).status_code == 409
    assert client.get(report, params=period).status_code == 403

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
    totals = client.get(report, params=period)
    assert totals.status_code == 200, totals.text
    row = next(row for row in totals.json()["rows"] if row["login"] == "test.waiter")
    assert row["scheduled_seconds"] == 4 * 3600
    assert row["actual_seconds"] == 3 * 3600
    assert row["open_punch"] is False

    with engine.connect() as conn:
        actions = list(
            conn.scalars(
                select(StaffSensitiveAudit.action).where(
                    StaffSensitiveAudit.target == employee["id"]
                )
            )
        )
    assert actions.count("staff.time_clock.read") == 1
    assert actions.count("staff.time_clock.update") == 2
    assert actions.count("staff.payroll.read") == 1
