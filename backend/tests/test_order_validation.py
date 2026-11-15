"""Pure menu checks and a test-only HTTP harness; no fake production persistence."""

from uuid import UUID

import pytest
from fastapi import FastAPI, Response
from fastapi.testclient import TestClient

from app.errors import ApiError, install_error_handlers
from app.order_validation import validate_order
from app.routers.orders import IdempotencyKey, OrderBody
from app.schemas.orders import DineInOrderCreate, OrderLineCreate, TakeawayOrderCreate

AVAILABLE = UUID("00000000-0000-0000-0000-000000000001")
UNAVAILABLE = UUID("00000000-0000-0000-0000-000000000002")
UNKNOWN = UUID("00000000-0000-0000-0000-000000000003")
KEY = "00000000-0000-0000-0000-000000000004"


def order_for(*references: UUID) -> TakeawayOrderCreate:
    return TakeawayOrderCreate(
        channel="takeaway",
        lines=[OrderLineCreate(menu_item_id=reference, quantity=1) for reference in references],
    )


@pytest.mark.parametrize("channel", ["dine_in", "takeaway"])
def test_valid_order_preserves_separate_lines_notes_and_inputs(channel: str) -> None:
    lines = [
        OrderLineCreate(menu_item_id=AVAILABLE, quantity=99, notes="no onions"),
        OrderLineCreate(menu_item_id=AVAILABLE, quantity=1, notes="extra onions"),
    ]
    order = (
        DineInOrderCreate(channel="dine_in", table_label="T12", lines=lines)
        if channel == "dine_in"
        else TakeawayOrderCreate(channel="takeaway", lines=lines)
    )
    before = order.model_dump(mode="json")
    menu = {AVAILABLE: True, UNAVAILABLE: False}

    assert validate_order(order, menu) is None

    assert order.model_dump(mode="json") == before
    assert menu == {AVAILABLE: True, UNAVAILABLE: False}


@pytest.mark.parametrize(
    ("references", "codes"),
    [
        ((UNKNOWN, UNKNOWN), ["menu_item_not_found"] * 2),
        ((UNAVAILABLE, UNAVAILABLE), ["menu_item_unavailable"] * 2),
        (
            (AVAILABLE, UNKNOWN, UNAVAILABLE, UNKNOWN),
            ["menu_item_not_found", "menu_item_unavailable", "menu_item_not_found"],
        ),
        ((UNAVAILABLE, UNKNOWN), ["menu_item_unavailable", "menu_item_not_found"]),
    ],
)
def test_reports_every_failing_line_in_request_order(references: tuple, codes: list[str]) -> None:
    order = order_for(*references)
    before = order.model_dump()
    menu = {AVAILABLE: True, UNAVAILABLE: False}

    with pytest.raises(ApiError) as error:
        validate_order(order, menu)

    assert error.value.status_code == 422
    assert error.value.code == codes[0]
    assert [detail.code for detail in error.value.details] == codes
    assert [detail.location for detail in error.value.details] == [
        ["body", "lines", i, "menu_item_id"]
        for i, reference in enumerate(references)
        if reference != AVAILABLE
    ]
    assert order.model_dump() == before
    assert menu == {AVAILABLE: True, UNAVAILABLE: False}


def test_item_absent_from_scoped_snapshot_is_not_found() -> None:
    with pytest.raises(ApiError) as error:
        validate_order(order_for(AVAILABLE), {})

    assert error.value.code == "menu_item_not_found"


@pytest.mark.parametrize("flag", [False, None, "true", "false", 1, 0])
def test_only_explicit_true_availability_is_accepted(flag: object) -> None:
    with pytest.raises(ApiError) as error:
        validate_order(order_for(AVAILABLE), {AVAILABLE: flag})

    assert error.value.code == "menu_item_unavailable"


def test_changed_snapshot_is_rechecked_on_each_call() -> None:
    order = order_for(AVAILABLE)
    menu = {AVAILABLE: True}
    validate_order(order, menu)
    menu[AVAILABLE] = False

    with pytest.raises(ApiError) as error:
        validate_order(order, menu)

    assert error.value.code == "menu_item_unavailable"


