"""Ingredient price-rise findings (SCRUM-88).

A finding is one recorded cost change (``ingredient_cost_changes``, SCRUM-42) whose rise
is above the restaurant's tolerance, with the dishes that use the ingredient. Findings are
computed on read from those records, so nothing is estimated and nothing is stored twice.

Confirmed invoice changes retain the exact source line. Other recorded changes are
still available as cost history.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_UP, Decimal

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.invoices import price_source
from app.models import (
    Ingredient,
    IngredientCostChange,
    Recipe,
    Restaurant,
    SupplierInvoice,
    SupplierInvoiceLine,
)
from app.recipes import dishes_using_ingredients
from app.schemas.invoices import InvoicePriceSource

PERCENT_STEP = Decimal("0.01")


@dataclass(frozen=True)
class PriceRise:
    change: IngredientCostChange
    ingredient: Ingredient
    # None when the old cost was zero: a rise from nothing has no percentage.
    rise_percent: Decimal | None
    dishes: list[Recipe]  # dish recipes using the ingredient today, by name
    invoice: InvoicePriceSource | None = None


def tolerance_percent(session: Session, restaurant_id: uuid.UUID) -> Decimal:
    return session.scalar(
        select(Restaurant.price_rise_tolerance_percent).where(Restaurant.id == restaurant_id)
    )


def above_tolerance(query: Select) -> Select:
    """Keep only the cost changes that rise above their restaurant's tolerance.

    The one rule for a price rise, shared by the findings and the pre-shift brief. Exact:
    ``(new - old) * 100 > tolerance * old``, so a rise equal to the tolerance is not
    reported and a rise from a zero cost always is. ``query`` selects from
    ``IngredientCostChange``.
    """
    change = IngredientCostChange
    return query.join(Restaurant, Restaurant.id == change.restaurant_id).where(
        (change.new_unit_cost - change.old_unit_cost) * 100
        > Restaurant.price_rise_tolerance_percent * change.old_unit_cost
    )


def evidence_query(restaurant_id: uuid.UUID, starts_at: datetime, ends_at: datetime) -> Select:
    """Share the tolerance and source selection across findings and the brief."""
    change, ingredient = IngredientCostChange, Ingredient
    invoice, line = SupplierInvoice, SupplierInvoiceLine
    return above_tolerance(
        select(change, ingredient, invoice, line)
        .join(
            ingredient,
            (ingredient.restaurant_id == change.restaurant_id)
            & (ingredient.id == change.ingredient_id),
        )
        .outerjoin(
            line,
            (line.restaurant_id == change.restaurant_id)
            & (line.ingredient_id == change.ingredient_id)
            & (line.id == change.invoice_line_id),
        )
        .outerjoin(
            invoice,
            (invoice.restaurant_id == line.restaurant_id) & (invoice.id == line.invoice_id),
        )
        .where(
            change.restaurant_id == restaurant_id,
            change.changed_at >= starts_at,
            change.changed_at < ends_at,
        )
    )


def find(
    session: Session, restaurant_id: uuid.UUID, starts_at: datetime, ends_at: datetime
) -> list[PriceRise]:
    """Rises above the tolerance recorded in ``[starts_at, ends_at)``, newest first."""
    change = IngredientCostChange
    rows = session.execute(
        evidence_query(restaurant_id, starts_at, ends_at).order_by(
            change.changed_at.desc(), change.id.desc()
        )
    ).all()
    dishes = dishes_using_ingredients(session, restaurant_id, {item.id for _, item, _, _ in rows})
    return [
        PriceRise(
            change=event,
            ingredient=item,
            rise_percent=rise_percent(event.old_unit_cost, event.new_unit_cost),
            dishes=dishes[item.id],
            invoice=price_source(invoice, line),
        )
        for event, item, invoice, line in rows
    ]


def rise_percent(old: Decimal, new: Decimal) -> Decimal | None:
    """Rounded up to 0.01, so a reported rise never shows as equal to the tolerance."""
    if old == 0:
        return None
    return ((new - old) * 100 / old).quantize(PERCENT_STEP, ROUND_UP)
