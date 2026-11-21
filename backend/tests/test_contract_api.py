"""Schema/error-contract tests. Production behavior is tested against PostgreSQL separately."""

from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.orm import Session

from app.db import get_session
from app.main import app
from app.ordering import request_hash
from app.routers.orders import OrderBody, authorize_order
from app.schemas.common import Currency, Money
from app.schemas.kitchen import LineStatusChange, kitchen_event_adapter
from app.staff_auth import require

client = TestClient(app)
order_adapter = TypeAdapter(OrderBody)


@pytest.fixture(autouse=True)
def schema_only_session():
    # Malformed HTTP requests never execute a route body; don't require DB config
    # just to exercise schema errors. Valid production requests use test_ordering_api.
    def unbound():
        with Session() as session:
            yield session

    access_dependencies = [require("kitchen.read"), require("kitchen.update"), authorize_order]
    for dependency in access_dependencies:
        app.dependency_overrides[dependency] = lambda: None
    app.dependency_overrides[get_session] = unbound
    yield
    app.dependency_overrides.pop(get_session, None)
    for dependency in access_dependencies:
        app.dependency_overrides.pop(dependency, None)


RESTAURANT = "00000000-0000-4000-8000-000000000001"
ORDERS = f"/api/v1/restaurants/{RESTAURANT}/orders"


def line(quantity: Any = 1, **extra: Any) -> dict[str, Any]:
    return {"menu_item_id": str(uuid4()), "quantity": quantity, **extra}


def dine_in(**overrides: Any) -> dict[str, Any]:
    return {"channel": "dine_in", "table_label": "T12", "lines": [line()], **overrides}


def takeaway(**overrides: Any) -> dict[str, Any]:
    return {"channel": "takeaway", "lines": [line()], **overrides}


def post_order(body: dict[str, Any], key: str | None = None) -> Any:
    headers = {} if key is None else {"Idempotency-Key": key}
    return client.post(ORDERS, json=body, headers=headers)


def new_key() -> str:
    return str(uuid4())


def locations(response: Any) -> list[list[Any]]:
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    return [detail["location"] for detail in body["details"]]


@pytest.mark.parametrize("body", [dine_in(), takeaway()])
def test_valid_orders_pass_the_contract(body: dict[str, Any]) -> None:
    assert order_adapter.validate_python(body).channel == body["channel"]


def test_same_menu_item_may_appear_on_separate_lines() -> None:
    item = str(uuid4())
    lines = [{"menu_item_id": item, "quantity": 1}, {"menu_item_id": item, "quantity": 2}]

    assert len(order_adapter.validate_python(dine_in(lines=lines)).lines) == 2


def test_idempotency_key_is_required_and_must_be_a_uuid() -> None:
    assert ["header", "Idempotency-Key"] in locations(post_order(dine_in()))
    assert ["header", "Idempotency-Key"] in locations(post_order(dine_in(), key="retry-1"))


@pytest.mark.parametrize("quantity", [0, -1, 100, 2.5, "2", True, None])
def test_quantity_must_be_an_integer_from_1_to_99(quantity: Any) -> None:
    response = post_order(dine_in(lines=[line(quantity)]), key=new_key())

    assert ["body", "lines", 0, "quantity"] in locations(response)


@pytest.mark.parametrize("quantity", [1, 99])
def test_quantity_bounds_are_inclusive(quantity: int) -> None:
    assert (
        order_adapter.validate_python(dine_in(lines=[line(quantity)])).lines[0].quantity == quantity
    )


def test_order_needs_between_1_and_50_lines() -> None:
    assert ["body", "lines"] in locations(post_order(dine_in(lines=[]), key=new_key()))
    too_many = [line() for _ in range(51)]
    assert ["body", "lines"] in locations(post_order(dine_in(lines=too_many), key=new_key()))
    assert (
        len(order_adapter.validate_python(dine_in(lines=[line() for _ in range(50)])).lines) == 50
    )


def test_client_cannot_send_prices() -> None:
    priced = dine_in(lines=[line(unit_price={"amount": "0.01", "currency": "USD"})])

    assert ["body", "lines", 0, "unit_price"] in locations(post_order(priced, key=new_key()))


def test_dine_in_requires_a_table_label() -> None:
    body = dine_in()
    del body["table_label"]

    assert ["body", "table_label"] in locations(post_order(body, key=new_key()))


def test_takeaway_rejects_a_table_label() -> None:
    response = post_order(takeaway(table_label="T12"), key=new_key())

    assert ["body", "table_label"] in locations(response)


@pytest.mark.parametrize("channel", [None, "delivery"])
def test_channel_must_be_dine_in_or_takeaway(channel: str | None) -> None:
    body = dine_in(channel=channel)
    if channel is None:
        del body["channel"]

    assert ["body"] in locations(post_order(body, key=new_key()))


def test_notes_are_limited_to_140_characters() -> None:
    response = post_order(dine_in(lines=[line(notes="x" * 141)]), key=new_key())

    assert ["body", "lines", 0, "notes"] in locations(response)


