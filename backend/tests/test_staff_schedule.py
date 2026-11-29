"""Managers can publish shifts and staff only receive their own rota."""

from datetime import datetime, time, timedelta

from tests.test_staff_access import BASE, PASSWORD, enroll, login
from tests.test_staff_access import staff_api as staff_api


def test_publish_and_employee_scope(staff_api):
    client, _ = staff_api
    login(client)
    _, manager = enroll(client, "Manager")
    people = BASE + "/staff/memberships"
    roles = client.get(BASE + "/staff/roles").json()
    waiter_id = next(role["id"] for role in roles if role["name"] == "Waiter")
    enrolled = client.post(
        people, json={"login": "shift.employee", "password": PASSWORD, "role_id": waiter_id}
    )
    assert enrolled.status_code == 201, enrolled.text
    member = enrolled.json()

    url = BASE + "/staff/schedule"
    login(client, "test.waiter")
    initial = client.get(url, params={"manage": "true"})
    assert initial.status_code == 200, initial.text
    version = initial.json()["version"]
    week = datetime.fromisoformat(initial.json()["week_start"]).date()
    starts = datetime.combine(week, time(23))
    ends = starts + timedelta(hours=3)
    body = {
        "week_start": week.isoformat(),
        "version": version,
        "shifts": [
            {
                "member_id": member["id"],
                "starts_at": starts.isoformat(),
                "ends_at": ends.isoformat(),
            },
            {
                "member_id": manager["id"],
                "starts_at": starts.isoformat(),
                "ends_at": ends.isoformat(),
            },
        ],
    }
    sent = client.put(url, json=body)
    assert sent.status_code == 200, sent.text
    assert sent.json()["version"] == version + 1
    assert len(sent.json()["shifts"]) == 2
    assert client.put(url, json=body).status_code == 409

    login(client, "shift.employee")
    preview = client.get(url, params={"preview": True}).json()
    assert week.isoformat() in preview["published_weeks"]
    assert preview["shifts"] == []
    employee = client.get(url).json()
    assert [shift["member_id"] for shift in employee["shifts"]] == [member["id"]]
    assert employee["members"] == []
    assert client.get(url, params={"manage": True}).status_code == 403
    assert client.put(url, json=body).status_code == 403
