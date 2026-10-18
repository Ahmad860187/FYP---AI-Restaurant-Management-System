"""SCRUM-130 menu checks after the SCRUM-129 request schema has passed.

No database or route implementation lives here. Until SCRUM-128 lands, the UUID
availability map is a temporary internal input supplied by the caller. It must
eventually come from authoritative, restaurant-scoped persistent data, never
from client availability claims.
"""

from collections.abc import Mapping
from http import HTTPStatus
from uuid import UUID

from app.errors import ApiError, ErrorDetail
from app.schemas.orders import OrderCreate


def validate_order(order: OrderCreate, available_menu: Mapping[UUID, bool]) -> None:
    """Report every unknown or unavailable line in the agreed error envelope.

    Pass a schema-validated order: the shared models enforce UUIDs, channel/table
    rules, quantities 1-99, 1-50 lines, notes, and rejection of client prices.
    Repeated menu references stay separate, including their notes and locations.

    Details are ordered by request line. If failure kinds are mixed, the envelope
    code is the first failing line's code; each detail keeps its specific code.
    No order, menu entry or idempotency key is mutated/consumed by this check.
    A successful snapshot check neither locks inventory nor guarantees later
    availability; revalidation and transaction handling belong to integration.
    """
    details: list[ErrorDetail] = []
    for index, line in enumerate(order.lines):
        if line.menu_item_id not in available_menu:
            code = "menu_item_not_found"
            message = "Menu item was not found in this restaurant."
        elif available_menu[line.menu_item_id] is not True:
            code = "menu_item_unavailable"
            message = "Menu item is unavailable."
        else:
            continue

        details.append(
            ErrorDetail(
                location=["body", "lines", index, "menu_item_id"],
                code=code,
                message=message,
            )
        )

    if details:
        raise ApiError(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            details[0].code,
            "One or more menu items cannot be ordered.",
            details,
        )
