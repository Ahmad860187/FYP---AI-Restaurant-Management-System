"""SCRUM-92: approve a suggested price explicitly, then measure its effect."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import menu_prices
from app.dependencies import DatabaseSession
from app.errors import ApiError, error_responses
from app.insights import metrics, price_effect
from app.models import (
    PRICE_MEASURE_DAYS_DEFAULT,
    PRICE_MEASURE_DAYS_RANGE,
    PriceChangeApproval,
    StaffAudit,
)
from app.routers.margin_losers import resolve_suggestion
from app.schemas.common import RequestModel, UtcDatetime
from app.schemas.insights import Period
from app.staff_auth import Access, require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}/insights",
    tags=["insights"],
    responses=error_responses(401, 403, 404, 409, 422, 503),
)

MONEY_PATTERN = r"^(0|[1-9][0-9]{0,11})\.[0-9]{2}$"
CENT = Decimal("0.01")


class PriceApproval(RequestModel):
    period: Period = Field(description="The period of the list the suggestion came from.")
    seen_price: Annotated[str, Field(pattern=MONEY_PATTERN)] = Field(
        description="The current price the owner saw. Refused if it changed since."
    )
    price: Annotated[str, Field(pattern=MONEY_PATTERN)] = Field(
        description="The price the owner approves: the suggestion, or another they choose."
    )
    measure_days: int = Field(
        PRICE_MEASURE_DAYS_DEFAULT,
        ge=PRICE_MEASURE_DAYS_RANGE[0],
        le=PRICE_MEASURE_DAYS_RANGE[1],
        description="Business days measured before and after the change.",
    )


class ApprovedPriceChange(BaseModel):
    approval_id: UUID
    menu_item_id: UUID
    currency: str
    old_price: str
    new_price: str
    suggested_price: str
    period_start: str
    period_end: str
    measure_days: int
    approved_at: UtcDatetime
    price_id: UUID = Field(description="The menu price record the approval opened.")


class DailyEffectSales(BaseModel):
    business_date: date
    dishes_sold: int


class EffectWindow(BaseModel):
    start_date: str
    end_date: str
    open_days: int = Field(description="Days in the window with any order.")
    dishes_sold: int
    sales_by_day: list[DailyEffectSales] = Field(
        description="Dish quantities grouped by the business day of the source orders."
    )
    dishes_per_day: str | None = Field(description="To 0.01.")
    margin_per_day: str | None = Field(
        description="Dishes per open day x (price - the frozen cost), to the cent. Null when "
        "`status` is `price_changed`, since another price was in effect."
    )


class EffectOutcome(BaseModel):
    status: Literal["measuring", "measured", "uncertain", "unavailable"]
    reason: (
        Literal[
            "window_open",
            "price_changed",
            "not_enough_days",
            "interval_overlaps_zero",
            "other_order_volume_changed",
        ]
        | None
    )
    expected_margin: str | None = Field(
        description="Estimated margin without the price change over the open days after approval."
    )
    observed_margin: str | None = Field(
        description="Margin on recorded sales at the approved price."
    )
    margin_difference: str | None = Field(
        description="Observed margin minus the estimated baseline. Null for inconclusive outcomes."
    )


class PriceChangeEffect(BaseModel):
    approval: ApprovedPriceChange
    effective_date: str = Field(description="Business date the new price started.")
    status: Literal["measuring", "measured", "not_enough_days", "price_changed"] = Field(
        description="`measuring` until `measured_from`; `not_enough_days` when either window "
        "has fewer than 7 open days; `price_changed` when another price was in effect in a "
        "window (a manual edit or a later approval), so no figure is given."
    )
    measured_from: str = Field(description="First business day the result is complete.")
    cost_per_dish: str = Field(
        description="Recipe cost of one dish when approved, frozen for both windows."
    )
    before: EffectWindow
    after: EffectWindow
    outcome: EffectOutcome
    margin_change_per_day: str | None = Field(description="after - before, to the cent.")
    margin_change_low: str | None = Field(description="Low end of the 95% range.")
    margin_change_high: str | None
    verdict: Literal["gain", "loss", "uncertain"] | None = Field(
        description="`uncertain` when the 95% range includes zero: never a firm number."
    )
    notes: list[str]


class PriceEffectOrder(BaseModel):
    order_id: UUID
    business_date: date
    display_number: int
    dishes_sold: int


class PriceEffectOrders(BaseModel):
    rows: list[PriceEffectOrder]
    dishes_sold: int
    next_offset: int | None


def _approved(approval: PriceChangeApproval) -> ApprovedPriceChange:
    return ApprovedPriceChange(
        approval_id=approval.id,
        menu_item_id=approval.menu_item_id,
        currency=approval.currency,
        old_price=format(approval.old_price, "f"),
        new_price=format(approval.new_price, "f"),
        suggested_price=format(approval.suggested_price, "f"),
        period_start=approval.period_start.isoformat(),
        period_end=approval.period_end.isoformat(),
        measure_days=approval.measure_days,
        approved_at=approval.approved_at,
        price_id=approval.price_id,
    )


@router.post(
    "/margin-losers/{menu_item_id}/suggestion/approve",
    response_model=ApprovedPriceChange,
    status_code=201,
    summary="Approve a price for a dish losing margin",
)
def approve_price(
    menu_item_id: UUID,
    body: PriceApproval,
    access: Annotated[Access, Depends(require("menu.prices.update"))],
    session: DatabaseSession,
    response: Response,
) -> ApprovedPriceChange:
    """`menu.prices.update`, CSRF/Origin, no-store. The only way a suggestion changes a price:
    the owner names the price explicitly. It is applied like any price change (open POS and
    QR menus refresh, audited as `menu.prices.update`) and recorded with the suggestion, so
    its effect is measured over `measure_days` business days before and after.

    - 404 `dish_not_on_list` / `margin_unknown_now`: as for the suggestion.
    - 409 `margin_recovered`: nothing to approve, the margin is back.
    - 409 `price_changed`: the price is no longer `seen_price`; reopen the suggestion.
    - 422 `price_unchanged`: `price` equals the current price.
    """
    tenant = access.member.restaurant_id
    response.headers["Cache-Control"] = "no-store"
    result = _approved(record_price_approval(session, tenant, access.user_id, menu_item_id, body))
    session.commit()
    return result


def record_price_approval(
    session: Session,
    tenant: UUID,
    actor_id: UUID,
    menu_item_id: UUID,
    body: PriceApproval,
    *,
    match_suggestion: bool = False,
) -> PriceChangeApproval:
    """Apply and record an approval within the caller's transaction."""
    # The price the owner saw is the reference for every check below: a stale screen is
    # refused, and a price changed while the suggestion is recomputed is never overwritten.
    seen, price = Decimal(body.seen_price), Decimal(body.price)
    stale = ApiError(409, "price_changed", "The price changed since; reopen the suggestion.")
    if menu_prices.current_price(session, tenant, menu_item_id) != seen:
        raise stale
    shown = resolve_suggestion(session, tenant, menu_item_id, body.period)
    if shown.dish.price_end != seen:
        raise stale
    if shown.advice is None:
        raise ApiError(409, "margin_recovered", "The margin has recovered; nothing to approve.")
    if match_suggestion and shown.advice.suggested_price != price:
        raise ApiError(409, "suggestion_unavailable", "The suggestion changed. Refresh the list.")
    if price == seen:
        raise ApiError(422, "price_unchanged", "The approved price equals the current price.")
    closed, opened = menu_prices.set_price(session, tenant, menu_item_id, price, actor_id=actor_id)
    if closed.amount != seen:  # changed after the reads, before the row lock
        raise stale
    approval = PriceChangeApproval(
        restaurant_id=tenant,
        menu_item_id=menu_item_id,
        price_id=opened.id,
        currency=opened.currency,
        old_price=seen,
        new_price=price,
        suggested_price=shown.advice.suggested_price,
        cost_per_dish=shown.dish.cost_end,
        period_start=shown.resolved.start,
        period_end=shown.resolved.end,
        measure_days=body.measure_days,
        approved_by=actor_id,
        approved_at=opened.valid_from,
    )
    session.add(approval)
    session.flush()
    return approval