def test_allergen_requirements_default_to_none_and_are_trimmed_and_deduplicated() -> None:
    assert order_adapter.validate_python(takeaway()).lines[0].allergen_requirements == []
    stated = takeaway(lines=[line(allergen_requirements=[" Sesame ", "Peanuts", "sesame"])])
    assert order_adapter.validate_python(stated).lines[0].allergen_requirements == [
        "Sesame",
        "Peanuts",
    ]
    # Invisible characters are removed, so nothing blank or reversed reaches a ticket.
    hidden = takeaway(
        lines=[line(allergen_requirements=["\u202epeanut", "Pea\u200bnuts", "\ufeffMilk "])]
    )
    assert order_adapter.validate_python(hidden).lines[0].allergen_requirements == [
        "peanut",
        "Peanuts",
        "Milk",
    ]
    blank = takeaway(lines=[line(allergen_requirements=["Pea\u00adnuts\u2800", "\u3164Milk"])])
    assert order_adapter.validate_python(blank).lines[0].allergen_requirements == [
        "Peanuts",
        "Milk",
    ]
    # A mark on a visible character is fine; so is a character newer than the
    # server's Unicode tables (U+1FAE9 is Unicode 16), which the app may send.
    visible = takeaway(lines=[line(allergen_requirements=["Pea\ufe0fnuts", "\U0001fae9"])])
    assert order_adapter.validate_python(visible).lines[0].allergen_requirements == [
        "Pea\ufe0fnuts",
        "\U0001fae9",
    ]
    marked = takeaway(lines=[line(allergen_requirements=["\u2066Sesame\u2069", "sesame"])])
    assert order_adapter.validate_python(marked).lines[0].allergen_requirements == ["Sesame"]
    # Repeats are found by plain lower-casing, exactly like the frontend's toLowerCase().
    german = takeaway(lines=[line(allergen_requirements=["Weiß", "WEISS", "weiß"])])
    assert order_adapter.validate_python(german).lines[0].allergen_requirements == [
        "Weiß",
        "WEISS",
    ]


def test_allergen_limits_match_the_database_checks() -> None:
    from app import models
    from app.schemas import orders

    assert models.MAX_ALLERGEN_REQUIREMENTS == orders.MAX_ALLERGEN_REQUIREMENTS == 14
    assert models.MAX_ALLERGEN_LABEL_LENGTH == orders.MAX_ALLERGEN_LABEL_LENGTH == 50


@pytest.mark.parametrize(
    ("requirements", "error"),
    [
        ([""], "string_too_short"),
        (["   "], "string_too_short"),
        (["x" * 51], "string_too_long"),
        ([f"Allergen {n}" for n in range(15)], "too_long"),
        ("Sesame", "list_type"),
        ([None], "string_type"),
        (["Sesame\u0000"], "string_pattern_mismatch"),
        (["Pea\tnuts"], "string_pattern_mismatch"),
        (["Milk\u0085s"], "string_pattern_mismatch"),
        # Nothing readable once invisible characters are removed.
        (["\u200b"], "string_too_short"),
        (["\u202a\u200f\u202c"], "string_too_short"),
        # Sidra's review on #42: other format characters and blank fillers.
        (["\u00ad"], "string_too_short"),
        (["\u034f"], "string_too_short"),
        (["\u180e"], "string_too_short"),
        (["\u2061\u2062\u2063\u2064"], "string_too_short"),
        (["\u2800"], "string_too_short"),
        (["\u3164"], "string_too_short"),
        (["\u115f\u1160\uffa0"], "string_too_short"),
        # Sidra's review on #43: nothing visible left (marks and separators alone).
        (["\ufe0f"], "string_too_short"),
        (["\U000e0100"], "string_too_short"),
        (["\u180b\u180c\u180d\u180f"], "string_too_short"),
        (["\u17b4\u17b5"], "string_too_short"),
        (["\U00016fe4"], "string_too_short"),
        (["\U0001d159"], "string_too_short"),
    ],
)
def test_allergen_requirements_are_limited(requirements: Any, error: str) -> None:
    response = post_order(takeaway(lines=[line(allergen_requirements=requirements)]), new_key())
    assert response.status_code == 422
    assert {detail["code"] for detail in response.json()["details"]} == {error}
    assert all(
        detail["location"][:4] == ["body", "lines", 0, "allergen_requirements"]
        for detail in response.json()["details"]
    )


def test_orders_without_allergen_requirements_keep_their_pre_scrum_39_hash() -> None:
    # Computed with main before SCRUM-39, so orders queued offline then still replay.
    body = dine_in(
        table_label="T7",
        lines=[
            {
                "menu_item_id": "00000000-0000-4000-8000-0000000000aa",
                "quantity": 2,
                "notes": "no onions",
            },
            {"menu_item_id": "00000000-0000-4000-8000-0000000000bb", "quantity": 1},
        ],
    )
    expected = "73bc025a7ec8ed24c11252bb8364ca85c3ca4216f8c14aa41c09da639b704ea1"
    assert request_hash(order_adapter.validate_python(body)) == expected
    body["lines"][1]["allergen_requirements"] = []
    assert request_hash(order_adapter.validate_python(body)) == expected
    body["lines"][1]["modifier_ids"] = []
    assert request_hash(order_adapter.validate_python(body)) == expected
    body["lines"][1]["allergen_requirements"] = ["Sesame"]
    assert request_hash(order_adapter.validate_python(body)) != expected


