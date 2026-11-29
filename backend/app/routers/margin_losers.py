"""SCRUM-90: the dishes losing the most margin, with the records behind each figure."""

from types import SimpleNamespace
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from app.dependencies import DatabaseSession
from app.errors import error_responses
from app.insights import margin_losers, metrics
from app.models import StaffAudit
from app.schemas.common import UtcDatetime
from app.schemas.insights import Period, PeriodUsed
from app.staff_auth import Access, require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}/insights",
    tags=["insights"],
    responses=error_responses(401, 403, 404, 422, 503),
)


class MarginLosersQuery(Period):
    limit: int = Field(10, ge=1, le=50, description="How many ranked dishes to return.")


class CostChangeEvidence(BaseModel):
    source_id: int = Field(description="The `ingredient_cost_changes` record.")
    ingredient_id: UUID
    ingredient_name: str
    old_unit_cost: str = Field(description="Exact decimal string, per the ingredient's unit.")
    new_unit_cost: str
    changed_at: UtcDatetime


class MarginLoser(BaseModel):
    menu_item_id: UUID
    name: str
    units_sold: int = Field(description="Dishes sold in the period.")
    price_at_start: str = Field(description="Menu price at `compared_from`; exact decimal.")
    price_at_end: str = Field(description="Menu price at `compared_to`.")
    cost_at_start: str = Field(
        description="Recipe cost of one dish at `compared_from`, rounded half up to 0.000001 "
        "(the precision of ingredient costs). Every figure below is exact from it."
    )
    cost_at_end: str = Field(description="Recipe cost of one dish at `compared_to`.")
    margin_lost_per_dish: str = Field(
        description="(price_at_start - cost_at_start) - (price_at_end - cost_at_end), exact."
    )
    margin_lost: str = Field(description="margin_lost_per_dish x units_sold, exact; the rank.")
    cost_changes: list[CostChangeEvidence] = Field(
        description="Cost changes between `compared_from` and `compared_to` of ingredients "
        "the dish uses."
    )


class UnrankedDish(BaseModel):
    menu_item_id: UUID
    name: str
    reason: Literal["no_recipe", "recipe_incomplete", "new_since_start", "no_price"] = Field(
        description="`new_since_start`: no menu price at `compared_from`, only later. "
        "`no_price`: no menu price at `compared_to`."
    )
    units_sold: int


class MarginLosers(BaseModel):
    period: PeriodUsed
    defaults_applied: list[str]
    currency: str
    compared_from: UtcDatetime = Field(description="When prices and costs are first read.")
    compared_to: UtcDatetime = Field(
        description="When they are read again: the end of the period, or now if it has not "
        "ended. Changes after it are not counted."
    )
    ranked: list[MarginLoser] = Field(description="Highest margin lost first.")
    ranked_count: int = Field(description="Dishes losing margin, before `limit`.")
    unranked: list[UnrankedDish] = Field(
        description="Dishes whose margin cannot be computed, most sold first. Never ranked."
    )
    notes: list[str]


@router.get(
    "/margin-losers",
    response_model=MarginLosers,
    summary="List the dishes losing the most margin",
)
def list_margin_losers(
    query: Annotated[MarginLosersQuery, Query()],
    access: Annotated[Access, Depends(require("reports.read"))],
    session: DatabaseSession,
    response: Response,
) -> MarginLosers:
    """Read-only, `reports.read`, no-store. Dishes ranked by margin lost per dish since
    the period started multiplied by how many sold in the period, highest first. Dishes
    without a recipe, with an unfinished recipe or without a price are in `unranked`.

    The period is given as query parameters with the same rules as a metric period; with
    none, the last 7 complete business days are used and `defaults_applied` says so.
    Every figure is read from one database snapshot.

    - 422 `validation_error` / `period_in_future`: as for a metric query.
    - 404 `not_found`, 403 `permission_denied`: as for every staff report.
    """
    tenant = access.member.restaurant_id
    response.headers["Cache-Control"] = "no-store"
    # Authorization may have committed its audit; start the snapshot afterwards.
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    # A plain Period, so a request without dates is recognised as the default period.
    period = Period(**query.model_dump(include=set(Period.model_fields)))
    _, resolved, scope = metrics.resolve_scope(session, tenant, SimpleNamespace(period=period))
    found = margin_losers.report(
        session, tenant, resolved.start, resolved.end, scope.starts_at, scope.ends_at
    )
    result = MarginLosers(
        period=PeriodUsed(
            start_date=resolved.start,
            end_date=resolved.end,
            starts_at=scope.starts_at,
            ends_at=scope.ends_at,
            description=resolved.description,
        ),
        defaults_applied=resolved.defaults,
        currency=found.currency,
        compared_from=scope.starts_at,
        compared_to=found.compared_to,
        ranked=[
            MarginLoser(
                menu_item_id=dish.menu_item_id,
                name=dish.name,
                units_sold=dish.units_sold,
                price_at_start=format(dish.price_start, "f"),
                price_at_end=format(dish.price_end, "f"),
                cost_at_start=format(dish.cost_start, "f"),
                cost_at_end=format(dish.cost_end, "f"),
                margin_lost_per_dish=format(dish.margin_lost_per_dish, "f"),
                margin_lost=format(dish.margin_lost, "f"),
                cost_changes=[
                    CostChangeEvidence(
                        source_id=change.id,
                        ingredient_id=change.ingredient_id,
                        ingredient_name=ingredient_name,
                        old_unit_cost=format(change.old_unit_cost, "f"),
                        new_unit_cost=format(change.new_unit_cost, "f"),
                        changed_at=change.changed_at,
                    )
                    for change, ingredient_name in dish.changes
                ],
            )
            for dish in found.ranked[: query.limit]
        ],
        ranked_count=len(found.ranked),
        unranked=[
            UnrankedDish(
                menu_item_id=dish.menu_item_id,
                name=dish.name,
                reason=dish.reason,
                units_sold=dish.units_sold,
            )
            for dish in found.unranked
        ],
        notes=[
            *resolved.notes,
            "Margin is menu price minus recipe cost. Both are compared between the start "
            "and the end of the period (now, if it has not ended), with today's recipes, so "
            "only ingredient cost and menu price changes inside it move the margin. Costs "
            "come from the recorded cost history.",
            "A dish's cost is rounded half up to 0.000001, the precision of ingredient "
            "costs; every other figure is exact from it, so margin_lost_per_dish x "
            "units_sold always equals margin_lost.",
            "Dishes that sold none or lost no margin are not listed. Menu prices are never "
            "changed automatically.",
        ],
    )
    session.add(
        StaffAudit(
            restaurant_id=tenant,
            actor_id=access.user_id,
            action="reports.read",
            outcome="allowed",
            target="margin_losers",
        )
    )
    session.commit()
    return result
