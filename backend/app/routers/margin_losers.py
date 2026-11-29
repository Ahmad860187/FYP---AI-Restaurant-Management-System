"""SCRUM-90: the dishes losing the most margin, with the records behind each figure."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.dependencies import DatabaseSession
from app.errors import ApiError, error_responses
from app.insights import margin_losers, metrics, price_suggestion
from app.models import StaffAudit
from app.schemas.common import UtcDatetime
from app.schemas.insights import Period, PeriodUsed
from app.staff_auth import Access, require

CENT = Decimal("0.01")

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


class PastPriceChange(BaseModel):
    changed_at: UtcDatetime
    old_price: str
    new_price: str
    days_before: int = Field(description="Open days measured before the change (at most 28).")
    days_after: int
    daily_before: str = Field(description="Dishes sold per open day before, to 0.01.")
    daily_after: str
    elasticity: str = Field(description="Arc elasticity of this change, to 0.01.")


class DemandEffect(BaseModel):
    status: Literal["estimated", "not_enough_history", "out_of_range"] = Field(
        description="`out_of_range`: the measured elasticity puts the suggested price "
        "beyond what can be projected, so no figure is given; the break-even still is."
    )
    expected_change_percent: str | None = Field(
        description="Expected change in dishes sold at the suggested price, to 0.1."
    )
    change_percent_low: str | None = Field(description="Low end of the 95% range.")
    change_percent_high: str | None
    elasticity: str | None = Field(description="Median elasticity of the measured changes.")
    basis: list[PastPriceChange] = Field(
        description="The dish's own past price changes the estimate is built from."
    )


class PriceSuggestion(BaseModel):
    period: PeriodUsed
    defaults_applied: list[str]
    currency: str
    menu_item_id: UUID
    name: str
    units_sold: int = Field(description="Dishes sold in the period.")
    current_price: str
    cost_now: str = Field(description="Recipe cost of one dish today, to 0.000001.")
    margin_now_per_dish: str = Field(description="current_price - cost_now, exact.")
    margin_lost_per_dish: str = Field(
        description="From the start of the period to now; 0 or less when recovered."
    )
    status: Literal["suggested", "margin_recovered"] = Field(
        description="`margin_recovered`: the dish was on the list for the period but its "
        "margin is back with today's prices and costs, so no new price is suggested and "
        "the suggestion fields below are null."
    )
    suggested_price: str | None = Field(
        description="current_price + margin_lost_per_dish, rounded up to the cent. "
        "Never applied automatically."
    )
    margin_restored_per_dish: str | None = Field(description="suggested_price - current_price.")
    margin_restored_for_period: str | None = Field(
        description="margin_restored_per_dish x units_sold: the period again at the new price "
        "if the same number of dishes sold."
    )
    break_even_drop_percent: str | None = Field(
        description="Share of dishes that can be lost at the suggested price before total "
        "margin falls below today's, to 0.1. Null when today's margin is not positive."
    )
    demand: DemandEffect | None
    cost_changes: list[CostChangeEvidence]
    notes: list[str]


def _evidence(dish: margin_losers.MarginLoser) -> list[CostChangeEvidence]:
    return [
        CostChangeEvidence(
            source_id=change.id,
            ingredient_id=change.ingredient_id,
            ingredient_name=ingredient_name,
            old_unit_cost=format(change.old_unit_cost, "f"),
            new_unit_cost=format(change.new_unit_cost, "f"),
            changed_at=change.changed_at,
        )
        for change, ingredient_name in dish.changes
    ]


def _demand_note(demand: price_suggestion.DemandEffect | None) -> str:
    if demand is None:
        return (
            "The margin has recovered since the period with today's prices and costs, so no "
            "new price is suggested."
        )
    if demand.status == "out_of_range":
        return (
            "This dish's past price changes give an elasticity that cannot project the "
            "suggested price, so no demand figure is shown. The break-even needs no estimate."
        )
    if demand.basis:
        return (
            "The demand estimate uses only this dish's own recorded price changes and the "
            "sales on open days around them. Seasons, events or other changes are not "
            "separated out, so treat the range as a guide."
        )
    return (
        "This dish has no past price change with enough sales around it, so its effect on "
        "demand is not estimated. The break-even figure needs no estimate."
    )


def _optional(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


@dataclass(frozen=True)
class Suggestion:
    """What the owner sees when opening a suggestion, shared with its approval (SCRUM-92)."""

    restaurant: Any
    resolved: Any
    scope: Any
    found: margin_losers.MarginReport
    dish: margin_losers.MarginLoser
    advice: price_suggestion.PriceSuggestion | None  # None: the margin has recovered


def resolve_suggestion(
    session: Session, tenant: UUID, menu_item_id: UUID, period: Period
) -> Suggestion:
    """The suggestion for a dish on the period's list.

    - 404 `dish_not_on_list` / `margin_unknown_now`: see `suggest_price`.
    """
    restaurant, resolved, scope = metrics.resolve_scope(
        session, tenant, SimpleNamespace(period=period)
    )
    # The dish must be on the list the owner opened: the period's own comparison.
    listed = margin_losers.report(
        session, tenant, resolved.start, resolved.end, scope.starts_at, scope.ends_at
    )
    if all(item.menu_item_id != menu_item_id for item in listed.ranked):
        raise ApiError(
            404,
            "dish_not_on_list",
            "This dish is not losing margin in the period, so there is no price to suggest.",
        )
    # The suggestion itself is about today's price: start of the period compared to now.
    found = margin_losers.report(
        session,
        tenant,
        resolved.start,
        resolved.end,
        scope.starts_at,
        scope.ends_at,
        compare_now=True,
    )
    dish = found.computed.get(menu_item_id)
    if dish is None:
        raise ApiError(
            404,
            "margin_unknown_now",
            "This dish's margin cannot be computed with today's prices and recipe.",
        )
    advice = (
        None
        if dish.margin_lost_per_dish <= 0
        else price_suggestion.suggest(
            session, tenant, dish, found.currency, restaurant.timezone, restaurant.today
        )
    )
    return Suggestion(restaurant, resolved, scope, found, dish, advice)


@router.get(
    "/margin-losers/{menu_item_id}/suggestion",
    response_model=PriceSuggestion,
    summary="Suggest a price for a dish losing margin",
    responses=error_responses(404),
)
def suggest_price(
    menu_item_id: UUID,
    period: Annotated[Period, Query()],
    access: Annotated[Access, Depends(require("reports.read"))],
    session: DatabaseSession,
    response: Response,
) -> PriceSuggestion:
    """Read-only, `reports.read`, no-store. For a dish on the margin-losers list: the price that
    restores its margin, the margin restored, and the expected effect on demand with its
    95% range, estimated only from the dish's own past price changes. Nothing is changed;
    approving a price is a separate step.

    The dish must be on the list for the same period (compared at the period's end). The
    suggestion then uses today's prices and costs; if the margin has recovered since,
    `status` is `margin_recovered` and nothing is suggested.

    - 404 `dish_not_on_list`: the dish is not on the margin-losers list for the period.
    - 404 `margin_unknown_now`: on the list, but its margin cannot be computed today.
    - 422 `validation_error` / `period_in_future`, 403 `permission_denied`: as for the list.
    """
    tenant = access.member.restaurant_id
    response.headers["Cache-Control"] = "no-store"
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    shown = resolve_suggestion(session, tenant, menu_item_id, period)
    resolved, scope = shown.resolved, shown.scope
    found, dish, advice = shown.found, shown.dish, shown.advice
    demand = None if advice is None else advice.demand
    result = PriceSuggestion(
        period=PeriodUsed(
            start_date=resolved.start,
            end_date=resolved.end,
            starts_at=scope.starts_at,
            ends_at=scope.ends_at,
            description=resolved.description,
        ),
        defaults_applied=resolved.defaults,
        currency=found.currency,
        menu_item_id=dish.menu_item_id,
        name=dish.name,
        units_sold=dish.units_sold,
        current_price=format(dish.price_end, "f"),
        cost_now=format(dish.cost_end, "f"),
        margin_now_per_dish=format(dish.price_end - dish.cost_end, "f"),
        margin_lost_per_dish=format(dish.margin_lost_per_dish, "f"),
        status="margin_recovered" if advice is None else "suggested",
        suggested_price=None if advice is None else format(advice.suggested_price, "f"),
        margin_restored_per_dish=None
        if advice is None
        else format(advice.margin_restored_per_dish, "f"),
        margin_restored_for_period=None
        if advice is None
        else format(advice.margin_restored_per_dish * dish.units_sold, "f"),
        break_even_drop_percent=None
        if advice is None
        else _optional(advice.break_even_drop_percent),
        demand=None
        if demand is None
        else DemandEffect(
            status=demand.status,
            expected_change_percent=_optional(demand.change_percent),
            change_percent_low=_optional(demand.change_percent_low),
            change_percent_high=_optional(demand.change_percent_high),
            elasticity=_optional(demand.elasticity),
            basis=[
                PastPriceChange(
                    changed_at=change.changed_at,
                    old_price=format(change.old_price, "f"),
                    new_price=format(change.new_price, "f"),
                    days_before=change.days_before,
                    days_after=change.days_after,
                    daily_before=format(change.daily_before.quantize(CENT, ROUND_HALF_UP), "f"),
                    daily_after=format(change.daily_after.quantize(CENT, ROUND_HALF_UP), "f"),
                    elasticity=format(change.elasticity.quantize(CENT, ROUND_HALF_UP), "f"),
                )
                for change in demand.basis
            ],
        ),
        cost_changes=_evidence(dish),
        notes=[
            *resolved.notes,
            "The suggested price restores the margin the dish had when the period started. "
            "It is a suggestion: no price is changed automatically.",
            _demand_note(demand),
        ],
    )
    session.add(
        StaffAudit(
            restaurant_id=tenant,
            actor_id=access.user_id,
            action="reports.read",
            outcome="allowed",
            target="margin_losers:suggestion",
        )
    )
    session.commit()
    return result
