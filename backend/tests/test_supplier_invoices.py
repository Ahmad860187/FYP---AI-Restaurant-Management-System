"""A confirmed invoice is the source of the exact cost used in its finding."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app import models as db
from app.insights.metrics import _restaurant
from app.recipes import change_ingredient_cost
from scripts.seed import RESTAURANT_ID
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api

INVOICES = BASE + "/supplier-invoices"


@pytest.fixture
def invoice_api(staff_api):
    yield staff_api
    _, engine = staff_api
    with engine.begin() as connection:
        # Each staff_api starts with a clean synthetic database. Remove invoices
        # and their cost history before another suite uses the shared test engine.
        connection.execute(text("TRUNCATE supplier_invoices CASCADE"))
        connection.execute(delete(db.Ingredient).where(db.Ingredient.name == "Synthetic flour"))


def invoice_setup(engine):
    with Session(engine, expire_on_commit=False) as session, session.begin():
        item = db.Ingredient(
            restaurant_id=RESTAURANT_ID,
            name="Synthetic flour",
            base_unit="g",
            currency="USD",
            unit_cost=Decimal("0.002000"),
        )
        session.add(item)
        session.flush()
        day = _restaurant(session, RESTAURANT_ID).today
    return day, item.id


def body_for(day, item):
    return {
        "supplier": "Synthetic supplier",
        "invoice_date": day.isoformat(),
        "currency": "USD",
        "lines": [
            {"ingredient_id": str(item), "unit": "kg", "quantity": "2.500", "unit_cost": "4.75"}
        ],
    }


def test_invoice_preview_shows_the_recordable_cost_and_flags_large_increases(invoice_api):
    client, engine = invoice_api
    login(client)
    day, item = invoice_setup(engine)
    body = body_for(day, item)
    response = client.post(INVOICES + "/preview", json=body)
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["lines"] == [
        {
            "ingredient_id": str(item),
            "base_unit": "g",
            "current_base_unit_cost": "0.002000",
            "new_base_unit_cost": "0.004750",
            "large_increase": True,
        }
    ]
    body["lines"][0]["unit_cost"] = "4.000"
    boundary = client.post(INVOICES + "/preview", json=body)
    assert boundary.status_code == 200, boundary.text
    assert boundary.json()["lines"][0]["large_increase"] is False
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(db.SupplierInvoice)) == 0
        assert session.scalar(select(func.count()).select_from(db.IngredientCostChange)) == 0
        assert session.get(db.Ingredient, item).unit_cost == Decimal("0.002000")


def test_confirmation_and_replay_keep_exact_invoice_line_for_the_brief(invoice_api):
    client, engine = invoice_api
    actor = login(client).json()["user_id"]
    day, item = invoice_setup(engine)
    assert {
        "id": str(item),
        "name": "Synthetic flour",
        "base_unit": "g",
    } in client.get(INVOICES + "/ingredients").json()["ingredients"]
    before = client.get(BASE + "/menu").json()

    body = body_for(day, item)
    headers = {"Idempotency-Key": str(uuid4())}
    response = client.post(INVOICES, json=body, headers=headers)
    assert response.status_code == 201, response.text
    invoice_id = response.json()["id"]
    retry = client.post(INVOICES, json=body, headers=headers)
    assert retry.status_code == 200
    assert retry.json() == response.json()
    assert (
        client.post(
            INVOICES, json={**body, "supplier": "Other supplier"}, headers=headers
        ).status_code
        == 409
    )
    assert client.get(BASE + "/menu").json() == before

    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(db.SupplierInvoice)) == 1
        line = session.scalars(select(db.SupplierInvoiceLine)).one()
        change = session.scalars(select(db.IngredientCostChange)).one()
        audit = session.scalars(
            select(db.StaffAudit).where(db.StaffAudit.action == "invoices.confirm")
        ).one()
        assert (str(change.changed_by), str(change.invoice_line_id)) == (actor, str(line.id))
        assert audit.target == invoice_id
        assert session.get(db.Ingredient, item).unit_cost == Decimal("0.004750")
        line_id = str(line.id)
    findings = client.get(BASE + "/insights/price-rises", params={"preset": "today"})
    assert findings.status_code == 200, findings.text
    [finding] = findings.json()["findings"]
    assert finding["supplier"] == body["supplier"]
    assert finding["rise_percent"] == "137.50"
    assert finding["new_unit_cost"] == "0.004750"
    source = {
        "invoice_id": invoice_id,
        "line_id": line_id,
        "supplier": body["supplier"],
        "supplier_reference": None,
        "invoice_date": day.isoformat(),
        "quantity": "2.500",
        "unit": "kg",
        "unit_cost": "4.750000",
        "base_unit": "g",
        "exact_base_unit_cost": "0.004750",
        "currency": "USD",
    }
    assert finding["invoice"] == source

    evidence = client.get(
        BASE + "/insights/brief/price-evidence", params={"business_date": day.isoformat()}
    )
    assert evidence.status_code == 200, evidence.text
    [record] = evidence.json()["records"]
    assert record["source_id"] == finding["source_id"]
    assert record["invoice"] == source


def test_refuses_duplicate_reference_after_browser_reloads(invoice_api):
    client, engine = invoice_api
    login(client)
    day, item = invoice_setup(engine)
    body = {**body_for(day, item), "supplier_reference": "TEST-42"}
    headers = {"Idempotency-Key": str(uuid4())}
    first = client.post(INVOICES, json=body, headers=headers)
    assert first.status_code == 201, first.text
    resend = client.post(INVOICES, json=body, headers=headers)
    assert resend.status_code == 200 and resend.json() == first.json()
    duplicate = client.post(INVOICES, json=body, headers={"Idempotency-Key": str(uuid4())})
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "invoice_already_confirmed"
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(db.SupplierInvoice)) == 1


def test_refuses_invalid_units_old_invoices_and_unprivileged_writes(invoice_api):
    client, engine = invoice_api
    day, item = invoice_setup(engine)
    headers = {"Idempotency-Key": str(uuid4())}
    body = body_for(day, item)
    assert client.post(INVOICES, json=body, headers=headers).status_code == 401
    assert client.post(INVOICES + "/preview", json=body).status_code == 401
    login(client)
    enroll(client)
    login(client, "test.waiter")
    assert client.post(INVOICES, json=body, headers=headers).status_code == 403
    assert client.post(INVOICES + "/preview", json=body).status_code == 403
    login(client)
    incompatible = {**body, "lines": [{**body["lines"][0], "unit": "l"}]}
    assert client.post(INVOICES + "/preview", json=incompatible).json()["code"] == "invoice_unit"
    assert (
        client.post(INVOICES, json=incompatible, headers=headers).json()["code"] == "invoice_unit"
    )
    assert client.post(INVOICES, json=body, headers=headers).status_code == 201

    old = body_for(day - timedelta(days=1), item)
    old["lines"][0]["unit_cost"] = "2.00"
    old_headers = {"Idempotency-Key": str(uuid4())}
    assert client.post(INVOICES, json=old, headers=old_headers).json()["code"] == "older_invoice"
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(db.SupplierInvoice)) == 1
        assert session.get(db.Ingredient, item).unit_cost == Decimal("0.004750")


def test_cost_history_without_an_invoice_never_gains_a_supplier_source(invoice_api):
    client, engine = invoice_api
    login(client)
    day, item = invoice_setup(engine)
    with Session(engine) as session, session.begin():
        change_ingredient_cost(session, RESTAURANT_ID, item, Decimal("0.005000"))
    response = client.get(
        BASE + "/insights/brief/price-evidence", params={"business_date": day.isoformat()}
    )
    assert response.status_code == 200, response.text
    [record] = response.json()["records"]
    assert "invoice" not in record
    assert record["old_unit_cost"] == "0.002000"
    assert record["new_unit_cost"] == "0.005000"
