"""Temporary internal validation boundary for SCRUM-130.

These values are neither ORM models nor public request/response schemas. The
SCRUM-128/129 adapters must replace/map them once the shared schema and contract
land. This module performs no IO, pricing, persistence or HTTP error mapping.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class OrderLine:
    """Internal candidate line; menu_ref is opaque to this validator."""

    menu_ref: str
    quantity: int


class ValidationReason(Enum):
    """Internal outcomes only; names are not agreed API error codes."""

    EMPTY_ORDER = "empty_order"
    INVALID_QUANTITY = "invalid_quantity"
    INVALID_ITEM_REFERENCE = "invalid_item_reference"
    UNKNOWN_ITEM = "unknown_item"
    UNAVAILABLE_ITEM = "unavailable_item"


class OrderValidationError(ValueError):
    """Local failure with a zero-based line index, or None for an empty order."""

    def __init__(self, reason: ValidationReason, line_index: int | None = None) -> None:
        self.reason = reason
        self.line_index = line_index
        super().__init__(reason.value)


def validate_order(
    lines: Sequence[OrderLine], available_menu: Mapping[str, bool]
) -> tuple[OrderLine, ...]:
    """Validate a nonempty candidate against a caller-owned menu snapshot.

    The temporary map contains string references and explicit availability flags.
    A future adapter must supply authoritative, restaurant-scoped data; a client
    must never supply this map. Only positive integers are accepted as quantities
    (bool is deliberately excluded). No arbitrary quantity cap is imposed. Item
    references are checked only for string type, without parsing or coercion.
    Availability must be exactly True; malformed flags fail closed.

    Returns immutable lines only after every line passes. Repeated references
    remain separate, with input order preserved; aggregation is left to the
    agreed contract. This snapshot check cannot reserve inventory or guarantee
    that an item remains available at commit time.
    """
    candidate = tuple(lines)
    if not candidate:
        raise OrderValidationError(ValidationReason.EMPTY_ORDER)

    for index, line in enumerate(candidate):
        if type(line.quantity) is not int or line.quantity <= 0:
            raise OrderValidationError(ValidationReason.INVALID_QUANTITY, index)
        if not isinstance(line.menu_ref, str):
            raise OrderValidationError(ValidationReason.INVALID_ITEM_REFERENCE, index)
        if line.menu_ref not in available_menu:
            raise OrderValidationError(ValidationReason.UNKNOWN_ITEM, index)
        if available_menu[line.menu_ref] is not True:
            raise OrderValidationError(ValidationReason.UNAVAILABLE_ITEM, index)

    return candidate
