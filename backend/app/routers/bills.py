"""Bill, discount (SCRUM-24) and payment (SCRUM-22) routes for the cashier."""

from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response

from app import bills, payments
from app.dependencies import DatabaseSession
from app.errors import error_responses
from app.schemas.bills import (
    Bill,
    BillSummary,
    DiscountCreate,
    DiscountReason,
    ExchangeRateUpdate,
    ExchangeRateView,
    PaymentCreate,
)
from app.staff_auth import Access, require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}",
    tags=["bills"],
    responses=error_responses(401, 403, 503),
)

PaymentKey = Annotated[
    UUID,
    Header(
        alias="Idempotency-Key",
        description=(
            "Client-generated UUID, one per payment attempt, reused for every retry. "
            "The same key and body return the bill instead of charging twice."
        ),
    ),
]
DiscountKey = Annotated[
    UUID,
    Header(
        alias="Idempotency-Key",
        description=(
            "Client-generated UUID, one per discount attempt, reused for every retry. "
            "The same key and body return the bill instead of a second discount."
        ),
    ),
]


@router.get(
    "/discount-reasons",
    response_model=list[DiscountReason],
    responses=error_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
    summary="List the restaurant's discount reasons",
)
def list_discount_reasons(
    restaurant_id: UUID,
    session: DatabaseSession,
    _: Annotated[Access, Depends(require("discounts.apply"))],
) -> list[DiscountReason]:
    """Active reasons in the restaurant's order. 404 `restaurant_not_found`."""
    return bills.list_reasons(session, restaurant_id)


@router.get(
    "/bills",
    response_model=list[BillSummary],
    responses=error_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
    summary="List today's bills",
)
def list_bills(
    restaurant_id: UUID,
    session: DatabaseSession,
    _: Annotated[Access, Depends(require("orders.read"))],
) -> list[BillSummary]:
    """Orders of the current business day, newest first (at most 100).

    404 `restaurant_not_found`.
    """
    return bills.list_bills(session, restaurant_id)


@router.get(
    "/orders/{order_id}/bill",
    response_model=Bill,
    responses=error_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
    summary="Get an order's bill",
)
def get_bill(
    restaurant_id: UUID,
    order_id: UUID,
    session: DatabaseSession,
    _: Annotated[Access, Depends(require("orders.read"))],
) -> Bill:
    """404 `restaurant_not_found` or `order_not_found`."""
    return bills.get_bill(session, restaurant_id, order_id)


@router.post(
    "/orders/{order_id}/discounts",
    status_code=HTTPStatus.CREATED,
    response_model=Bill,
    responses={
        HTTPStatus.OK: {
            "model": Bill,
            "description": "Replay: this Idempotency-Key already gave this discount.",
        },
        **error_responses(
            HTTPStatus.NOT_FOUND, HTTPStatus.CONFLICT, HTTPStatus.UNPROCESSABLE_ENTITY
        ),
    },
    summary="Give a discount with a reason",
)
def give_discount(
    restaurant_id: UUID,
    order_id: UUID,
    body: DiscountCreate,
    idempotency_key: DiscountKey,
    session: DatabaseSession,
    response: Response,
    access: Annotated[Access, Depends(require("discounts.apply"))],
) -> Bill:
    """A reason from the restaurant's list is mandatory. Returns the updated bill.

    - 201: given. 200: replay of the same key and body.
    - 422 `validation_error`: missing reason, or not exactly one of percent/amount.
    - 422 `discount_reason_unknown`: not one of the restaurant's active reasons.
    - 422 `discount_too_small`: a percentage that rounds to 0.00 on this bill.
    - 409 `discount_exceeds_total`: more than the guest still owes.
    - 409 `bill_closed`: the bill is already settled.
    - 409 `idempotency_key_reused`: same key, different body or order.
    - 404 `restaurant_not_found` or `order_not_found`.
    """
    result, created = bills.apply_discount(
        session, restaurant_id, order_id, body, idempotency_key, access.user_id
    )
    session.commit()
    response.status_code = HTTPStatus.CREATED if created else HTTPStatus.OK
    return result


@router.get(
    "/exchange-rate",
    response_model=ExchangeRateView,
    responses=error_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
    summary="Get the current LBP-per-USD rate",
)
def get_exchange_rate(
    restaurant_id: UUID,
    session: DatabaseSession,
    _: Annotated[Access, Depends(require("orders.read"))],
) -> ExchangeRateView:
    """404 `restaurant_not_found` or `exchange_rate_not_set`."""
    return payments.get_rate(session, restaurant_id)


@router.put(
    "/exchange-rate",
    response_model=ExchangeRateView,
    responses=error_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
    summary="Set the LBP-per-USD rate",
)
def set_exchange_rate(
    restaurant_id: UUID,
    update: ExchangeRateUpdate,
    session: DatabaseSession,
    access: Annotated[Access, Depends(require("menu.prices.update"))],
) -> ExchangeRateView:
    """New payments use the new rate; past payments keep the rate stored on them.

    Setting the current value again changes nothing. 404 `restaurant_not_found`.
    """
    result = payments.set_rate(session, restaurant_id, update, access.user_id)
    session.commit()
    return result


@router.post(
    "/orders/{order_id}/payments",
    status_code=HTTPStatus.CREATED,
    response_model=Bill,
    responses={
        HTTPStatus.OK: {
            "model": Bill,
            "description": "Replay: this Idempotency-Key already recorded this payment.",
        },
        **error_responses(
            HTTPStatus.NOT_FOUND, HTTPStatus.CONFLICT, HTTPStatus.UNPROCESSABLE_ENTITY
        ),
    },
    summary="Take a payment in cash or card, in USD or LBP",
)
def take_payment(
    restaurant_id: UUID,
    order_id: UUID,
    body: PaymentCreate,
    idempotency_key: PaymentKey,
    session: DatabaseSession,
    response: Response,
    access: Annotated[Access, Depends(require("orders.create"))],
) -> Bill:
    """Returns the bill with its new balance; the bill closes only at zero.

    A payment in the bill's other currency is converted at the current rate (half up to
    the cent) and stores that rate. Cash above the balance settles the bill and records
    the change in the tendered currency.

    - 201: recorded. 200: replay of the same key and body.
    - 409 `bill_closed`: nothing is owed.
    - 409 `payment_exceeds_balance`: a card payment above the balance.
    - 409 `exchange_rate_not_set`: other-currency payment before a rate is set.
    - 409 `idempotency_key_reused`: same key, different body or order.
    - 422 `payment_too_small`: worth less than one cent in the bill's currency.
    - 404 `restaurant_not_found` or `order_not_found`.
    """
    result, created = payments.record_payment(
        session, restaurant_id, order_id, body, idempotency_key, access.user_id
    )
    session.commit()
    response.status_code = HTTPStatus.CREATED if created else HTTPStatus.OK
    return result
