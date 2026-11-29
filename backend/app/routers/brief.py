"""SCRUM-68: on-demand brief from available records; no forecasts are invented."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app import models as db
from app.dependencies import DatabaseSession
from app.errors import error_responses
from app.insights import daily_findings, metrics, prep_suggestions, price_rises
from app.invoices import price_source
from app.schemas.common import UtcDatetime
from app.schemas.insights import MetricResult, Period, SalesSummaryQuery, SoldOutTimeQuery
from app.schemas.invoices import InvoicePriceSource
from app.staff_auth import Access, require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}/insights",
    tags=["insights"],
    responses=error_responses(401, 403, 404, 422, 503),
)


class BriefPriceRise(BaseModel):
    source_id: int
    ingredient_id: UUID
    name: str
    old_unit_cost: str
    new_unit_cost: str
    currency: str
    base_unit: str
    changed_at: UtcDatetime
    invoice: InvoicePriceSource | None = Field(
        default=None, exclude_if=lambda source: source is None
    )


class ShiftBrief(BaseModel):
    restaurant_name: str
    timezone: str
    business_date: date
    generated_at: UtcDatetime
    delivery: Literal["on_demand"] = "on_demand"
    sales: MetricResult
    sold_out: MetricResult
    price_rise_count: int
    price_rises: list[BriefPriceRise]
    missing_inputs: list[str]
    still_sold_out: list[str]
    notes: list[str]
    daily_findings: daily_findings.DailyFindings


class BriefPriceEvidence(BaseModel):
    business_date: date
    timezone: str
    record_count: int
    offset: int
    next_offset: int | None
    records: list[BriefPriceRise]


def _price_record(
    event: db.IngredientCostChange,
    item: db.Ingredient,
    invoice: db.SupplierInvoice | None,
    line: db.SupplierInvoiceLine | None,
) -> BriefPriceRise:
    return BriefPriceRise(
        source_id=event.id,
        ingredient_id=item.id,
        name=item.name,
        old_unit_cost=format(event.old_unit_cost, "f"),
        new_unit_cost=format(event.new_unit_cost, "f"),
        currency=item.currency,
        base_unit=item.base_unit,
        changed_at=event.changed_at,
        invoice=price_source(invoice, line),
    )


@router.get("/brief/price-evidence", response_model=BriefPriceEvidence)
def price_evidence(
    business_date: date,
    access: Annotated[Access, Depends(require("reports.read"))],
    session: DatabaseSession,
    response: Response,
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> BriefPriceEvidence:
    """Page the cost rises above the tolerance for an explicit restaurant business day."""
    tenant = access.member.restaurant_id
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    response.headers["Cache-Control"] = "no-store"
    _, _, scope = metrics.resolve_scope(
        session,
        tenant,
        SalesSummaryQuery(metric="sales_summary", period=Period(start_date=business_date)),
    )
    change = db.IngredientCostChange
    query = price_rises.evidence_query(tenant, scope.starts_at, scope.ends_at)
    count = session.scalar(select(func.count()).select_from(query.subquery()))
    records = [
        _price_record(*row)
        for row in session.execute(
            query.order_by(change.changed_at.desc(), change.id.desc()).offset(offset).limit(limit)
        )
    ]
    session.add(
        db.StaffAudit(
            restaurant_id=tenant,
            actor_id=access.user_id,
            action="reports.read",
            outcome="allowed",
            target="evidence:brief_prices",
        )
    )
    session.commit()
    return BriefPriceEvidence(
        business_date=business_date,
        timezone=scope.timezone,
        record_count=count,
        offset=offset,
        next_offset=offset + limit if offset + limit < count else None,
        records=records,
    )


@router.get("/brief/daily-sales-evidence", response_model=daily_findings.DailySalesEvidence)
def daily_sales_evidence(
    business_date: date,
    hour: Annotated[int, Query(ge=0, le=23)],
    access: Annotated[Access, Depends(require("reports.read"))],
    session: DatabaseSession,
    response: Response,
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> daily_findings.DailySalesEvidence:
    """Open one finding onto its target-hour and matching-weekday orders."""
    response.headers["Cache-Control"] = "no-store"
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    tenant = access.member.restaurant_id
    result = daily_findings.evidence(session, tenant, business_date, hour, offset, limit)
    session.add(
        db.StaffAudit(
            restaurant_id=tenant,
            actor_id=access.user_id,
            action="reports.read",
            outcome="allowed",
            target="evidence:daily_sales",
        )
    )
    session.commit()
    return result


@router.get("/brief", response_model=ShiftBrief, summary="Read the available pre-shift brief")
def read_brief(
    access: Annotated[Access, Depends(require("reports.read"))],
    session: DatabaseSession,
    response: Response,
) -> ShiftBrief:
    """Yesterday's completed restaurant business day (04:00 rollover).

    reports.read. Read-only and no-store. Produces a brief when opened, not a scheduled
    delivery. Missing demand/prep/shift sources are explicit; no generated estimates.
    Price rises are the latest three above the restaurant's tolerance (the SCRUM-88
    rule), with a total count and original costs.
    """
    tenant = access.member.restaurant_id
    # Authorization can commit its own audit transaction. Start the report
    # snapshot afterwards so every source query sees the same committed state.
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    response.headers["Cache-Control"] = "no-store"
    context = metrics._restaurant(session, tenant)
    sales = metrics.run(
        session,
        tenant,
        SalesSummaryQuery(metric="sales_summary", period=Period(preset="yesterday")),
    )
    period = Period(
        start_date=sales.interpretation.period.start_date,
        end_date=sales.interpretation.period.end_date,
    )
    sold_out = metrics.run(session, tenant, SoldOutTimeQuery(metric="sold_out_time", period=period))
    still_sold_out = list(
        session.scalars(
            select(db.MenuItem.name)
            .where(
                db.MenuItem.restaurant_id == tenant,
                db.MenuItem.id.in_([row.key for row in sold_out.rows]),
                select(db.MenuItemUnavailability.id)
                .where(
                    db.MenuItemUnavailability.restaurant_id == tenant,
                    db.MenuItemUnavailability.menu_item_id == db.MenuItem.id,
                    db.MenuItemUnavailability.reason == "sold_out",
                    db.MenuItemUnavailability.ended_at.is_(None),
                )
                .exists(),
            )
            .order_by(db.MenuItem.name)
        )
    )
    change = db.IngredientCostChange
    scope = sales.interpretation.period
    query = price_rises.evidence_query(tenant, scope.starts_at, scope.ends_at)
    count = session.scalar(select(func.count()).select_from(query.subquery()))
    prices = [
        _price_record(*row)
        for row in session.execute(
            query.order_by(change.changed_at.desc(), change.id.desc()).limit(3)
        )
    ]
    hourly_findings = daily_findings.for_brief(session, tenant, scope.start_date)
    session.add(
        db.StaffAudit(
            restaurant_id=tenant,
            actor_id=access.user_id,
            action="reports.read",
            outcome="allowed",
            target="shift_brief",
        )
    )
    session.commit()
    return ShiftBrief(
        restaurant_name=context.name,
        timezone=context.timezone,
        business_date=scope.start_date,
        generated_at=context.now,
        sales=sales,
        sold_out=sold_out,
        still_sold_out=still_sold_out,
        price_rise_count=count,
        price_rises=prices,
        daily_findings=hourly_findings,
        missing_inputs=[
            "Demand forecast",
            "Preparation quantities",
            "Previous shift problems and actions",
            "Scheduled delivery before shift start",
        ],
        notes=[
            "On-demand brief; no shift schedule or automatic delivery is configured.",
            "Only recorded events are summarized. An empty section is omitted, "
            "not a forecast of no problems.",
            "Ingredient costs are per base unit, not dish selling prices. "
            "Latest three rises above the restaurant's tolerance shown; costs retain "
            "their recorded precision.",
        ],
    )


@router.get(
    "/prep-suggestions",
    response_model=prep_suggestions.PrepPlan,
    summary="Suggest preparation quantities",
)
def prep_plan(
    business_date: date,
    morning_bookings: Annotated[int, Query(ge=0, le=1000)],
    lunch_bookings: Annotated[int, Query(ge=0, le=1000)],
    evening_bookings: Annotated[int, Query(ge=0, le=1000)],
    access: Annotated[Access, Depends(require("kitchen.read"))],
    session: DatabaseSession,
    response: Response,
) -> prep_suggestions.PrepPlan:
    """Use completed matching weekdays and the head chef's bookings by daypart."""
    response.headers["Cache-Control"] = "no-store"
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    return prep_suggestions.suggest(
        session,
        access.member.restaurant_id,
        business_date,
        (morning_bookings, lunch_bookings, evening_bookings),
    )


@router.get("/prep-suggestions/evidence", response_model=prep_suggestions.PrepEvidence)
def prep_evidence(
    business_date: date,
    item_id: UUID,
    part: prep_suggestions.Part,
    bookings: Annotated[int, Query(ge=0, le=1000)],
    access: Annotated[Access, Depends(require("kitchen.read"))],
    session: DatabaseSession,
    response: Response,
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    as_of: date | None = None,
) -> prep_suggestions.PrepEvidence:
    """Read the comparable daypart's order quantities and booking inputs for one dish."""
    response.headers["Cache-Control"] = "no-store"
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    tenant = access.member.restaurant_id
    result = prep_suggestions.evidence(
        session, tenant, business_date, item_id, part, bookings, offset, limit, as_of
    )
    session.add(
        db.StaffAudit(
            restaurant_id=tenant,
            actor_id=access.user_id,
            action="kitchen.read",
            outcome="allowed",
            target="evidence:prep_suggestions",
        )
    )
    session.commit()
    return result
