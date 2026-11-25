"""Evidence reconciliation, source privacy and tenant boundaries (SCRUM-72)."""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from app.insights import metrics
from app.models import MenuItem
from app.routers.evidence import record_values
from scripts.seed import RESTAURANT_ID, seed_id
from tests.test_insights import FRIDAY, OTHER_ID, add_order, ask, figures, utc
from tests.test_insights import friday as friday
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api

URL = BASE + "/insights/evidence"
BODY = {"metric": "sales_summary", "period": FRIDAY}


def test_snapshot_starts_after_authorization_commits(friday, monkeypatch):
    client, _, _ = friday
    original = metrics._restaurant

    def inspect_snapshot(session, tenant):
        row = original(session, tenant)
        assert session.connection().get_isolation_level() == "REPEATABLE READ"
        return row

    monkeypatch.setattr(metrics, "_restaurant", inspect_snapshot)
    response = client.post(URL, json=BODY)
    assert response.status_code == 200, response.text


def test_record_projection_keeps_exact_money_and_excludes_private_notes():
    line = SimpleNamespace(
        order_id="order",
        menu_item_id="dish",
        item_name="Synthetic dish",
        quantity=2,
        unit_price=Decimal("6.50"),
        currency="USD",
        notes="private",
        allergen_requirements=["private"],
    )
    values = record_values(line, "order_item")
    assert values["unit_price"] == "6.50"
    assert "notes" not in values and "allergen_requirements" not in values


def test_sales_records_reproduce_figure_and_page_without_foreign_rows(friday):
    client, _, orders = friday
    result = ask(client, **BODY)
    first = client.post(URL + "?limit=1", json=BODY).json()
    second = client.post(URL + "?limit=1&offset=1", json=BODY).json()
    assert first["rows"] == second["rows"] == result["rows"]
    records = first["records"] + second["records"]
    assert {r["id"] for r in records} == {orders["dinner"], orders["late"]}
    assert first["next_offset"] == 1 and second["next_offset"] is None
    net = sum(Decimal(r["values"]["net_sales"]) for r in records)
    assert net == Decimal(figures(result["rows"][0])["net_sales"][0])
    assert (
        client.post(f"/api/v1/restaurants/{OTHER_ID}/insights/evidence", json=BODY).status_code
        == 404
    )


@pytest.mark.parametrize(
    "body",
    [
        {"metric": "top_dishes", "limit": 1, "period": FRIDAY},
        {"metric": "sold_out_time", "period": FRIDAY},
        {"metric": "sales_breakdown", "by": "hour", "period": FRIDAY},
    ],
)
def test_every_existing_metric_uses_its_actual_contributors(friday, body):
    client, _, _ = friday
    result = ask(client, **body)
    response = client.post(URL, json=body)
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["rows"] == result["rows"]
    assert [r["id"] for r in page["records"]] == result["evidence"]["record_ids"]


def test_missing_data_never_becomes_a_zero_and_paging_is_bounded(friday):
    client, _, _ = friday
    body = {"metric": "sales_summary", "period": {"start_date": "2020-01-01"}}
    page = client.post(URL, json=body).json()
    assert page["status"] == "unavailable" and page["unavailable_reason"]
    assert page["rows"] == page["records"] == []
    for suffix in ("?offset=-1", "?limit=0", "?limit=101"):
        assert client.post(URL + suffix, json=BODY).status_code == 422


def test_contributors_beyond_the_fifty_id_preview_are_reachable(friday):
    client, engine, _ = friday
    with Session(engine) as session:
        dish = session.get(MenuItem, seed_id("menu:hummus"))
        for _ in range(51):
            add_order(session, RESTAURANT_ID, utc("2026-11-13T15:00"), [(dish, 1, "1.00")])
        session.commit()
    result = ask(client, **BODY)
    assert result["evidence"]["ids_truncated"] is True
    first = client.post(URL, json=BODY).json()
    last = client.post(URL + "?offset=50", json=BODY).json()
    ids = [r["id"] for page in (first, last) for r in page["records"]]
    assert len(ids) == len(set(ids)) == first["record_count"] == 53
    assert last["next_offset"] is None


def test_reports_permission_and_csrf_are_required(staff_api):
    client, _ = staff_api
    assert client.post(URL, json=BODY).status_code == 401
    login(client)
    token = client.headers.pop("X-CSRF-Token")
    assert client.post(URL, json=BODY).status_code == 403
    client.headers["X-CSRF-Token"] = token
    enroll(client)
    login(client, "test.waiter")
    assert client.post(URL, json=BODY).status_code == 403
