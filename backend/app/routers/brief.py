"""Pre-shift brief and its in-app notice (SCRUM-68)."""

from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel
from sqlalchemy import func, select

from app import models as db
from app.dependencies import DatabaseSession
from app.errors import error_responses
from app.insights import metrics, prep_suggestions, price_rises
from app.schemas.alerts import ServiceNote, TableAlert
from app.schemas.common import UtcDatetime
from app.schemas.insights import MetricResult, Period, SalesSummaryQuery, SoldOutTimeQuery
from app.staff_auth import Access, require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}/insights",
    tags=["insights"],
    responses=error_responses(401, 403, 404, 503),
)
NOTICE_LEAD_TIME = timedelta(hours=1)


class BriefPriceRise(BaseModel):
    source_id: int
    ingredient_id: UUID
    name: str
    old_unit_cost: str
    new_unit_cost: str
    currency: str
    base_unit: str
    changed_at: UtcDatetime


class BriefShift(BaseModel):
    id: UUID
    starts_at: UtcDatetime
    ends_at: UtcDatetime


class PreviousShift(BaseModel):
    shift: BriefShift
    warnings: list[TableAlert]
    service_notes: list[ServiceNote]


class ShiftBrief(BaseModel):
    restaurant_name: str
    timezone: str
    business_date: date
    generated_at: UtcDatetime
    delivery: Literal["on_demand", "pre_shift"] = "on_demand"
    sales: MetricResult
    sold_out: MetricResult
    price_rise_count: int
    price_rises: list[BriefPriceRise]
    missing_inputs: list[str]
    still_sold_out: list[str]
    notes: list[str]
    next_shift: BriefShift | None = None
    prep: prep_suggestions.PrepPlan | None = None
    previous_shift: PreviousShift | None = None


class BriefPriceEvidence(BaseModel):
    business_date: date
    timezone: str
    record_count: int
    offset: int
    next_offset: int | None
    records: list[BriefPriceRise]


class BriefNotice(BaseModel):
    shift: BriefShift | None = None


def _member_shifts(tenant: UUID, member: UUID):
    return select(db.StaffShift).where(
        db.StaffShift.restaurant_id == tenant, db.StaffShift.member_id == member
    )


def _next_shift(
    session: DatabaseSession, tenant: UUID, member: UUID, now: datetime
) -> db.StaffShift | None:
    return session.scalar(
        _member_shifts(tenant, member)
        .where(db.StaffShift.starts_at > now)
        .order_by(db.StaffShift.starts_at, db.StaffShift.id)
        .limit(1)
    )


def _due(shift: db.StaffShift | None, now: datetime) -> bool:
    return shift is not None and now < shift.starts_at <= now + NOTICE_LEAD_TIME


def _previous_shift(
    session: DatabaseSession, tenant: UUID, member: UUID, now: datetime
) -> PreviousShift | None:
    shift = session.scalar(
        _member_shifts(tenant, member)
        .where(db.StaffShift.ends_at <= now)
        .order_by(db.StaffShift.ends_at.desc(), db.StaffShift.id)
        .limit(1)
    )
    if shift is None:
        return None
    warning, note = db.ServiceAlert, db.ServiceWideNote
    return PreviousShift(
        shift=BriefShift.model_validate(shift, from_attributes=True),
        warnings=[
            TableAlert.model_validate(row, from_attributes=True)
            for row in session.scalars(
                select(warning)
                .where(
                    warning.restaurant_id == tenant,
                    warning.detected_at >= shift.starts_at,
                    warning.detected_at < shift.ends_at,
                )
                .order_by(warning.detected_at.desc(), warning.id)
            )
        ],
        service_notes=[
            ServiceNote.model_validate(row, from_attributes=True)
            for row in session.scalars(
                select(note)
                .where(
                    note.restaurant_id == tenant,
                    note.detected_at >= shift.starts_at,
                    note.detected_at < shift.ends_at,
                )
                .order_by(note.detected_at.desc(), note.id)
            )
        ],
    )