def _money(value: Decimal | None) -> str | None:
    return None if value is None else metrics.fixed(value)


def _window(window: price_effect.Window) -> EffectWindow:
    return EffectWindow(
        start_date=window.start.isoformat(),
        end_date=window.end.isoformat(),
        open_days=window.open_days,
        dishes_sold=window.dishes_sold,
        sales_by_day=[
            DailyEffectSales(business_date=day, dishes_sold=int(quantity))
            for day, quantity in window.sales_by_day.items()
        ],
        dishes_per_day=_money(window.dishes_per_day),
        margin_per_day=_money(window.margin_per_day),
    )


def effect_response(effect: price_effect.PriceEffect) -> PriceChangeEffect:
    approval = effect.approval
    outcome = effect.outcome()
    return PriceChangeEffect(
        approval=_approved(approval),
        effective_date=effect.effective_date.isoformat(),
        status=effect.status,
        measured_from=effect.measured_from.isoformat(),
        cost_per_dish=format(effect.cost_per_dish, "f"),
        before=_window(effect.before),
        after=_window(effect.after),
        outcome=EffectOutcome(
            status=outcome.status,
            reason=outcome.reason,
            expected_margin=_money(outcome.expected_margin),
            observed_margin=_money(outcome.observed_margin),
            margin_difference=_money(outcome.margin_difference),
        ),
        margin_change_per_day=_money(effect.margin_change_per_day),
        margin_change_low=_money(effect.margin_change_low),
        margin_change_high=_money(effect.margin_change_high),
        verdict=effect.verdict,
        notes=[
            "Margin per open day is dishes sold that day times (price - the recipe cost "
            "frozen at approval), so later ingredient changes do not move the result. The "
            "change day is left out, and a result needs the old and approved prices to have "
            "held through their windows.",
            "This is a historical comparison. Shifts in total orders per open day or in "
            "sales of other dishes, including a shared daily spike, can make the effect "
            "uncertain. Guests switching to other dishes can also affect the comparison.",
            "The expected margin uses the old average margin per open day and the number "
            "of open days after the change. The observed margin uses recorded sales at "
            "the approved price and the same frozen cost.",
        ],
    )


