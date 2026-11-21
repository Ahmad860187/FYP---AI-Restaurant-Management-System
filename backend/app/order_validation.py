"""SCRUM-130 menu checks after the SCRUM-129 request schema has passed.

This pure helper receives an availability projection built by app.ordering from
locked, restaurant-scoped menu/price rows in the create transaction. It is never
populated from client availability claims. Storage and pricing stay in that service.
"""

from collections.abc import Mapping
from http import HTTPStatus
from uuid import UUID

from app.errors import ApiError, ErrorDetail
from app.schemas.orders import OrderCreate


def validate_order(
    order: OrderCreate,
    available_menu: Mapping[UUID, bool],
    modifier_dishes: Mapping[UUID, UUID] | None = None,
) -> None:
    """Report every unknown or unavailable line in the agreed error envelope.

    Pass a schema-validated order: the shared models enforce UUIDs, channel/table
    rules, quantities 1-99, 1-50 lines, notes, and rejection of client prices.
    Repeated menu references stay separate, including their notes and locations.

    Details are ordered by request line. If failure kinds are mixed, the envelope
    code is the first failing line's code; each detail keeps its specific code.
    ``modifier_dishes`` maps each chosen modifier found in this restaurant to its dish; a
    modifier missing from it, or set up for another dish, is reported at its position.
    No order, menu entry or idempotency key is mutated/consumed by this check.
    A successful snapshot check neither locks inventory nor guarantees later
    availability; revalidation and transaction handling belong to integration.
    """
    details: list[ErrorDetail] = []
    # The merged storage constraint requires a non-blank dine-in table label.
    # Return the existing validation envelope rather than leaking a DB CHECK error.
    blank_table = hasattr(order, "table_label") and not order.table_label.strip()
    if blank_table:
        details.append(
            ErrorDetail(
                location=["body", "table_label"],
                code="value_error",
                message="Table label must not be blank.",
            )
        )
    modifier_dishes = modifier_dishes or {}
    for index, line in enumerate(order.lines):
        if line.menu_item_id not in available_menu:
            code = "menu_item_not_found"
            message = "Menu item was not found in this restaurant."
        elif available_menu[line.menu_item_id] is not True:
            code = "menu_item_unavailable"
            message = "Menu item is unavailable."
        else:
            code = None
        if code is not None:
            details.append(
                ErrorDetail(
                    location=["body", "lines", index, "menu_item_id"],
                    code=code,
                    message=message,
                )
            )
        for position, modifier_id in enumerate(line.modifier_ids):
            if modifier_dishes.get(modifier_id) != line.menu_item_id:
                details.append(
                    ErrorDetail(
                        location=["body", "lines", index, "modifier_ids", position],
                        code="modifier_not_found",
                        message="Modifier was not found for this dish.",
                    )
                )

    if details:
        raise ApiError(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "validation_error" if blank_table else details[0].code,
            "One or more menu items cannot be ordered.",
            details,
        )
