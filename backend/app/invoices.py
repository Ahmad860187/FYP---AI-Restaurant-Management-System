"""Confirm invoice lines and record their ingredient costs atomically."""

import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session

from app import models as db
from app.errors import ApiError
from app.recipes import (
    UNIT_COST_STEP,
    IncompatibleUnitError,
    RecipeError,
    change_ingredient_cost,
    convert,
)
from app.schemas.invoices import (
    InvoiceConfirmation,
    InvoiceCostPreview,
    InvoicePreview,
    InvoicePriceSource,
)


def _base_unit_cost(cost: Decimal, unit: str, base_unit: str) -> Decimal:
    return cost / convert(Decimal(1), unit, base_unit)


def _invoice_costs(
    session: Session, tenant: UUID, body: InvoiceConfirmation, *, lock: bool
) -> tuple[dict[UUID, db.Ingredient], dict[UUID, Decimal]]:
    restaurant = session.get(db.Restaurant, tenant)
    if body.currency != restaurant.menu_currency:
        raise ApiError(422, "invoice_currency", "Use the restaurant's costing currency.")
    today = session.scalar(select(cast(func.timezone(restaurant.timezone, func.now()), Date)))
    if body.invoice_date > today:
        raise ApiError(422, "future_invoice_date", "Choose an invoice date on or before today.")

    ids = [entry.ingredient_id for entry in body.lines]
    ingredient = db.Ingredient
    query = (
        select(ingredient)
        .where(ingredient.restaurant_id == tenant, ingredient.id.in_(ids))
        .order_by(ingredient.id)
    )
    ingredients = {
        item.id: item for item in session.scalars(query.with_for_update() if lock else query)
    }
    if len(ingredients) != len(ids):
        raise ApiError(404, "ingredient_not_found", "An ingredient could not be found.")
    try:
        unit_costs = {
            entry.ingredient_id: _base_unit_cost(
                entry.unit_cost, entry.unit, ingredients[entry.ingredient_id].base_unit
            ).quantize(UNIT_COST_STEP, ROUND_HALF_UP)
            for entry in body.lines
        }
    except IncompatibleUnitError as exc:
        raise ApiError(
            422, "invoice_unit", "Choose a unit compatible with the ingredient."
        ) from exc
    return ingredients, unit_costs


def preview(session: Session, tenant: UUID, body: InvoiceConfirmation) -> InvoicePreview:
    ingredients, unit_costs = _invoice_costs(session, tenant, body, lock=False)
    lines = []
    for entry in body.lines:
        item = ingredients[entry.ingredient_id]
        new_cost = unit_costs[item.id]
        lines.append(
            InvoiceCostPreview(
                ingredient_id=item.id,
                base_unit=item.base_unit,
                current_base_unit_cost=format(item.unit_cost, "f"),
                new_base_unit_cost=format(new_cost, "f"),
                large_increase=item.unit_cost > 0 and new_cost > 2 * item.unit_cost,
            )
        )
    return InvoicePreview(lines=lines)


def confirm(
    session: Session, tenant: UUID, actor: UUID, key: UUID, body: InvoiceConfirmation
) -> tuple[UUID, bool]:
    """Called under the staff mutation lock. Return the invoice ID and whether it was created."""
    supplied_lines = sorted(body.lines, key=lambda line: line.ingredient_id)
    data = (
        body.supplier,
        body.invoice_date.isoformat(),
        body.currency,
        [
            (
                str(line.ingredient_id),
                line.unit,
                str(line.quantity.normalize()),
                str(line.unit_cost.normalize()),
            )
            for line in supplied_lines
        ],
    )
    if body.supplier_reference is not None:
        data = (*data, body.supplier_reference)
    fingerprint = hashlib.sha256(json.dumps(data).encode()).hexdigest()
    invoice, line = db.SupplierInvoice, db.SupplierInvoiceLine
    existing = session.scalar(
        select(invoice).where(invoice.restaurant_id == tenant, invoice.idempotency_key == key)
    )
    if existing:
        if existing.request_hash != fingerprint:
            raise ApiError(
                409, "idempotency_key_reused", "This key already confirmed another invoice."
            )
        return existing.id, False

    if body.supplier_reference is not None and session.scalar(
        select(invoice.id).where(
            invoice.restaurant_id == tenant,
            invoice.supplier == body.supplier,
            invoice.supplier_reference == body.supplier_reference,
        )
    ):
        raise ApiError(
            409, "invoice_already_confirmed", "This supplier invoice number was already confirmed."
        )

    ingredients, unit_costs = _invoice_costs(session, tenant, body, lock=True)
    newer = session.scalar(
        select(invoice.id)
        .join(line, (invoice.id == line.invoice_id) & (invoice.restaurant_id == line.restaurant_id))
        .where(
            invoice.restaurant_id == tenant,
            line.ingredient_id.in_(ingredients),
            invoice.invoice_date > body.invoice_date,
        )
        .limit(1)
    )
    if newer is not None:
        raise ApiError(
            409, "older_invoice", "A newer invoice already sets the cost of an ingredient."
        )

    saved = invoice(
        restaurant_id=tenant,
        supplier=body.supplier,
        supplier_reference=body.supplier_reference,
        invoice_date=body.invoice_date,
        currency=body.currency,
        idempotency_key=key,
        request_hash=fingerprint,
        confirmed_by=actor,
    )
    session.add(saved)
    session.flush()
    lines = [
        line(
            restaurant_id=tenant,
            invoice_id=saved.id,
            ingredient_id=entry.ingredient_id,
            base_unit=ingredients[entry.ingredient_id].base_unit,
            unit=entry.unit,
            quantity=entry.quantity,
            unit_cost=entry.unit_cost,
        )
        for entry in supplied_lines
    ]
    session.add_all(lines)
    session.flush()
    try:
        for entry in lines:
            change_ingredient_cost(
                session,
                tenant,
                entry.ingredient_id,
                unit_costs[entry.ingredient_id],
                changed_by=actor,
                invoice_line_id=entry.id,
            )
    except RecipeError as exc:
        raise ApiError(
            409, "invoice_cost_unavailable", "The ingredient costs could not be recorded."
        ) from exc
    session.add(
        db.StaffAudit(
            restaurant_id=tenant,
            actor_id=actor,
            action="invoices.confirm",
            outcome="allowed",
            target=str(saved.id),
        )
    )
    return saved.id, True


def price_source(
    invoice: db.SupplierInvoice | None, line: db.SupplierInvoiceLine | None
) -> InvoicePriceSource | None:
    if invoice is None or line is None:
        return None
    return InvoicePriceSource(
        invoice_id=invoice.id,
        line_id=line.id,
        supplier=invoice.supplier,
        supplier_reference=invoice.supplier_reference,
        invoice_date=invoice.invoice_date,
        quantity=format(line.quantity, "f"),
        unit=line.unit,
        unit_cost=format(line.unit_cost, "f"),
        base_unit=line.base_unit,
        exact_base_unit_cost=format(
            _base_unit_cost(line.unit_cost, line.unit, line.base_unit), "f"
        ),
        currency=invoice.currency,
    )
