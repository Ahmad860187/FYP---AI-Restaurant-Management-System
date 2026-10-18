"""Synthetic, dependency-independent tests; not API or database acceptance tests."""

from dataclasses import FrozenInstanceError
from decimal import Decimal

import pytest

from app.order_validation import (
    OrderLine,
    OrderValidationError,
    ValidationReason,
    validate_order,
)


def test_accepts_available_items_and_preserves_line_order() -> None:
    lines = [OrderLine("demo-b", 2), OrderLine("demo-a", 1)]

    result = validate_order(lines, {"demo-a": True, "demo-b": True})

    assert result == tuple(lines)
    lines.clear()
    assert result == (OrderLine("demo-b", 2), OrderLine("demo-a", 1))
    with pytest.raises(FrozenInstanceError):
        result[0].quantity = 3


def test_rejects_empty_order() -> None:
    with pytest.raises(OrderValidationError) as error:
        validate_order([], {"demo-a": True})

    assert error.value.reason is ValidationReason.EMPTY_ORDER
    assert error.value.line_index is None


@pytest.mark.parametrize(
    "quantity",
    [0, -1, True, False, 1.0, 1.5, "2", None, Decimal("1"), float("nan"), float("inf")],
)
def test_rejects_nonpositive_or_noninteger_quantity(quantity: object) -> None:
    with pytest.raises(OrderValidationError) as error:
        validate_order([OrderLine("demo-a", quantity)], {"demo-a": True})

    assert error.value.reason is ValidationReason.INVALID_QUANTITY
    assert error.value.line_index == 0


@pytest.mark.parametrize("reference", [None, True, 1, 1.0, [], {}])
def test_rejects_malformed_internal_reference_without_lookup_errors(reference: object) -> None:
    with pytest.raises(OrderValidationError) as error:
        validate_order([OrderLine(reference, 1)], {"demo-a": True})

    assert error.value.reason is ValidationReason.INVALID_ITEM_REFERENCE
    assert error.value.line_index == 0


@pytest.mark.parametrize("flag", [None, "true", "false", 1, 0, [], {}])
def test_requires_explicit_true_availability_without_truthiness_coercion(flag: object) -> None:
    with pytest.raises(OrderValidationError) as error:
        validate_order([OrderLine("demo-a", 1)], {"demo-a": flag})

    assert error.value.reason is ValidationReason.UNAVAILABLE_ITEM
    assert error.value.line_index == 0


def test_does_not_coerce_or_normalize_opaque_string_references() -> None:
    menu = {"01": True, " demo-a ": True}
    lines = [OrderLine("01", 1), OrderLine(" demo-a ", 1)]

    assert validate_order(lines, menu) == tuple(lines)
    with pytest.raises(OrderValidationError) as error:
        validate_order([OrderLine("1", 1)], menu)

    assert error.value.reason is ValidationReason.UNKNOWN_ITEM


@pytest.mark.parametrize("menu", [{}, {"another-item": True}])
def test_rejects_unknown_item_even_when_menu_is_empty(menu: dict[str, bool]) -> None:
    with pytest.raises(OrderValidationError) as error:
        validate_order([OrderLine("missing", 1)], menu)

    assert error.value.reason is ValidationReason.UNKNOWN_ITEM
    assert error.value.line_index == 0


def test_rejects_unavailable_item() -> None:
    with pytest.raises(OrderValidationError) as error:
        validate_order([OrderLine("demo-a", 1)], {"demo-a": False})

    assert error.value.reason is ValidationReason.UNAVAILABLE_ITEM
    assert error.value.line_index == 0


def test_late_invalid_line_rejects_whole_candidate_without_mutating_inputs() -> None:
    lines = [OrderLine("demo-a", 2), OrderLine("demo-b", 1)]
    menu = {"demo-a": True, "demo-b": False}

    with pytest.raises(OrderValidationError) as error:
        validate_order(lines, menu)

    assert error.value.line_index == 1
    assert error.value.reason is ValidationReason.UNAVAILABLE_ITEM
    assert lines == [OrderLine("demo-a", 2), OrderLine("demo-b", 1)]
    assert menu == {"demo-a": True, "demo-b": False}


def test_revalidating_after_availability_changes_rejects_candidate() -> None:
    lines = [OrderLine("demo-a", 1)]
    menu = {"demo-a": True}
    assert validate_order(lines, menu) == tuple(lines)

    menu["demo-a"] = False
    with pytest.raises(OrderValidationError) as error:
        validate_order(lines, menu)

    assert error.value.reason is ValidationReason.UNAVAILABLE_ITEM


def test_does_not_invent_duplicate_line_aggregation_or_quantity_caps() -> None:
    lines = [OrderLine("demo-a", 1), OrderLine("demo-a", 10_000)]

    assert validate_order(lines, {"demo-a": True}) == tuple(lines)