def test_modifier_ids_are_limited_and_repeats_dropped() -> None:
    first, second = "00000000-0000-4000-8000-0000000000c1", "00000000-0000-4000-8000-0000000000c2"
    body = dine_in(lines=[{**line(1), "modifier_ids": [first, second, first]}])
    parsed = order_adapter.validate_python(body)
    assert [str(m) for m in parsed.lines[0].modifier_ids] == [first, second]
    too_many = [f"00000000-0000-4000-8000-0000000001{n:02d}" for n in range(11)]
    with pytest.raises(ValidationError):
        order_adapter.validate_python(dine_in(lines=[{**line(1), "modifier_ids": too_many}]))


def test_every_schema_problem_is_reported_together() -> None:
    body = dine_in(lines=[line(0), line(100)])
    del body["table_label"]

    found = locations(post_order(body))

    for expected in (
        ["body", "table_label"],
        ["body", "lines", 0, "quantity"],
        ["body", "lines", 1, "quantity"],
        ["header", "Idempotency-Key"],
    ):
        assert expected in found


def test_openapi_encodes_the_channel_variants() -> None:
    document = app.openapi()
    body = document["paths"]["/api/v1/restaurants/{restaurant_id}/orders"]["post"]["requestBody"]
    schema = body["content"]["application/json"]["schema"]
    schemas = document["components"]["schemas"]

    assert schema["discriminator"]["propertyName"] == "channel"
    assert {variant["$ref"].rsplit("/", 1)[1] for variant in schema["oneOf"]} == {
        "DineInOrderCreate",
        "TakeawayOrderCreate",
    }
    assert "table_label" in schemas["DineInOrderCreate"]["required"]
    assert "table_label" not in schemas["TakeawayOrderCreate"]["properties"]


@pytest.mark.parametrize("status", ["queued", "cancelled", "READY"])
def test_kitchen_can_only_advance_to_preparing_ready_or_served(status: str) -> None:
    response = client.patch(
        f"/api/v1/restaurants/{RESTAURANT}/order-lines/{uuid4()}", json={"status": status}
    )

    assert ["body", "status"] in locations(response)


@pytest.mark.parametrize(
    "path",
    [
        f"/api/v1/restaurants/{RESTAURANT}/menu",
        f"/api/v1/restaurants/{RESTAURANT}/orders/{uuid4()}",
        f"/api/v1/restaurants/{RESTAURANT}/stations",
        f"/api/v1/restaurants/{RESTAURANT}/stations/{uuid4()}/queue",
    ],
)
def test_read_routes_are_in_the_contract(path: str) -> None:
    normalized = path.replace(RESTAURANT, "{restaurant_id}")
    # Generated concrete UUID suffixes stand for the route's path parameters.
    if "/orders/" in normalized:
        normalized = normalized.rsplit("/", 1)[0] + "/{order_id}"
    elif normalized.endswith("/queue"):
        normalized = normalized.rsplit("/", 2)[0] + "/{station_id}/queue"
    assert "get" in app.openapi()["paths"][normalized]


def test_malformed_restaurant_id_is_a_validation_error() -> None:
    response = client.get("/api/v1/restaurants/not-a-uuid/menu")

    assert ["path", "restaurant_id"] in locations(response)


def test_unknown_route_uses_the_error_envelope() -> None:
    response = client.get("/api/v1/nowhere")

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


@pytest.mark.parametrize(
    ("amount", "serialized"),
    [("12.5", "12.50"), ("13", "13.00"), ("1E+5", "100000.00"), ("0", "0.00")],
)
def test_money_serializes_with_exactly_two_decimals(amount: str, serialized: str) -> None:
    money = Money(amount=Decimal(amount), currency=Currency.USD)

    assert money.model_dump(mode="json") == {"amount": serialized, "currency": "USD"}


@pytest.mark.parametrize("amount", ["-0.01", "NaN", "Infinity", "-Infinity", "1.005", "1E+12"])
def test_money_rejects_negative_non_finite_and_out_of_scale_amounts(amount: str) -> None:
    with pytest.raises(ValidationError):
        Money(amount=Decimal(amount), currency=Currency.LBP)


def test_timestamps_are_normalized_to_utc() -> None:
    change = LineStatusChange(
        order_line_id=uuid4(), status="ready", updated_at="2026-10-18T15:00:00+03:00"
    )

    assert change.model_dump(mode="json")["updated_at"] == "2026-10-18T12:00:00Z"


def test_naive_timestamps_are_rejected() -> None:
    with pytest.raises(ValidationError):
        LineStatusChange(order_line_id=uuid4(), status="ready", updated_at="2026-10-18T12:00:00")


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
