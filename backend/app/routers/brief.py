"""Pre-shift brief and its in-app notice (SCRUM-68)."""

from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models as db
from app.dependencies import DatabaseSession
from app.errors import ApiError, error_responses
from app.insights import daily_findings, metrics, prep_suggestions, price_rises
from app.invoices import price_source
from app.permissions import BRIEF_READ
from app.recipes import dishes_using_ingredients
from app.schemas.alerts import ServiceNote, TableAlert
from app.schemas.common import UtcDatetime
from app.schemas.insights import MetricResult, Period, SalesSummaryQuery, SoldOutTimeQuery
from app.schemas.invoices import InvoicePriceSource
from app.staff_auth import Access, AuditEngine, CurrentIdentity, audit, require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}/insights",
    tags=["insights"],
    responses=error_responses(401, 403, 404, 422, 503),
)
NOTICE_LEAD_TIME = timedelta(hours=1)


class BriefDish(BaseModel):
    menu_item_id: UUID
    name: str


class BriefPriceRise(BaseModel):
    source_id: int
    ingredient_id: UUID
    name: str
    old_unit_cost: str
    new_unit_cost: str
    currency: str
    base_unit: str
    changed_at: UtcDatetime
    rise_percent: str | None = Field(
        description="Rounded up to 0.01, as in `…/insights/price-rises`. Null from a zero cost."
    )
    dishes: list[BriefDish] = Field(
        description="Dishes whose recipe uses the ingredient now, directly or in a sub-recipe."
    )
    invoice: InvoicePriceSource | None = Field(
        default=None, exclude_if=lambda source: source is None
    )


class BriefShift(BaseModel):
    id: UUID
    starts_at: UtcDatetime
    ends_at: UtcDatetime


class BriefTableAlert(TableAlert):
    order: prep_suggestions.ForecastOrderSource
    order_item_id: UUID | None
    incident_id: UUID | None = None


class BriefServiceNote(ServiceNote):
    id: UUID


class PreviousShift(BaseModel):
    shift: BriefShift
    warnings: list[BriefTableAlert]
    service_notes: list[BriefServiceNote]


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
    price_rises_since: UtcDatetime = Field(
        description="Start of the price window based on the previous restaurant service."
    )
    can_open_sales_records: bool = Field(
        description="Whether this member may open the sales and sold-out records behind the "
        "brief (`POST …/insights/evidence`, `reports.read`). Price, demand and prep evidence "
        "need only `brief.read`."
    )
    price_rises_until: UtcDatetime = Field(
        description="When the brief was read, the exclusive end of its price window."
    )
    price_evidence_brief_id: UUID = Field(description="Reference for this brief's price window.")
    missing_inputs: list[str]
    still_sold_out: list[str]
    notes: list[str]
    next_shift: BriefShift | None = None
    prep: prep_suggestions.PrepPlan | None = None
    previous_shift: PreviousShift | None = None
    daily_findings: daily_findings.DailyFindings


class BriefPriceEvidence(BaseModel):
    business_date: date
    timezone: str
    starts_at: UtcDatetime = Field(description="`since`, or the start of `business_date`.")
    ends_at: UtcDatetime = Field(description="`until`, or now: the window's exclusive end.")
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


def _first_shift(
    session: DatabaseSession,
    tenant: UUID,
    member: UUID,
    now: datetime,
    *,
    include_active: bool = False,
) -> db.StaffShift | None:
    boundary = db.StaffShift.ends_at if include_active else db.StaffShift.starts_at
    return session.scalar(
        _member_shifts(tenant, member)
        .where(boundary > now)
        .order_by(db.StaffShift.starts_at, db.StaffShift.id)
        .limit(1)
    )


def _due(shift: db.StaffShift | None, now: datetime) -> bool:
    return shift is not None and now < shift.starts_at <= now + NOTICE_LEAD_TIME


PRICE_WINDOW_DAYS = 31
SHIFT_BRIEF_AUDIT_TARGET = "shift_brief"
PRICE_EVIDENCE_AUDIT_TARGET = "evidence:brief_prices"


