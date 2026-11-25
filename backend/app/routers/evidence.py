"""Inspectable source records for the existing metric catalog (SCRUM-72)."""

from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select

from app import models as db
from app.dependencies import DatabaseSession
from app.errors import error_responses
from app.insights import metrics
from app.schemas.insights import MetricQuery, MetricRow
from app.staff_auth import Access, require


def consistent_read(session: DatabaseSession) -> None:
    """Start before authorization reads so rows and totals share one snapshot."""
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})


router = APIRouter(
    prefix="/restaurants/{restaurant_id}/insights",
    tags=["insights"],
    responses=error_responses(401, 403, 404, 422, 503),
    dependencies=[Depends(consistent_read)],
)


class EvidenceRecord(BaseModel):
    id: UUID
    values: dict[str, Any]


class EvidencePage(BaseModel):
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
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> EvidencePage:
    """Recompute a metric and page its actual contributing records, not caller IDs.

    Send the finding's evidence.recompute body to pin its business dates. Results
    reflect current records, not a historical snapshot; later pages can change if
    orders or availability change. reports.read plus CSRF/Origin are required.
    """
    tenant = access.member.restaurant_id
    # Resolve the same period and timezone as the catalog without changing its
    # implementation (currently also being edited in PRs #50 and #52).
    restaurant = metrics._restaurant(session, tenant)
    period = metrics.periods.resolve(query.period, restaurant.today)
    starts_at, ends_at = session.execute(
        metrics._WINDOW,
        {"start": period.start, "end": period.end, "tz": restaurant.timezone},
    ).one()
    scope = metrics.Scope(
        tenant,
        restaurant.timezone,
        restaurant.now,
        period.start,
        period.end,
        starts_at,
        ends_at,
    )
    metric = metrics.METRICS[query.metric]
    outcome = metric.compute(session, scope, query)
    ids = outcome.record_ids
    page_ids = ids[offset : offset + limit]
    model = {
        "order": db.Order,
        "order_item": db.OrderItem,
        "unavailability_period": db.MenuItemUnavailability,
    }[metric.record_kind]
    records = (
        session.scalars(
            select(model).where(model.restaurant_id == tenant, model.id.in_(page_ids))
        ).all()
        if page_ids
        else []
    )
    by_id = {record.id: record for record in records}
    gross_by_order = {}
    discount_by_order = {}
    if metric.record_kind == "order" and page_ids:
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
    entries = []
    for record_id in page_ids:
        record = by_id.get(record_id)
        if record is None:
            continue
        values = record_values(record, metric.record_kind)
        if metric.record_kind == "order":
            gross = gross_by_order.get(record_id, Decimal(0))
            discount = discount_by_order.get(record_id, Decimal(0))
            values.update(
                gross_sales=metrics.fixed(gross),
                discounts=metrics.fixed(discount),
                net_sales=metrics.fixed(gross - discount),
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
        metric=query.metric,
        status="ok" if outcome.rows else "unavailable",
        unavailable_reason=None
        if outcome.rows
        else "No source records matched this period and filters.",
        record_kind=metric.record_kind,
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
