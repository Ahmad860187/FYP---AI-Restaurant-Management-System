"""Inspectable source records for the existing metric catalog (SCRUM-72)."""

from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app import models as db
from app.dependencies import DatabaseSession
from app.errors import ApiError, error_responses
from app.insights import metrics
from app.schemas.insights import MAX_EVIDENCE_DAYS, MetricQuery, MetricRow
from app.staff_auth import Access, require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}/insights",
    tags=["insights"],
    responses=error_responses(401, 403, 404, 422, 503),
)


class EvidenceRecord(BaseModel):
    id: UUID
    values: dict[str, Any]


class EvidencePage(BaseModel):
    timezone: str
    period_complete: bool = Field(
        default=False,
        description="The business-day window has ended at the server's recomputation time.",
    )
    metric: str
    status: Literal["ok", "unavailable"]
    unavailable_reason: str | None
    record_kind: str
    record_count: int
    offset: int
    next_offset: int | None
    rows: list[MetricRow]
    notes: list[str]
    records: list[EvidenceRecord]


def record_values(record: Any, kind: str) -> dict[str, Any]:
    """Expose only fields needed to reconcile figures, never guest/staff notes."""
    fields = {
        "order": ("business_date", "created_at", "channel", "currency", "display_number"),
        "order_item": (
            "order_id",
            "menu_item_id",
            "item_name",
            "quantity",
            "unit_price",
            "currency",
        ),
        "unavailability_period": ("menu_item_id", "reason", "started_at", "ended_at"),
    }[kind]
    return {
        field: format(value, "f") if isinstance(value, Decimal) else value
        for field in fields
        for value in [getattr(record, field)]
    }


