"""SCRUM-88: ingredient price rises above the restaurant's tolerance, with affected dishes."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from app.dependencies import DatabaseSession
from app.errors import error_responses
from app.insights import metrics, periods, price_rises
from app.models import StaffAudit
from app.schemas.common import UtcDatetime
from app.schemas.insights import Period, PeriodUsed
from app.schemas.invoices import InvoicePriceSource
from app.staff_auth import Access, require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}/insights",
    tags=["insights"],
    responses=error_responses(401, 403, 404, 422, 503),
)


class AffectedDish(BaseModel):
    menu_item_id: UUID
    name: str


class PriceRiseFinding(BaseModel):
    kind: Literal["ingredient_price_rise"] = "ingredient_price_rise"
    source_id: int = Field(description="The `ingredient_cost_changes` record behind the finding.")
    ingredient_id: UUID
    ingredient_name: str
    supplier: str | None = Field(
        description="Supplier on the confirmed invoice, when there is a linked line."
    )
    invoice: InvoicePriceSource | None = Field(
        default=None, exclude_if=lambda source: source is None
    )
    old_unit_cost: str = Field(description="Exact decimal string, per `base_unit`.")
    new_unit_cost: str
    currency: str
    base_unit: str
    rise_percent: str | None = Field(
        description="Rounded up to 0.01. Null when the old cost was zero."
    )
    changed_at: UtcDatetime
    dishes: list[AffectedDish] = Field(
        description="Dishes whose recipe uses the ingredient now, directly or in a sub-recipe."
    )


class PriceRiseFindings(BaseModel):
    period: PeriodUsed
    defaults_applied: list[str]
    tolerance_percent: str
    findings: list[PriceRiseFinding]
    notes: list[str]


@router.get(
    "/price-rises",
    response_model=PriceRiseFindings,
    summary="List ingredient price rises above the tolerance",
)
def list_price_rises(
    period: Annotated[Period, Query()],
    access: Annotated[Access, Depends(require("reports.read"))],
    session: DatabaseSession,
    response: Response,
) -> PriceRiseFindings:
    """Read-only, `reports.read`, no-store. One finding per recorded ingredient cost change
    whose rise is above the restaurant's tolerance, newest first, with the dishes affected.

    The period is given as query parameters with the same rules as a metric period; with
    none, the last 7 complete business days are used and `defaults_applied` says so. An
    empty `findings` list means no recorded rise was above the tolerance.

    - 422 `validation_error` / `period_in_future`: as for a metric query.
    - 404 `not_found`, 403 `permission_denied`: as for every staff report.
    """
    tenant = access.member.restaurant_id
    response.headers["Cache-Control"] = "no-store"
    restaurant = metrics._restaurant(session, tenant)
    resolved = periods.resolve(period, restaurant.today)
    bounds = {"start": resolved.start, "end": resolved.end, "tz": restaurant.timezone}
    starts_at, ends_at = session.execute(metrics._WINDOW, bounds).one()
    rises = price_rises.find(session, tenant, starts_at, ends_at)
    result = PriceRiseFindings(
        period=PeriodUsed(
            start_date=resolved.start,
            end_date=resolved.end,
            starts_at=starts_at,
            ends_at=ends_at,
            description=resolved.description,
        ),
        defaults_applied=resolved.defaults,
        tolerance_percent=format(price_rises.tolerance_percent(session, tenant), "f"),
        findings=[
            PriceRiseFinding(
                source_id=rise.change.id,
                ingredient_id=rise.ingredient.id,
                ingredient_name=rise.ingredient.name,
                supplier=rise.invoice.supplier if rise.invoice else None,
                invoice=rise.invoice,
                old_unit_cost=format(rise.change.old_unit_cost, "f"),
                new_unit_cost=format(rise.change.new_unit_cost, "f"),
                currency=rise.ingredient.currency,
                base_unit=rise.ingredient.base_unit,
                rise_percent=None if rise.rise_percent is None else format(rise.rise_percent, "f"),
                changed_at=rise.change.changed_at,
                dishes=[
                    AffectedDish(menu_item_id=dish.menu_item_id, name=dish.name)
                    for dish in rise.dishes
                ],
            )
            for rise in rises
        ],
        notes=[
            *resolved.notes,
            "Built from recorded ingredient cost changes. Supplier details come from linked "
            "confirmed invoices when available.",
            "The tolerance and the affected dishes are today's, not those at the time of "
            "the change. Menu prices are never changed automatically.",
        ],
    )
    session.add(
        StaffAudit(
            restaurant_id=tenant,
            actor_id=access.user_id,
            action="reports.read",
            outcome="allowed",
            target="price_rises",
        )
    )
    session.commit()
    return result
