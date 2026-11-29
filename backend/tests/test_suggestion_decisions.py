"""Daily suggestion decision semantics through the staff API and PostgreSQL."""

from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.insights import suggestions
from app.models import StaffRole, StaffSensitiveAudit, StaffUser, SuggestionDecision
from scripts.seed import RESTAURANT_ID
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api

URL = BASE + "/insights/suggestions"


def _candidate(seq, kind):
    return SimpleNamespace(
        fingerprint=f"{seq:064x}",
        kind=kind,
        subject=f"subject-{seq}",
        title=f"Suggestion {seq}",
        effect_amount=Decimal("3.25"),
        effect_unit="minutes" if kind == "service" else "USD",
        price_change=None,
        evidence={"summary": "Recorded comparison", "details": [{"label": "Orders", "value": "8"}]},
    )


def _id(seq):
    return f"{seq:064x}"


def _decision(client, seq, choice, **body):
    return client.post(f"{URL}/{_id(seq)}/decision", json={"decision": choice, **body})


def _audit_events(session):
    actor = select(StaffUser.id).where(StaffUser.login == "test.owner").scalar_subquery()
    return session.scalars(
        select(StaffSensitiveAudit).where(
            StaffSensitiveAudit.action == "suggestions.decide",
            StaffSensitiveAudit.actor_id == actor,
        )
    ).all()


def test_list_reads_available_sources_against_a_migrated_restaurant(staff_api):
    client, _ = staff_api
    login(client)
    response = client.get(URL)
    assert response.status_code == 200, response.text
    assert response.json()["timezone"] == "Asia/Beirut"
    assert len(response.json()["suggestions"]) <= 3


def test_decline_refills_list_and_material_changes_can_reappear(staff_api, monkeypatch):
    client, engine = staff_api
    login(client)
    proposals = [
        _candidate(seq, kind) for seq, kind in enumerate(("cost", "prep", "service", "sales"))
    ]
    monkeypatch.setattr(suggestions, "candidates", lambda *_: proposals)
    listing = client.get(URL)
    assert listing.status_code == 200, listing.text
    assert listing.headers["Cache-Control"] == "no-store"
    assert listing.json()["can_decide"]
    assert [row["kind"] for row in listing.json()["suggestions"]] == ["service", "cost", "sales"]
    response = _decision(client, 0, "declined", reason="  Already planned  ")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "decision": "declined",
        "execution_status": "not_requested",
        "price_approval_id": None,
    }
    assert _decision(client, 0, "declined").json() == response.json()
    assert _decision(client, 0, "approved").status_code == 409
    assert [row["kind"] for row in client.get(URL).json()["suggestions"]] == [
        "service",
        "sales",
        "prep",
    ]

    # Same subject, changed facts, new signature.
    updated = _candidate(4, "cost")
    updated.subject = proposals[0].subject
    proposals[0] = updated
    assert [row["id"] for row in client.get(URL).json()["suggestions"]] == [_id(2), _id(4), _id(3)]
    with Session(engine) as session:
        assert session.get(SuggestionDecision, (RESTAURANT_ID, _id(0))).reason == "Already planned"
        events = _audit_events(session)
        assert [(event.target, event.detail) for event in events] == [(_id(0), "declined")]


def test_approval_persists_without_execution_and_stale_ids_are_refused(staff_api, monkeypatch):
    client, engine = staff_api
    login(client)
    proposals = [_candidate(0, "cost"), _candidate(1, "service")]
    monkeypatch.setattr(suggestions, "candidates", lambda *_: proposals)
    url = BASE + "/menu"
    original_menu = client.get(url).json()
    assert _decision(client, 5, "approved").status_code == 409
    assert _decision(client, 0, "approved", reason="invalid").status_code == 422
    response = _decision(client, 0, "approved")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "decision": "approved",
        "execution_status": "manual",
        "price_approval_id": None,
    }
    assert _decision(client, 1, "approved").json()["execution_status"] == "manual"
    assert _decision(client, 0, "approved").json() == response.json()
    assert client.get(url).json() == original_menu
    rows = client.get(URL).json()["suggestions"]
    assert [row["decision"] for row in rows] == ["approved", "approved"]
    with Session(engine) as session:
        events = _audit_events(session)
        assert len(events) == 2 and all(event.actor_id is not None for event in events)
        stored = session.get(SuggestionDecision, (RESTAURANT_ID, _id(0)))
        assert stored.proposal["expected_effect"] == {
            "amount": "3.25",
            "unit": "USD",
        }
        stored.business_date -= timedelta(days=1)
        session.commit()
    assert [row["id"] for row in client.get(URL).json()["suggestions"]] == [_id(1)]


def test_reports_permission_does_not_allow_recording_owner_decisions(staff_api, monkeypatch):
    client, engine = staff_api
    assert client.get(URL).status_code == 401
    login(client)
    role, _ = enroll(client, "Manager")
    with Session(engine) as session:
        staff_role = session.scalar(select(StaffRole).where(StaffRole.id == role["id"]))
        staff_role.permissions = [*staff_role.permissions, "reports.read"]
        session.commit()
    login(client, "test.waiter")
    monkeypatch.setattr(suggestions, "candidates", lambda *_: [_candidate(0, "cost")])
    listing = client.get(URL)
    assert listing.status_code == 200 and not listing.json()["can_decide"]
    assert _decision(client, 0, "approved").status_code == 403