def test_accepts_fifty_separate_lines_without_aggregation() -> None:
    order = order_for(*([AVAILABLE] * 50))

    validate_order(order, {AVAILABLE: True})

    assert len(order.lines) == 50


@pytest.fixture
def validation_client():
    """Exercise the existing handlers/signature without wiring a production route."""
    app = FastAPI()
    install_error_handlers(app, body_variant_tags=("dine_in", "takeaway"))
    calls = []

    @app.post("/validate", status_code=204)
    def check(order: OrderBody, idempotency_key: IdempotencyKey) -> Response:
        calls.append(idempotency_key)
        validate_order(order, {AVAILABLE: True, UNAVAILABLE: False})
        return Response(status_code=204)

    with TestClient(app) as client:
        yield client, calls


def test_http_envelope_includes_all_mixed_domain_failures(validation_client: tuple) -> None:
    client, calls = validation_client
    response = client.post(
        "/validate",
        headers={"Idempotency-Key": KEY},
        json=order_for(UNAVAILABLE, AVAILABLE, UNKNOWN, UNAVAILABLE).model_dump(mode="json"),
    )

    assert response.status_code == 422
    assert response.json() == {
        "code": "menu_item_unavailable",
        "message": "One or more menu items cannot be ordered.",
        "details": [
            {
                "location": ["body", "lines", index, "menu_item_id"],
                "code": code,
                "message": message,
            }
            for index, code, message in [
                (0, "menu_item_unavailable", "Menu item is unavailable."),
                (2, "menu_item_not_found", "Menu item was not found in this restaurant."),
                (3, "menu_item_unavailable", "Menu item is unavailable."),
            ]
        ],
    }
    assert calls == [UUID(KEY)]


def test_schema_errors_are_reported_together_before_menu_checks(validation_client: tuple) -> None:
    client, calls = validation_client
    response = client.post(
        "/validate",
        json={
            "channel": "dine_in",
            "lines": [
                {"menu_item_id": str(UNKNOWN), "quantity": 0},
                {"menu_item_id": str(UNAVAILABLE), "quantity": 100},
            ],
            "price": "0.01",
        },
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert {tuple(detail["location"]) for detail in body["details"]} == {
        ("header", "Idempotency-Key"),
        ("body", "table_label"),
        ("body", "lines", 0, "quantity"),
        ("body", "lines", 1, "quantity"),
        ("body", "price"),
    }
    assert calls == []


def test_same_key_after_validation_failure_can_reach_validation_again(
    validation_client: tuple,
) -> None:
    """No key consumption in validation; this does not test persisted idempotency."""
    client, calls = validation_client
    headers = {"Idempotency-Key": KEY}
    failed = client.post(
        "/validate", headers=headers, json=order_for(UNKNOWN).model_dump(mode="json")
    )
    corrected = client.post(
        "/validate", headers=headers, json=order_for(AVAILABLE).model_dump(mode="json")
    )

    assert failed.status_code == 422
    assert corrected.status_code == 204
    assert calls == [UUID(KEY), UUID(KEY)]


def test_modifiers_must_be_set_up_for_the_lines_dish() -> None:
    mine, elsewhere, unknown = (
        UUID(f"00000000-0000-0000-0000-0000000000{n}") for n in (11, 12, 13)
    )
    order = TakeawayOrderCreate(
        channel="takeaway",
        lines=[
            OrderLineCreate(menu_item_id=AVAILABLE, quantity=1, modifier_ids=[mine, elsewhere]),
            OrderLineCreate(menu_item_id=AVAILABLE, quantity=1, modifier_ids=[unknown]),
        ],
    )
    dishes = {mine: AVAILABLE, elsewhere: UNAVAILABLE}
    assert validate_order(order_for(AVAILABLE), {AVAILABLE: True}, dishes) is None

    with pytest.raises(ApiError) as error:
        validate_order(order, {AVAILABLE: True}, dishes)

    assert error.value.code == "modifier_not_found"
    assert [detail.location for detail in error.value.details] == [
        ["body", "lines", 0, "modifier_ids", 1],
        ["body", "lines", 1, "modifier_ids", 0],
    ]
