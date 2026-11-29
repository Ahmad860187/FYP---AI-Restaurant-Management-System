"""Owner-only manual confirmation of supplier invoices."""

from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy import select

from app import invoices
from app.dependencies import DatabaseSession
from app.errors import error_responses
from app.models import Ingredient, Restaurant
from app.schemas.invoices import (
    InvoiceConfirmation,
    InvoiceIngredient,
    InvoiceIngredients,
    InvoicePreview,
    InvoiceReceipt,
)
from app.staff_auth import Access, require

router = APIRouter(prefix="/restaurants/{restaurant_id}/supplier-invoices", tags=["invoices"])
Owner = Annotated[Access, Depends(require("staff.manage"))]
IdempotencyKey = Annotated[UUID, Header(alias="Idempotency-Key")]


@router.get(
    "/ingredients", response_model=InvoiceIngredients, responses=error_responses(401, 403, 404, 503)
)
def invoice_ingredients(
    access: Owner, session: DatabaseSession, response: Response
) -> InvoiceIngredients:
    """List ingredients and their units for manual invoice confirmation."""
    response.headers["Cache-Control"] = "no-store"
    tenant = access.member.restaurant_id
    currency = session.scalar(select(Restaurant.menu_currency).where(Restaurant.id == tenant))
    items = session.scalars(
        select(Ingredient)
        .where(Ingredient.restaurant_id == tenant)
        .order_by(Ingredient.name, Ingredient.id)
    )
    return InvoiceIngredients(
        currency=currency,
        ingredients=[
            InvoiceIngredient(id=item.id, name=item.name, base_unit=item.base_unit)
            for item in items
        ],
    )


@router.post(
    "/preview", response_model=InvoicePreview, responses=error_responses(401, 403, 404, 422, 503)
)
def preview_invoice(
    body: InvoiceConfirmation, access: Owner, session: DatabaseSession, response: Response
) -> InvoicePreview:
    """Show current and proposed base-unit costs before the owner confirms an invoice."""
    response.headers["Cache-Control"] = "no-store"
    return invoices.preview(session, access.member.restaurant_id, body)


@router.post(
    "",
    response_model=InvoiceReceipt,
    status_code=HTTPStatus.CREATED,
    responses={
        200: {"model": InvoiceReceipt, "description": "Replay of a previously confirmed invoice."},
        **error_responses(401, 403, 404, 409, 422, 503),
    },
)
def confirm_invoice(
    body: InvoiceConfirmation,
    key: IdempotencyKey,
    access: Owner,
    session: DatabaseSession,
    response: Response,
) -> InvoiceReceipt:
    """Confirm a manual invoice and update its ingredients' base-unit costs together."""
    invoice_id, created = invoices.confirm(
        session, access.member.restaurant_id, access.user_id, key, body
    )
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    response.status_code = HTTPStatus.CREATED if created else HTTPStatus.OK
    return InvoiceReceipt(id=invoice_id)
