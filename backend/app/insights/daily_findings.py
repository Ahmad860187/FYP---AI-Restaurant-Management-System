"""Completed-day sales findings and their order inputs (SCRUM-72)."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models as db
from app.errors import ApiError
from app.insights import metrics
from app.insights.sales_baseline import BASELINE_WEEKS, detect_hourly_sales
from app.schemas.common import Currency, UtcDatetime
from app.schemas.insights import Period, SalesBreakdownQuery

Status = Literal["unavailable", "insufficient_history", "normal", "unusual"]


class SalesSample(BaseModel):
    business_date: date
    net_sales: Decimal


class SalesFinding(BaseModel):
    hour: int
    observed: Decimal
    expected: Decimal
    difference: Decimal
    lower: Decimal
    upper: Decimal
    history: list[SalesSample]


class DailyFindings(BaseModel):
    business_date: date
    timezone: str
    currency: Currency
    status: Status
    missing_dates: list[date]
    findings: list[SalesFinding]


class SalesOrderSource(BaseModel):
    id: UUID
    business_date: date
    display_number: int
    placed_at: UtcDatetime
    gross_sales: Decimal
    discounts: Decimal
    net_sales: Decimal


class DailySalesEvidence(BaseModel):
    business_date: date
    hour: int
    timezone: str
    currency: Currency
    status: Status
    missing_dates: list[date]
    finding: SalesFinding | None
    record_count: int
    next_offset: int | None
    records: list[SalesOrderSource]


def _hourly(day: date) -> SalesBreakdownQuery:
    return SalesBreakdownQuery(metric="sales_breakdown", by="hour", period=Period(start_date=day))


def _check(
    session: Session,
    tenant: UUID,
    day: date,
    limit: int,
) -> tuple[DailyFindings, metrics.Scope, list[date]]:
    restaurant, _, scope = metrics.resolve_scope(session, tenant, _hourly(day))
    if day >= restaurant.today:
        raise ApiError(
            422, "business_day_incomplete", "Choose a completed restaurant business day."
        )
    if day.toordinal() <= BASELINE_WEEKS * 7:
        raise ApiError(422, "invalid_history_date", "The date must allow eight preceding weeks.")
    currency = Currency(
        session.scalar(select(db.Restaurant.menu_currency).where(db.Restaurant.id == tenant))
    )
    dates = [day - timedelta(weeks=week) for week in range(BASELINE_WEEKS, 0, -1)]
    current = metrics.run(session, tenant, _hourly(day))
    history = [metrics.run(session, tenant, _hourly(sample)) for sample in dates]
    result = detect_hourly_sales(
        current, history, today=restaurant.today, currency=currency, limit=limit
    )
    findings = [
        SalesFinding(
            hour=item.hour,
            observed=item.observed,
            expected=item.expected,
            difference=item.difference,
            lower=item.lower,
            upper=item.upper,
            history=[SalesSample(business_date=d, net_sales=amount) for d, amount in item.history],
        )
        for item in result.candidates
    ]
    status: Status = "normal"
    if result.unavailable_reason:
        status = "unavailable"
    elif result.missing:
        status = "insufficient_history"
    elif findings:
        status = "unusual"
    return (
        DailyFindings(
            business_date=day,
            timezone=scope.timezone,
            currency=currency,
            status=status,
            missing_dates=sorted({day for gap in result.missing for day in gap.dates}),
            findings=findings,
        ),
        scope,
        dates,
    )


def for_brief(session: Session, tenant: UUID, day: date) -> DailyFindings:
    return _check(session, tenant, day, limit=3)[0]


def evidence(
    session: Session,
    tenant: UUID,
    day: date,
    hour: int,
    offset: int,
    limit: int,
) -> DailySalesEvidence:
    result, scope, dates = _check(session, tenant, day, limit=24)
    matching = metrics.order_totals_query(replace(scope, start=dates[0]), None).subquery()
    period_filter = (
        matching.c.business_date.in_([*dates, day]),
        matching.c.currency == result.currency,
        matching.c.hour == hour,
    )
    count = session.scalar(select(func.count()).select_from(matching).where(*period_filter))
    sources = session.execute(
        select(matching)
        .where(*period_filter)
        .order_by(matching.c.business_date, matching.c.placed_at, matching.c.id)
        .offset(offset)
        .limit(limit)
    )
    return DailySalesEvidence(
        business_date=day,
        hour=hour,
        timezone=scope.timezone,
        currency=result.currency,
        status=result.status,
        missing_dates=result.missing_dates,
        finding=next((item for item in result.findings if item.hour == hour), None),
        record_count=count,
        next_offset=offset + limit if offset + limit < count else None,
        records=[
            SalesOrderSource(
                id=row.id,
                business_date=row.business_date,
                placed_at=row.placed_at,
                display_number=row.display_number,
                gross_sales=row.gross,
                discounts=row.discount,
                net_sales=row.gross - row.discount,
            )
            for row in sources
        ],
    )