@router.get("/brief/notice", response_model=BriefNotice)
def brief_notice(
    access: Annotated[Access, Depends(require("reports.read"))],
    session: DatabaseSession,
    response: Response,
) -> BriefNotice:
    """Return the signed-in member's shift when its brief is due in the app."""
    response.headers["Cache-Control"] = "no-store"
    tenant, member = access.member.restaurant_id, access.member.id
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    now = metrics._restaurant(session, tenant).now
    shift = _next_shift(session, tenant, member, now)
    if not _due(shift, now):
        return BriefNotice()
    return BriefNotice(shift=BriefShift.model_validate(shift, from_attributes=True))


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
    change, ingredient = db.IngredientCostChange, db.Ingredient
    query = (
        select(change, ingredient)
        .join(
            ingredient,
            (ingredient.id == change.ingredient_id)
            & (ingredient.restaurant_id == change.restaurant_id),
        )
        .where(
            change.restaurant_id == tenant,
            change.changed_at >= scope.starts_at,
            change.changed_at < scope.ends_at,
        )
    )
    query = price_rises.above_tolerance(query)
    count = session.scalar(select(func.count()).select_from(query.subquery()))
    records = [
        BriefPriceRise(
            source_id=event.id,
            ingredient_id=item.id,
            name=item.name,
            old_unit_cost=format(event.old_unit_cost, "f"),
            new_unit_cost=format(event.new_unit_cost, "f"),
            currency=item.currency,
            base_unit=item.base_unit,
            changed_at=event.changed_at,
        )
        for event, item in session.execute(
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


@router.get("/brief", response_model=ShiftBrief, summary="Read the pre-shift brief")
def read_brief(
    access: Annotated[Access, Depends(require("reports.read"))],
    session: DatabaseSession,
    response: Response,
) -> ShiftBrief:
    """Combine the last completed business day with the member's published shifts."""
    tenant, member = access.member.restaurant_id, access.member.id
    # Authorization can commit its own audit transaction. Start the report
    # snapshot afterwards so every source query sees the same committed state.
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    response.headers["Cache-Control"] = "no-store"
    context = metrics._restaurant(session, tenant)
    shift = _next_shift(session, tenant, member, context.now)
    previous = _previous_shift(session, tenant, member, context.now)
    prep = None
    if shift is not None:
        local_start = shift.starts_at.astimezone(ZoneInfo(context.timezone))
        day = (local_start - timedelta(hours=db.BUSINESS_DAY_ROLLOVER_HOURS)).date()
        prep = prep_suggestions.suggest(session, tenant, day, (0, 0, 0))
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
    change, ingredient = db.IngredientCostChange, db.Ingredient
    scope = sales.interpretation.period
    query = (
        select(change, ingredient)
        .join(
            ingredient,
            (
                (ingredient.id == change.ingredient_id)
                & (ingredient.restaurant_id == change.restaurant_id)
            ),
        )
        .where(
            change.restaurant_id == tenant,
            change.changed_at >= scope.starts_at,
            change.changed_at < scope.ends_at,
        )
    )
    query = price_rises.above_tolerance(query)
    count = session.scalar(select(func.count()).select_from(query.subquery()))
    prices = [
        BriefPriceRise(
            source_id=event.id,
            ingredient_id=item.id,
            name=item.name,
            old_unit_cost=format(event.old_unit_cost, "f"),
            new_unit_cost=format(event.new_unit_cost, "f"),
            currency=item.currency,
            base_unit=item.base_unit,
            changed_at=event.changed_at,
        )
        for event, item in session.execute(
            query.order_by(change.changed_at.desc(), change.id.desc()).limit(3)
        )
    ]
    missing = []
    if not prep or not prep.demand:
        missing.append("Demand forecast")
    if not prep or not any(
        getattr(row, part) is not None for row in prep.rows for part in prep_suggestions.START_HOURS
    ):
        missing.append("Preparation quantities")
    if previous is None:
        missing.append("Previous shift problems and actions")
    if shift is None:
        missing.append("Scheduled delivery before shift start")
    next_shift = BriefShift.model_validate(shift, from_attributes=True) if shift else None
    delivery = "pre_shift" if _due(shift, context.now) else "on_demand"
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
        delivery=delivery,
        sales=sales,
        sold_out=sold_out,
        still_sold_out=still_sold_out,
        price_rise_count=count,
        price_rises=prices,
        missing_inputs=missing,
        next_shift=next_shift,
        prep=prep,
        previous_shift=previous,
        notes=[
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