@router.get(
    "/price-changes/{approval_id}/effect",
    response_model=PriceChangeEffect,
    summary="Measure an approved price change",
)
def price_change_effect(
    approval_id: UUID,
    access: Annotated[Access, Depends(require("reports.read"))],
    session: DatabaseSession,
    response: Response,
) -> PriceChangeEffect:
    """Read-only, `reports.read`, no-store, one snapshot, audited. Margin per open day in
    the `measure_days` business days before and after the approved change, with a 95%
    range, once the after window is complete; `measuring` until then.

    - 404 `not_found`: no such approval in the restaurant.
    """
    tenant = access.member.restaurant_id
    response.headers["Cache-Control"] = "no-store"
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    approval = price_effect.find(session, tenant, approval_id)
    if approval is None:
        raise ApiError(404, "not_found", "Not found.")
    # Only the restaurant's timezone and business date are needed, not a period.
    restaurant, _, _ = metrics.resolve_scope(session, tenant, SimpleNamespace(period=Period()))
    effect = price_effect.measure(session, approval, restaurant.timezone, restaurant.today)
    result = effect_response(effect)
    session.add(
        StaffAudit(
            restaurant_id=tenant,
            actor_id=access.user_id,
            action="reports.read",
            outcome="allowed",
            target="price_changes:effect",
        )
    )
    session.commit()
    return result


@router.get(
    "/price-changes/{approval_id}/effect/orders",
    response_model=PriceEffectOrders,
    summary="List orders behind an approved price effect",
)
def price_effect_orders(
    approval_id: UUID,
    window: Literal["before", "after"],
    access: Annotated[Access, Depends(require("reports.read"))],
    session: DatabaseSession,
    response: Response,
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> PriceEffectOrders:
    tenant = access.member.restaurant_id
    response.headers["Cache-Control"] = "no-store"
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    approval = price_effect.find(session, tenant, approval_id)
    if approval is None:
        raise ApiError(404, "not_found", "No such approval in the restaurant.")
    context = metrics.restaurant_context(session, tenant)
    result = price_effect.measure(session, approval, context.timezone, context.today)
    selected = result.before if window == "before" else result.after
    query = price_effect.order_evidence(approval, selected.start, selected.end).subquery()
    rows = (
        session.execute(
            select(query)
            .order_by(query.c.business_date, query.c.display_number, query.c.order_id)
            .offset(offset)
            .limit(limit + 1)
        )
        .mappings()
        .all()
    )
    session.add(
        StaffAudit(
            restaurant_id=tenant,
            actor_id=access.user_id,
            action="reports.read",
            outcome="allowed",
            target="price_changes:effect_orders",
        )
    )
    session.commit()
    return PriceEffectOrders(
        rows=[PriceEffectOrder.model_validate(row) for row in rows[:limit]],
        dishes_sold=selected.dishes_sold,
        next_offset=offset + limit if len(rows) > limit else None,
    )