def _shift_cutoff(shift: db.StaffShift | None, now: datetime) -> datetime:
    return min(shift.starts_at, now) if shift is not None else now


def _price_window_detail(business_date: date, start: datetime, end: datetime) -> str:
    return f"{business_date}/{start.astimezone(UTC).isoformat()}/{end.astimezone(UTC).isoformat()}"


def _previous_service(session: DatabaseSession, tenant: UUID, before: datetime) -> datetime | None:
    """Start of the restaurant's last published shift, anyone's, that ended by ``before``."""
    return session.scalar(
        select(db.StaffShift.starts_at)
        .where(db.StaffShift.restaurant_id == tenant, db.StaffShift.ends_at <= before)
        .order_by(db.StaffShift.ends_at.desc(), db.StaffShift.id)
        .limit(1)
    )


def _price_window_start(
    yesterday: datetime, previous_shift: datetime | None, timezone: str, until: datetime
) -> datetime:
    """Start of the brief's price window (SCRUM-88): yesterday's start, or the start of
    the business day of the restaurant's previous service if that is earlier, at most
    PRICE_WINDOW_DAYS before ``until``."""
    start = yesterday
    if previous_shift is not None:
        zone = ZoneInfo(timezone)
        local = previous_shift.astimezone(zone) - timedelta(hours=db.BUSINESS_DAY_ROLLOVER_HOURS)
        shift_day = datetime.combine(
            local.date(), time(db.BUSINESS_DAY_ROLLOVER_HOURS), zone
        ).astimezone(UTC)
        start = min(start, shift_day)
    return max(start, until - timedelta(days=PRICE_WINDOW_DAYS))


