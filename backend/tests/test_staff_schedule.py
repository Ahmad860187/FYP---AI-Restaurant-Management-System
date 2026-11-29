"""Managers can publish shifts and staff only receive their own rota."""

import json
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from app import scheduling
from tests.test_staff_access import BASE, PASSWORD, enroll, login
from tests.test_staff_access import staff_api as staff_api


def test_publish_and_employee_scope(staff_api, monkeypatch):
    client, _ = staff_api
    owner_id = login(client).json()["user_id"]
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
    manager_id = login(client, "test.waiter").json()["user_id"]
    initial = client.get(url, params={"manage": "true"})
    assert initial.status_code == 200, initial.text
    version = initial.json()["version"]
    week = datetime.fromisoformat(initial.json()["week_start"]).date() + timedelta(weeks=1)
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
    ids = {shift["member_id"]: shift["id"] for shift in sent.json()["shifts"]}

    login(client)
    assert client.get(url, params={"preview": True}).json()["published_weeks"] == []
    employee_id = login(client, "shift.employee").json()["user_id"]
    preview = client.get(url, params={"preview": True}).json()
    assert week.isoformat() in preview["published_weeks"]
    assert preview["unread_weeks"] == [week.isoformat()]
    assert preview["shifts"] == []
    employee = client.get(url).json()
    assert [shift["member_id"] for shift in employee["shifts"]] == [member["id"]]
    assert employee["members"] == []
    seen = {"week_start": week.isoformat(), "version": employee["notice_version"]}
    assert client.post(url + "/seen", json=seen).status_code == 204
    assert client.get(url, params={"preview": True}).json()["unread_weeks"] == []
    assert client.get(url, params={"manage": True}).status_code == 403
    assert client.put(url, json=body).status_code == 403

    login(client, "test.waiter")
    manager_preview = client.get(url, params={"preview": True}).json()
    assert (
        client.post(
            url + "/seen", json={**seen, "version": manager_preview["notice_version"]}
        ).status_code
        == 204
    )
    body["version"] = sent.json()["version"]
    body["shifts"][0].update(
        id=ids[member["id"]],
        starts_at=(starts + timedelta(minutes=30)).isoformat(),
    )
    updated = client.put(url, json=body)
    assert updated.status_code == 200, updated.text
    assert {shift["member_id"]: shift["id"] for shift in updated.json()["shifts"]} == ids
    assert client.get(url, params={"preview": True}).json()["unread_weeks"] == []
    login(client, "shift.employee")
    assert client.post(url + "/seen", json=seen).status_code == 204
    assert client.get(url, params={"preview": True}).json()["unread_weeks"] == [week.isoformat()]

    login(client, "test.waiter")
    body["version"] = updated.json()["version"]
    removed = client.put(url, json={**body, "shifts": body["shifts"][1:]})
    assert removed.status_code == 200, removed.text
    login(client, "shift.employee")
    result = client.get(url).json()
    assert result["shifts"] == []
    assert result["unread_weeks"] == [week.isoformat()]

    login(client)
    # The append-only archive deliberately keeps events from earlier tests.
    actors = {owner_id, manager_id, employee_id}
    events = [
        record
        for record in client.get(BASE + "/staff/access-events").json()
        if record["actor_id"] in actors
    ]
    publishes = [event for event in events if event["action"] == "staff.schedule.publish"]
    assert len(publishes) == 3
    assert all(event["target"] == week.isoformat() for event in publishes)
    change = next(
        entry
        for entry in map(lambda event: json.loads(event["detail"]), publishes)
        if entry["after"]["version"] == updated.json()["version"]
    )
    assert [shift["id"] for shift in change["before"]["shifts"]] == [ids[member["id"]]]
    assert [shift["id"] for shift in change["after"]["shifts"]] == [ids[member["id"]]]
    reads = [event for event in events if event["action"] == "staff.schedule.read"]
    assert len(reads) == 1
    targets = json.loads(reads[0]["detail"])["members"]
    assert member["id"] in targets
    assert manager["id"] not in targets

    zone = ZoneInfo(initial.json()["timezone"])
    now = (starts + timedelta(minutes=15)).replace(tzinfo=zone)
    monkeypatch.setattr(scheduling, "_restaurant_clock", lambda *_: (zone, now))
    login(client, "test.waiter")
    body.update(version=removed.json()["version"], shifts=body["shifts"][1:])
    settled = client.get(url, params={"manage": True, "week_start": week.isoformat()}).json()
    assert settled["shifts"][0]["has_started"]
    for shifts in (
        [],
        [
            {
                **body["shifts"][0],
                "id": ids[manager["id"]],
                "ends_at": (ends + timedelta(hours=1)).isoformat(),
            }
        ],
        [*body["shifts"], {**body["shifts"][0], "member_id": member["id"]}],
    ):
        refusal = client.put(url, json={**body, "shifts": shifts})
        assert refusal.status_code == 422, refusal.text
        assert refusal.json()["code"] == "shift_has_started"
    kept = client.put(url, json=body)
    assert kept.status_code == 200, kept.text
    assert kept.json()["shifts"][0]["id"] == ids[manager["id"]]

    # The original slot can be reused when its existing ID is explicitly moved elsewhere.
    begins = starts + timedelta(days=1)
    slot = {
        "member_id": member["id"],
        "starts_at": begins.isoformat(),
        "ends_at": (begins + timedelta(hours=2)).isoformat(),
    }
    body = {**body, "version": kept.json()["version"], "shifts": [*body["shifts"], slot]}
    added = client.put(url, json=body)
    assert added.status_code == 200, added.text
    original = next(shift for shift in added.json()["shifts"] if shift["member_id"] == member["id"])
    moved = {
        **slot,
        "id": original["id"],
        "starts_at": slot["ends_at"],
        "ends_at": (begins + timedelta(hours=4)).isoformat(),
    }
    updated = client.put(
        url,
        json={
            **body,
            "version": added.json()["version"],
            "shifts": [body["shifts"][0], slot, moved],
        },
    )
    assert updated.status_code == 200, updated.text
    employee_shifts = [
        shift for shift in updated.json()["shifts"] if shift["member_id"] == member["id"]
    ]
    assert len(employee_shifts) == 2
    assert employee_shifts[0]["id"] != original["id"]
    assert employee_shifts[1]["id"] == original["id"]
