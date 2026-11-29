"""Order routes."""

import secrets
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, Request, Response
from sqlalchemy import select

from app import kitchen_live, ordering
from app.dependencies import DatabaseSession
from app.errors import error_responses
from app.models import Order as OrderRecord
from app.schemas.orders import Order, OrderCreate
from app.staff_auth import AuditEngine, get_identity, require

router = APIRouter(prefix="/restaurants/{restaurant_id}/orders", tags=["orders"])

IdempotencyKey = Annotated[
    UUID,
    Header(
        alias="Idempotency-Key",
        description=(
            "Client-generated UUID, one per order attempt, reused for every retry. "
            "Same key and same validated body returns the original order instead of "
            "creating a duplicate."
        ),
    ),
]
OrderBody = Annotated[OrderCreate, Body(discriminator="channel")]


@router.post(
    "",
    status_code=HTTPStatus.CREATED,
    response_model=Order,
    responses={
        HTTPStatus.OK: {
            "model": Order,
            "description": "Replay: this Idempotency-Key already created this order.",
        },
        **error_responses(
            HTTPStatus.NOT_FOUND,
            HTTPStatus.CONFLICT,
            HTTPStatus.UNPROCESSABLE_ENTITY,
        ),
    },
    summary="Place an order",
)
def create_order(
    restaurant_id: UUID,
    order: OrderBody,
    idempotency_key: IdempotencyKey,
    session: DatabaseSession,
    response: Response,
) -> Order:
    """The server prices every line from its own menu and routes lines to stations.

    - 201: created. 200: replay of the same key and body, returning the order's current state.
    - 409 `idempotency_key_reused`: same key, different body.
    - 409 `order_price_changed`: a dine-in order's reviewed total no longer matches the menu.
      No order is created and the key stays available.
    - 422 `validation_error`: the body breaks the schema (all problems listed together).
      A rejected request does not consume its Idempotency-Key.
    - 422 `menu_item_not_found` / `menu_item_unavailable`: one detail per failing line,
      located at `["body", "lines", <index>, "menu_item_id"]`.
    - 404 `restaurant_not_found`.

    Bodies are compared after validation (canonical JSON of the validated request), so
    whitespace and key order never cause a false 409. Concurrent retries with one key
    all receive the single order that was created.
    """
    result, created = ordering.create_order(session, restaurant_id, order, idempotency_key)
    if created:
        kitchen_live.order_created(session, result)
    response.status_code = HTTPStatus.CREATED if created else HTTPStatus.OK
    return result


def authorize_order(
    restaurant_id: UUID,
    order_id: UUID,
    request: Request,
    session: DatabaseSession,
    engine: AuditEngine,
    receipt_key: Annotated[UUID | None, Header(alias="Order-Receipt-Key")] = None,
) -> None:
    """The secret creation key grants access to this receipt only; never put it in URLs."""
    order = session.scalar(
        select(OrderRecord).where(
            OrderRecord.restaurant_id == restaurant_id, OrderRecord.id == order_id
        )
    )
    if (
        order
        and receipt_key
        and secrets.compare_digest(str(order.idempotency_key), str(receipt_key))
    ):
        return
    identity = get_identity(request, session, engine)
    require("orders.read")(restaurant_id, request, session, engine, identity)


@router.get(
    "/{order_id}",
    dependencies=[Depends(authorize_order)],
    response_model=Order,
    responses=error_responses(401, 403, 503, HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
    summary="Get an order",
)
def get_order(restaurant_id: UUID, order_id: UUID, session: DatabaseSession) -> Order:
    """404 `restaurant_not_found` or `order_not_found`."""
    return ordering.get_order(session, restaurant_id, order_id)