@router.post("/evidence", response_model=EvidencePage)
def inspect_evidence(
    query: Annotated[MetricQuery, Body(discriminator="metric")],
    access: Annotated[Access, Depends(require("reports.read"))],
    session: DatabaseSession,
    response: Response,
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    menu_item_id: Annotated[UUID | None, Query()] = None,
    contributor: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
) -> EvidencePage:
    """Recompute a metric and page its actual contributing records, not caller IDs.

    Send the finding's evidence.recompute body to pin its business dates. Results
    reflect current records, not a historical snapshot; later pages can change if
    orders or availability change. reports.read plus CSRF/Origin are required.
    For a comparison, `contributor` is a returned row key (e.g. `channel:takeaway:USD`).
    It pages the source records of both periods, with their individual contribution amounts.
    """
    tenant = access.member.restaurant_id
    # Authorization may commit its audit transaction; start the report snapshot
    # afterwards, otherwise the first catalog read falls back to READ COMMITTED.
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    response.headers["Cache-Control"] = "no-store"
    restaurant, period, scope = metrics.resolve_scope(session, tenant, query)
    if (period.end - period.start).days >= MAX_EVIDENCE_DAYS:
        raise ApiError(
            422,
            "evidence_period_too_long",
            f"Evidence covers at most {MAX_EVIDENCE_DAYS} business days.",
        )
    metric = metrics.METRICS[query.metric]
    record_kind, _ = metric.source(query)
    change = None
    measured = None
    is_measured = query.metric == "operating_change"
    if query.metric == "sales_change":
        change = metrics.explain_change(session, scope, query, max_days=MAX_EVIDENCE_DAYS)
        outcome = change.outcome
    elif is_measured:
        outcome, measured = metrics.measured_change(session, scope, query)
    else:
        outcome = metric.compute(session, scope, query)
    ids = outcome.record_ids
    if contributor is not None:
        if change is None and not is_measured:
            message = "Contributor filtering is only for comparison metrics."
            raise ApiError(422, "evidence_contributor_filter", message)
        outcome.rows = [row for row in outcome.rows if row.key == contributor]
        if not outcome.rows:
            message = "That contributor is not a row of this result."
            raise ApiError(422, "evidence_contributor_unknown", message)
        if change is not None:
            ids = change.records(contributor)
    if menu_item_id is not None:
        if query.metric != "top_dishes":
            raise ApiError(422, "evidence_dish_filter", "Dish filtering is only for top dishes.")
        outcome.rows = [row for row in outcome.rows if row.key == str(menu_item_id)]
        matching = (
            set(
                session.scalars(
                    select(db.OrderItem.id).where(
                        db.OrderItem.restaurant_id == tenant,
                        db.OrderItem.menu_item_id == menu_item_id,
                        db.OrderItem.id.in_(ids),
                    )
                )
            )
            if outcome.rows
            else set()
        )
        ids = [item for item in ids if item in matching]
    timezone = ZoneInfo(scope.timezone)
    source = measured.evidence(contributor, timezone) if measured and outcome.rows else []
    if is_measured:
        ids = [record_id for record_id, _ in source]
    page_ids = [] if is_measured else ids[offset : offset + limit]
    model = {
        "order": db.Order,
        "order_item": db.OrderItem,
        "unavailability_period": db.MenuItemUnavailability,
    }.get(record_kind)
    records = (
        session.scalars(
            select(model).where(model.restaurant_id == tenant, model.id.in_(page_ids))
        ).all()
        if model is not None and page_ids
        else []
    )
    by_id = {record.id: record for record in records}
    gross_by_order = {}
    discount_by_order = {}
    if record_kind == "order" and page_ids:
        gross_by_order = dict(
            session.execute(
                select(
                    db.OrderItem.order_id, func.sum(db.OrderItem.unit_price * db.OrderItem.quantity)
                )
                .where(db.OrderItem.restaurant_id == tenant, db.OrderItem.order_id.in_(page_ids))
                .group_by(db.OrderItem.order_id)
            ).all()
        )
        discount_by_order = dict(
            session.execute(
                select(db.OrderDiscount.order_id, func.sum(db.OrderDiscount.amount))
                .where(
                    db.OrderDiscount.restaurant_id == tenant,
                    db.OrderDiscount.order_id.in_(page_ids),
                )
                .group_by(db.OrderDiscount.order_id)
            ).all()
        )
    entries = [
        EvidenceRecord(id=record_id, values=values)
        for record_id, values in source[offset : offset + limit]
    ]
    periods = {sale.id: sale.period for sale in change.sales} if change else {}
    parts = change.amounts(contributor) if change and contributor else {}
    names = (
        dict(
            session.execute(
                select(db.MenuItem.id, db.MenuItem.name).where(
                    db.MenuItem.restaurant_id == tenant,
                    db.MenuItem.id.in_([r.menu_item_id for r in records]),
                )
            ).all()
        )
        if record_kind == "unavailability_period"
        else {}
    )
    for record_id in page_ids:
        record = by_id.get(record_id)
        if record is None:
            continue
        values = record_values(record, record_kind)
        if record_kind == "order":
            local = record.created_at.astimezone(timezone)
            values["created_at"] = local.isoformat()
            if change is not None:
                values["period"] = periods[record_id]
                if contributor is not None:
                    values["contributor_amount"] = metrics.fixed(parts[record_id])
            if query.metric == "sales_breakdown":
                values["bucket_key"] = str(
                    local.hour if query.by == "hour" else record.business_date.isoweekday()
                )
            gross = gross_by_order.get(record_id, Decimal(0))
            discount = discount_by_order.get(record_id, Decimal(0))
            values.update(
                gross_sales=metrics.fixed(gross),
                discounts=metrics.fixed(discount),
                net_sales=metrics.fixed(gross - discount),
            )
        elif record_kind == "unavailability_period":
            start = max(record.started_at, scope.starts_at)
            end = min(record.ended_at or scope.now, scope.ends_at)
            values.update(
                dish_name=names[record.menu_item_id],
                counted_from=start.astimezone(timezone).isoformat(),
                counted_until=end.astimezone(timezone).isoformat(),
                counted_hours=format(metrics.hours(end - start), "f"),
                started_at=record.started_at.astimezone(timezone).isoformat(),
                ended_at=record.ended_at.astimezone(timezone).isoformat()
                if record.ended_at
                else None,
            )
        entries.append(EvidenceRecord(id=record_id, values=values))
    session.add(
        db.StaffAudit(
            restaurant_id=tenant,
            actor_id=access.user_id,
            action="reports.read",
            outcome="allowed",
            target=f"evidence:{query.metric}",
        )
    )
    session.commit()
    return EvidencePage(
        timezone=scope.timezone,
        period_complete=(outcome.counted or scope).ends_at <= scope.now,
        metric=query.metric,
        status="ok" if outcome.rows else "unavailable",
        unavailable_reason=(
            None if outcome.rows else outcome.unavailable_reason or metric.unavailable(query)
        ),
        record_kind=record_kind,
        record_count=len(ids),
        offset=offset,
        next_offset=offset + limit if offset + limit < len(ids) else None,
        rows=outcome.rows,
        notes=period.notes
        + period.defaults
        + outcome.notes
        + [
            f"Filters: {outcome.filters}.",
            f"Business dates {period.start} through {period.end}; {restaurant.timezone}.",
            "Current records, not a saved snapshot. Keep the same explicit dates when paging.",
        ],
        records=entries,
    )