def _previous_shift(
    session: DatabaseSession, tenant: UUID, member: UUID, before: datetime
) -> PreviousShift | None:
    shift = session.scalar(
        _member_shifts(tenant, member)
        .where(db.StaffShift.ends_at <= before)
        .order_by(db.StaffShift.ends_at.desc(), db.StaffShift.id)
        .limit(1)
    )
    if shift is None:
        return None
    warning, note, line, order = db.ServiceAlert, db.ServiceWideNote, db.OrderItem, db.Order
    incident = db.TableServiceIncident
    return PreviousShift(
        shift=BriefShift.model_validate(shift, from_attributes=True),
        warnings=[
            BriefTableAlert(
                **TableAlert.model_validate(row, from_attributes=True).model_dump(),
                order_item_id=row.order_item_id,
                incident_id=row.incident_id,
                order=prep_suggestions.ForecastOrderSource(
                    id=source.id,
                    business_date=source.business_date,
                    display_number=source.display_number,
                    placed_at=source.created_at,
                    channel=source.channel,
                ),
            )
            for row, source in session.execute(
                select(warning, order)
                .outerjoin(
                    line,
                    (line.restaurant_id == warning.restaurant_id)
                    & (line.id == warning.order_item_id),
                )
                .outerjoin(
                    incident,
                    (incident.restaurant_id == warning.restaurant_id)
                    & (incident.id == warning.incident_id),
                )
                .join(
                    order,
                    (order.restaurant_id == warning.restaurant_id)
                    & (order.id == func.coalesce(line.order_id, incident.order_id)),
                )
                .where(
                    warning.restaurant_id == tenant,
                    warning.detected_at >= shift.starts_at,
                    warning.detected_at < shift.ends_at,
                )
                .order_by(warning.detected_at.desc(), warning.id)
            )
        ],
        service_notes=[
            BriefServiceNote.model_validate(row, from_attributes=True)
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
    access: Annotated[Access, Depends(require(BRIEF_READ))],
    session: DatabaseSession,
    response: Response,
) -> BriefNotice:
    """Return the signed-in member's shift when its brief is due in the app."""
    response.headers["Cache-Control"] = "no-store"
    tenant, member = access.member.restaurant_id, access.member.id
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    now = metrics._restaurant(session, tenant).now
    shift = _first_shift(session, tenant, member, now)
    if not _due(shift, now):
        return BriefNotice()
    return BriefNotice(shift=BriefShift.model_validate(shift, from_attributes=True))


def _price_records(session: Session, tenant: UUID, rows: Iterable[Any]) -> list[BriefPriceRise]:
    """Brief records for ``evidence_query`` rows, each with its rise and the dishes it hits.

    The rise and the dishes follow `…/insights/price-rises` (SCRUM-88), so the two agree.
    """
    rows = list(rows)
    dishes = dishes_using_ingredients(session, tenant, {item.id for _, item, _, _ in rows})
    return [_price_record(*row, dishes[row[1].id]) for row in rows]


def _price_record(
    event: db.IngredientCostChange,
    item: db.Ingredient,
    invoice: db.SupplierInvoice | None,
    line: db.SupplierInvoiceLine | None,
    dishes: list[db.Recipe],
) -> BriefPriceRise:
    rise = price_rises.rise_percent(event.old_unit_cost, event.new_unit_cost)
    return BriefPriceRise(
        source_id=event.id,
        ingredient_id=item.id,
        name=item.name,
        old_unit_cost=format(event.old_unit_cost, "f"),
        new_unit_cost=format(event.new_unit_cost, "f"),
        currency=item.currency,
        base_unit=item.base_unit,
        changed_at=event.changed_at,
        rise_percent=None if rise is None else format(rise, "f"),
        dishes=[BriefDish(menu_item_id=dish.menu_item_id, name=dish.name) for dish in dishes],
        invoice=price_source(invoice, line),
    )


def _brief_price_window(
    session: DatabaseSession, access: Access, now: datetime, timezone: str
) -> datetime:
    """The start of the price window the member's brief shows right now."""
    tenant = access.member.restaurant_id
    shift = _first_shift(session, tenant, access.member.id, now, include_active=True)
    cutoff = _shift_cutoff(shift, now)
    _, _, yesterday = metrics.resolve_scope(
        session,
        tenant,
        SalesSummaryQuery(metric="sales_summary", period=Period(preset="yesterday")),
    )
    return _price_window_start(
        yesterday.starts_at, _previous_service(session, tenant, cutoff), timezone, now
    )


@router.get("/brief/price-evidence", response_model=BriefPriceEvidence)
def price_evidence(
    business_date: date,
    access: Annotated[Access, Depends(require(BRIEF_READ))],
    identity: CurrentIdentity,
    engine: AuditEngine,
    session: DatabaseSession,
    response: Response,
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    until: Annotated[
        datetime | None,
        Query(description="The brief's `price_rises_until`, so both cover the same window."),
    ] = None,
    since: Annotated[
        datetime | None,
        Query(description="The brief's `price_rises_since`; defaults to `business_date`'s start."),
    ] = None,
    brief_id: Annotated[
        UUID | None, Query(description="The brief's `price_evidence_brief_id`.")
    ] = None,
) -> BriefPriceEvidence:
    """Page cost rises in the current brief or the exact window of an opened brief.

    A brief reference preserves its bounds across requests in the same staff session.
    Historical ranges outside the brief require `reports.read`.
    """
    tenant = access.member.restaurant_id
    signed_in_at = identity.session.created_at
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    response.headers["Cache-Control"] = "no-store"
    restaurant, _, scope = metrics.resolve_scope(
        session,
        tenant,
        SalesSummaryQuery(metric="sales_summary", period=Period(start_date=business_date)),
    )
    change = db.IngredientCostChange
    start = scope.starts_at if since is None else since
    if start.tzinfo is None or (until is not None and until.tzinfo is None):
        raise ApiError(422, "validation_error", "`since` and `until` need a timezone.")
    until = restaurant.now if until is None else min(until, restaurant.now)
    if until < start:
        raise ApiError(422, "validation_error", "`since` and `until` need a timezone, in order.")
    if until - start > timedelta(days=PRICE_WINDOW_DAYS):
        raise ApiError(422, "validation_error", "The price window covers at most 31 days.")
    if "reports.read" not in access.permissions:
        if brief_id is None:
            allowed = start >= _brief_price_window(session, access, restaurant.now, scope.timezone)
        else:
            # The successful brief audit already records the actor and exact window shown.
            event = db.StaffAudit
            allowed = (
                session.scalar(
                    select(event.id).where(
                        event.id == brief_id,
                        event.restaurant_id == tenant,
                        event.actor_id == access.user_id,
                        event.action == BRIEF_READ,
                        event.outcome == "allowed",
                        event.target == SHIFT_BRIEF_AUDIT_TARGET,
                        event.detail == _price_window_detail(business_date, start, until),
                        event.created_at >= signed_in_at,
                    )
                )
                is not None
            )
        if not allowed:
            session.rollback()
            audit(
                engine,
                tenant,
                access.user_id,
                "reports.read",
                "denied",
                target=PRICE_EVIDENCE_AUDIT_TARGET,
            )
            raise ApiError(
                403, "permission_denied", "This price window is unavailable without reports access."
            )
    query = price_rises.evidence_query(tenant, start, until)
    count = session.scalar(select(func.count()).select_from(query.subquery()))
    records = _price_records(
        session,
        tenant,
        session.execute(
            query.order_by(change.changed_at.desc(), change.id.desc()).offset(offset).limit(limit)
        ),
    )
    session.add(
        db.StaffAudit(
            restaurant_id=tenant,
            actor_id=access.user_id,
            action=BRIEF_READ,
            outcome="allowed",
            target=PRICE_EVIDENCE_AUDIT_TARGET,
        )
    )
    session.commit()
    return BriefPriceEvidence(
        business_date=business_date,
        timezone=scope.timezone,
        starts_at=start,
        ends_at=until,
        record_count=count,
        offset=offset,
        next_offset=offset + limit if offset + limit < count else None,
        records=records,
    )


@router.get("/daily-findings", response_model=daily_findings.DailyFindings)
def read_daily_findings(
    access: Annotated[Access, Depends(require("reports.read"))],
    session: DatabaseSession,
    response: Response,
) -> daily_findings.DailyFindings:
    """Read the same completed business-day report used by the pre-shift brief."""
    tenant = access.member.restaurant_id
    response.headers["Cache-Control"] = "no-store"
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    today = metrics._restaurant(session, tenant).today
    result = daily_findings.for_brief(session, tenant, today - timedelta(days=1))
    session.add(
        db.StaffAudit(
            restaurant_id=tenant,
            actor_id=access.user_id,
            action="reports.read",
            outcome="allowed",
            target="daily_findings",
        )
    )
    session.commit()
    return result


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


@router.get("/brief", response_model=ShiftBrief, summary="Read the pre-shift brief")
def read_brief(
    access: Annotated[Access, Depends(require(BRIEF_READ))],
    session: DatabaseSession,
    response: Response,
    shift_id: Annotated[
        UUID | None, Query(description="An active or upcoming published shift for this member.")
    ] = None,
) -> ShiftBrief:
    """Combine the last completed business day with the member's published shifts."""
    tenant, member = access.member.restaurant_id, access.member.id
    # Authorization can commit its own audit transaction. Start the report
    # snapshot afterwards so every source query sees the same committed state.
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    response.headers["Cache-Control"] = "no-store"
    context = metrics._restaurant(session, tenant)
    if shift_id is None:
        shift = _first_shift(session, tenant, member, context.now, include_active=True)
    else:
        shift = session.scalar(
            _member_shifts(tenant, member).where(
                db.StaffShift.id == shift_id, db.StaffShift.ends_at > context.now
            )
        )
        if shift is None:
            raise ApiError(404, "shift_not_found", "This scheduled shift is unavailable.")
    previous_cutoff = _shift_cutoff(shift, context.now)
    previous = _previous_shift(session, tenant, member, previous_cutoff)
    prep = None
    if shift is not None:
        local_start = shift.starts_at.astimezone(ZoneInfo(context.timezone))
        day = (local_start - timedelta(hours=db.BUSINESS_DAY_ROLLOVER_HOURS)).date()
        # A shift can still be active after its business day has ended.
        prep = prep_suggestions.suggest(
            session, tenant, day, (0, 0, 0), as_of=min(day, context.today)
        )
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
    # Rises since the earlier of yesterday's start and the start of the business day of
    # the restaurant's previous service (anyone's shift, so a chef on a first shift is
    # covered too), up to now: one confirmed before this shift, even earlier today or
    # before days without a shift, is in this brief (SCRUM-88 AC1 "appears in the next
    # brief"). At most PRICE_WINDOW_DAYS back.
    prices_until = context.now
    prices_since = _price_window_start(
        scope.starts_at,
        _previous_service(session, tenant, previous_cutoff),
        context.timezone,
        prices_until,
    )
    query = price_rises.evidence_query(tenant, prices_since, prices_until)
    count = session.scalar(select(func.count()).select_from(query.subquery()))
    prices = _price_records(
        session,
        tenant,
        session.execute(query.order_by(change.changed_at.desc(), change.id.desc()).limit(3)),
    )
    hourly_findings = daily_findings.for_brief(session, tenant, scope.start_date)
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
    brief_id = uuid4()
    session.add(
        db.StaffAudit(
            id=brief_id,
            restaurant_id=tenant,
            actor_id=access.user_id,
            action=BRIEF_READ,
            outcome="allowed",
            target=SHIFT_BRIEF_AUDIT_TARGET,
            detail=_price_window_detail(scope.start_date, prices_since, prices_until),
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
        price_rises_since=prices_since,
        price_rises_until=prices_until,
        price_evidence_brief_id=brief_id,
        can_open_sales_records="reports.read" in access.permissions,
        daily_findings=hourly_findings,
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


def _audit_prep_evidence(
    session: DatabaseSession, access: Access, permission: str, target: str
) -> None:
    session.add(
        db.StaffAudit(
            restaurant_id=access.member.restaurant_id,
            actor_id=access.user_id,
            action=permission,
            outcome="allowed",
            target=target,
        )
    )
    session.commit()


@router.get("/brief/demand-evidence", response_model=prep_suggestions.DemandEvidence)
def brief_demand_evidence(
    business_date: date,
    part: prep_suggestions.Part,
    as_of: date,
    access: Annotated[Access, Depends(require(BRIEF_READ))],
    session: DatabaseSession,
    response: Response,
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> prep_suggestions.DemandEvidence:
    """Page the matching-weekday orders used in one brief forecast estimate."""
    response.headers["Cache-Control"] = "no-store"
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    result = prep_suggestions.demand_evidence(
        session, access.member.restaurant_id, business_date, part, as_of, offset, limit
    )
    _audit_prep_evidence(session, access, BRIEF_READ, "evidence:brief_demand")
    return result


@router.get("/brief/prep-evidence", response_model=prep_suggestions.PrepEvidence)
def brief_prep_evidence(
    business_date: date,
    item_id: UUID,
    part: prep_suggestions.Part,
    as_of: date,
    access: Annotated[Access, Depends(require(BRIEF_READ))],
    session: DatabaseSession,
    response: Response,
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> prep_suggestions.PrepEvidence:
    """Read the order quantities and stockouts for a brief's zero-booking estimate."""
    return _prep_evidence(
        business_date,
        item_id,
        part,
        0,
        access,
        session,
        response,
        offset,
        limit,
        as_of,
        permission=BRIEF_READ,
        target="evidence:brief_prep",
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
    return _prep_evidence(
        business_date,
        item_id,
        part,
        bookings,
        access,
        session,
        response,
        offset,
        limit,
        as_of,
        permission="kitchen.read",
        target="evidence:prep_suggestions",
    )


def _prep_evidence(
    business_date: date,
    item_id: UUID,
    part: prep_suggestions.Part,
    bookings: int,
    access: Access,
    session: DatabaseSession,
    response: Response,
    offset: int,
    limit: int,
    as_of: date | None,
    *,
    permission: str,
    target: str,
) -> prep_suggestions.PrepEvidence:
    response.headers["Cache-Control"] = "no-store"
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    tenant = access.member.restaurant_id
    result = prep_suggestions.evidence(
        session, tenant, business_date, item_id, part, bookings, offset, limit, as_of
    )
    _audit_prep_evidence(session, access, permission, target)
    return result
