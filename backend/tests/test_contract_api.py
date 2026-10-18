"""Contract-boundary tests: what the API accepts and rejects before any behaviour exists.

Valid requests currently reach the 501 placeholder, which proves the schema accepted them.
Synthetic identifiers only.
"""

from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.common import Currency, Money
from app.schemas.kitchen import kitchen_event_adapter

client = TestClient(app)

RESTAURANT = "00000000-0000-4000-8000-000000000001"
ORDERS = f"/api/v1/restaurants/{RESTAURANT}/orders"


def line(quantity: Any = 1, **extra: Any) -> dict[str, Any]:
    return {"menu_item_id": str(uuid4()), "quantity": quantity, **extra}


def order(**overrides: Any) -> dict[str, Any]:
    return {"channel": "dine_in", "table_label": "T12", "lines": [line()], **overrides}


def post_order(body: dict[str, Any], key: str | None = None) -> Any:
    headers = {} if key is None else {"Idempotency-Key": key}
    return client.post(ORDERS, json=body, headers=headers)


def assert_validation_error(response: Any, location: list[Any]) -> None:
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert location in [detail["location"] for detail in body["details"]]


def test_valid_order_passes_the_contract() -> None:
    response = post_order(order(), key=str(uuid4()))

    assert response.status_code == 501
    assert response.json()["code"] == "not_implemented"


def test_same_menu_item_may_appear_on_separate_lines() -> None:
    item = str(uuid4())
    lines = [{"menu_item_id": item, "quantity": 1}, {"menu_item_id": item, "quantity": 2}]

    assert post_order(order(lines=lines), key=str(uuid4())).status_code == 501


def test_takeaway_needs_no_table() -> None:
    body = order(channel="takeaway")
    del body["table_label"]

    assert post_order(body, key=str(uuid4())).status_code == 501


def test_idempotency_key_is_required_and_must_be_a_uuid() -> None:
    assert_validation_error(post_order(order()), ["header", "Idempotency-Key"])
    assert_validation_error(post_order(order(), key="retry-1"), ["header", "Idempotency-Key"])


@pytest.mark.parametrize("quantity", [0, -1, 100, 2.5, "2", True, None])
def test_quantity_must_be_an_integer_from_1_to_99(quantity: Any) -> None:
    response = post_order(order(lines=[line(quantity)]), key=str(uuid4()))

    assert_validation_error(response, ["body", "lines", 0, "quantity"])


@pytest.mark.parametrize("quantity", [1, 99])
def test_quantity_bounds_are_inclusive(quantity: int) -> None:
    assert post_order(order(lines=[line(quantity)]), key=str(uuid4())).status_code == 501


def test_order_needs_between_1_and_50_lines() -> None:
    assert_validation_error(post_order(order(lines=[]), key=str(uuid4())), ["body", "lines"])
    too_many = [line() for _ in range(51)]
    assert_validation_error(post_order(order(lines=too_many), key=str(uuid4())), ["body", "lines"])
    assert post_order(order(lines=[line() for _ in range(50)]), key=str(uuid4())).status_code == 501


def test_client_cannot_send_prices() -> None:
    priced = order(lines=[line(unit_price={"amount": "0.01", "currency": "USD"})])

    assert_validation_error(
        post_order(priced, key=str(uuid4())), ["body", "lines", 0, "unit_price"]
    )


def test_dine_in_requires_a_table_label() -> None:
    body = order()
    del body["table_label"]

    assert_validation_error(post_order(body, key=str(uuid4())), ["body"])


def test_notes_are_limited_to_140_characters() -> None:
    response = post_order(order(lines=[line(notes="x" * 141)]), key=str(uuid4()))

    assert_validation_error(response, ["body", "lines", 0, "notes"])


def test_every_schema_problem_is_reported_together() -> None:
    body = order(lines=[line(0), line(100)])

    details = post_order(body).json()["details"]

    locations = [detail["location"] for detail in details]
    assert ["body", "lines", 0, "quantity"] in locations
    assert ["body", "lines", 1, "quantity"] in locations
    assert ["header", "Idempotency-Key"] in locations


@pytest.mark.parametrize("status", ["queued", "cancelled", "READY"])
def test_kitchen_can_only_advance_to_preparing_ready_or_served(status: str) -> None:
    response = client.patch(
        f"/api/v1/restaurants/{RESTAURANT}/order-lines/{uuid4()}", json={"status": status}
    )

    assert_validation_error(response, ["body", "status"])


@pytest.mark.parametrize(
    "path",
    [
        f"/api/v1/restaurants/{RESTAURANT}/menu",
        f"/api/v1/restaurants/{RESTAURANT}/orders/{uuid4()}",
        f"/api/v1/restaurants/{RESTAURANT}/stations",
        f"/api/v1/restaurants/{RESTAURANT}/stations/{uuid4()}/queue",
    ],
)
def test_read_routes_exist_but_are_not_implemented_yet(path: str) -> None:
    response = client.get(path)

    assert response.status_code == 501
    assert response.json()["code"] == "not_implemented"


def test_malformed_restaurant_id_is_a_validation_error() -> None:
    response = client.get("/api/v1/restaurants/not-a-uuid/menu")

    assert_validation_error(response, ["path", "restaurant_id"])


def test_unknown_route_uses_the_error_envelope() -> None:
    response = client.get("/api/v1/nowhere")

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


def test_money_serializes_as_exact_decimal_string() -> None:
    assert Money(amount=Decimal("12.50"), currency=Currency.USD).model_dump(mode="json") == {
        "amount": "12.50",
        "currency": "USD",
    }
    assert Money(amount=Decimal("1E+5"), currency=Currency.LBP).model_dump(mode="json") == {
        "amount": "100000",
        "currency": "LBP",
    }


def test_kitchen_events_are_discriminated_by_type() -> None:
    event = kitchen_event_adapter.validate_python(
        {
            "type": "order_line.status_changed",
            "event_id": str(uuid4()),
            "occurred_at": "2026-10-18T12:00:00Z",
            "restaurant_id": RESTAURANT,
            "station_id": str(uuid4()),
            "order_id": str(uuid4()),
            "order_line_id": str(uuid4()),
            "status": "ready",
        }
    )

    assert type(event).__name__ == "LineStatusChangedEvent"
