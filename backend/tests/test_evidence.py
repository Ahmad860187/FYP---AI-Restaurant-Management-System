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
    response = client.post(URL + "?limit=1", json=BODY)
    assert response.headers["cache-control"] == "no-store"
    first = response.json()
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


def test_hourly_records_use_restaurant_time_and_reproduce_each_bucket(friday):
    client, _, _ = friday
    body = {"metric": "sales_breakdown", "by": "hour", "period": FRIDAY}
    page = client.post(URL, json=body).json()
    assert page["timezone"] == "Asia/Beirut"
    assert {r["values"]["created_at"][11:16] for r in page["records"]} == {"19:30", "03:59"}
    for row in page["rows"]:
        records = [r["values"] for r in page["records"] if r["values"]["bucket_key"] == row["key"]]
        assert sum(Decimal(r["net_sales"]) for r in records) == Decimal(
            figures(row)["net_sales"][0]
        )


def test_sold_out_records_reproduce_clipped_hours_per_dish(friday):
    client, _, _ = friday
    page = client.post(URL, json={"metric": "sold_out_time", "period": FRIDAY}).json()
    for row in page["rows"]:
        records = [
            r["values"] for r in page["records"] if str(r["values"]["menu_item_id"]) == row["key"]
        ]
        assert all(r["dish_name"] == row["label"] for r in records)
        assert (
            metrics.fixed(sum((Decimal(r["counted_hours"]) for r in records), Decimal(0)))
            == figures(row)["hours_sold_out"][0]
        )


def test_top_dish_drilldown_matches_its_quantity_and_sales(friday):
    client, _, _ = friday
    body = {"metric": "top_dishes", "period": FRIDAY}
    for row in ask(client, **body)["rows"]:
        response = client.post(URL + "?menu_item_id=" + row["key"], json=body)
        assert response.status_code == 200, response.text
        page = response.json()
        assert page["rows"] == [row]
        values = [r["values"] for r in page["records"]]
        assert all(str(v["menu_item_id"]) == row["key"] for v in values)
        assert sum(v["quantity"] for v in values) == int(figures(row)["quantity_sold"][0])
        assert sum(Decimal(v["unit_price"]) * v["quantity"] for v in values) == Decimal(
            figures(row)["sales"][0]
        )


def test_empty_reason_matches_catalog_and_long_period_is_refused(friday):
    client, _, _ = friday
    body = {"metric": "sales_summary", "period": {"start_date": "2020-01-01"}}
    assert (
        client.post(URL, json=body).json()["unavailable_reason"]
        == ask(client, **body)["unavailable"]["message"]
    )
    body["period"]["end_date"] = "2020-02-01"
    response = client.post(URL, json=body)
    assert response.status_code == 422


def test_evidence_bounds_offsets_and_marks_closed_periods(friday):
    client, _, _ = friday
    for offset in (-1, 2**31, 2**80):
        assert client.post(URL + f"?offset={offset}", json=BODY).status_code == 422
    page = client.post(URL + f"?offset={2**31 - 1}", json=BODY)
    assert page.status_code == 200
    assert page.json()["records"] == []
    assert page.json()["period_complete"] is True
