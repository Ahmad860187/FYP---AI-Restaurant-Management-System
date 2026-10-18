"""Order routes."""

from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Header

from app.errors import error_responses, not_implemented
from app.schemas.orders import Order, OrderCreate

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
            HTTPStatus.NOT_IMPLEMENTED,
        ),
    },
    summary="Place an order",
)
def create_order(restaurant_id: UUID, order: OrderBody, idempotency_key: IdempotencyKey) -> Order:
    """The server prices every line from its own menu and routes lines to stations.

    - 201: created. 200: replay of the same key and body, returning the order's current state.
    - 409 `idempotency_key_reused`: same key, different body.
    - 422 `validation_error`: the body breaks the schema (all problems listed together).
      A rejected request does not consume its Idempotency-Key.
    - 422 `menu_item_not_found` / `menu_item_unavailable`: one detail per failing line,
      located at `["body", "lines", <index>, "menu_item_id"]`.
    - 404 `restaurant_not_found`.

    Bodies are compared after validation (canonical JSON of the validated request), so
    whitespace and key order never cause a false 409. Concurrent retries with one key
    all receive the single order that was created.
    """
    raise not_implemented("POST order")


@router.get(
    "/{order_id}",
    response_model=Order,
    responses=error_responses(
        HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY, HTTPStatus.NOT_IMPLEMENTED
    ),
    summary="Get an order",
)
def get_order(restaurant_id: UUID, order_id: UUID) -> Order:
    """404 `restaurant_not_found` or `order_not_found`."""
    raise not_implemented("GET order")
