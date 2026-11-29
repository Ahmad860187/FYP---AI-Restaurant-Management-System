"""Daily sales findings, recorded contributors and order evidence (SCRUM-147)."""

import asyncio
import logging
from contextlib import suppress
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from time import monotonic
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Engine, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import models as db
from app.errors import ApiError
from app.insights import metrics
from app.insights.sales_baseline import BASELINE_WEEKS, detect_hourly_sales
from app.schemas.common import Currency, UtcDatetime
from app.schemas.insights import Period, SalesBreakdownQuery, SalesChangeQuery

Status = Literal["unavailable", "insufficient_history", "normal", "unusual"]
DEFAULT_LIMIT = 3
CHECK_INTERVAL_SECONDS = 60
HISTORY_RETRY_SECONDS = 20 * 60
PUBLISH_LOCK_NAMESPACE = 1470033
logger = logging.getLogger(__name__)


class SalesSample(BaseModel):
    business_date: date
    net_sales: Decimal


class SalesCause(BaseModel):
    comparison_date: date
    contributor_key: str
    label: str
    change: Decimal


class SalesFinding(BaseModel):
    hour: int
    observed: Decimal
    expected: Decimal
    difference: Decimal
    lower: Decimal
    upper: Decimal
    history: list[SalesSample]
    cause: SalesCause | None = None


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
    cause_amount: Decimal | None = None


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


def _attribute(
    session: Session, scope: metrics.Scope, currency: Currency, finding: SalesFinding
) -> dict[UUID, Decimal]:
    """Explain the same hour using the actual sample nearest the median, newest on ties."""
    comparison = min(
        reversed(finding.history), key=lambda sample: abs(sample.net_sales - finding.expected)
    )
    paired_change = finding.observed - comparison.net_sales
    if paired_change * finding.difference <= 0:
        return {}
    query = SalesChangeQuery(
        metric="sales_change",
        period=Period(start_date=scope.start),
        compare_to=Period(start_date=comparison.business_date),
        limit=1,
    )
    attribution = metrics.explain_change(session, scope, query, hour_of_day=finding.hour)
    causes = []
    for row in attribution.outcome.rows:
        if row.key.startswith("total:") or not row.key.endswith(f":{currency.value}"):
            continue
        value = next((measure.value for measure in row.measures if measure.name == "change"), None)
        if value is None:
            continue
        amount = Decimal(value)
        if amount * paired_change > 0:
            causes.append(
                SalesCause(
                    comparison_date=comparison.business_date,
                    contributor_key=row.key,
                    label=row.label,
                    change=amount,
                )
            )
    finding.cause = max(causes, key=lambda cause: abs(cause.change), default=None)
    return attribution.amounts(finding.cause.contributor_key) if finding.cause else {}


def _report(session: Session, tenant: UUID, day: date, limit: int) -> DailyFindings:
    result, scope, _ = _check(session, tenant, day, limit)
    for finding in result.findings:
        _attribute(session, scope, result.currency, finding)
    return result


def for_brief(session: Session, tenant: UUID, day: date) -> DailyFindings:
    try:
        # Keep an optional report's SQL errors from aborting the brief's transaction.
        with session.begin_nested():
            saved = session.get(db.PublishedDailyFindings, (tenant, day))
            if saved is not None:
                return DailyFindings.model_validate(saved.report)
            return _report(session, tenant, day, DEFAULT_LIMIT)
    except (ApiError, SQLAlchemyError, ValueError) as error:
        logger.warning(
            "Daily findings unavailable for %s on %s (%s)", tenant, day, type(error).__name__
        )
    timezone, currency = session.execute(
        select(db.Restaurant.timezone, db.Restaurant.menu_currency).where(
            db.Restaurant.id == tenant
        )
    ).one()
    return DailyFindings(
        business_date=day,
        timezone=timezone,
        currency=Currency(currency),
        status="unavailable",
        missing_dates=[],
        findings=[],
    )


def publish_due(
    engine: Engine,
    *,
    limit: int = DEFAULT_LIMIT,
    retry_after: dict[UUID, tuple[date, float]] | None = None,
) -> None:
    """Publish the latest completed business day once for each restaurant."""
    with Session(engine) as session:
        tenants = list(session.scalars(select(db.Restaurant.id)))
    if retry_after is None:
        retry_after = {}
    for tenant in retry_after.keys() - set(tenants):
        del retry_after[tenant]
    snapshot = engine.execution_options(isolation_level="REPEATABLE READ")
    for tenant in tenants:
        try:
            with Session(snapshot) as session, session.begin():
                # Skip this restaurant if another worker is already publishing for it.
                if not session.scalar(
                    select(
                        func.pg_try_advisory_xact_lock(
                            PUBLISH_LOCK_NAMESPACE, func.hashtext(str(tenant))
                        )
                    )
                ):
                    continue
                day = metrics._restaurant(session, tenant).today - timedelta(days=1)
                pending = retry_after.get(tenant)
                if pending and pending[0] == day and monotonic() < pending[1]:
                    continue
                if session.get(db.PublishedDailyFindings, (tenant, day)) is not None:
                    retry_after.pop(tenant, None)
                    continue
                report = _report(session, tenant, day, limit)
                if report.status == "insufficient_history":
                    retry_after[tenant] = (day, monotonic() + HISTORY_RETRY_SECONDS)
                    continue
                session.execute(
                    insert(db.PublishedDailyFindings)
                    .values(
                        restaurant_id=tenant,
                        business_date=day,
                        report=report.model_dump(mode="json"),
                    )
                    .on_conflict_do_nothing(index_elements=["restaurant_id", "business_date"])
                )
            retry_after.pop(tenant, None)
        except Exception:
            logger.exception("Daily findings could not publish for %s", tenant)


async def run_scheduler(engine: Engine, stop: asyncio.Event) -> None:
    retry_after: dict[UUID, tuple[date, float]] = {}
    while not stop.is_set():
        try:
            await asyncio.to_thread(publish_due, engine, retry_after=retry_after)
        except Exception:
            logger.exception("Daily findings scheduler failed; it will retry")
        with suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=CHECK_INTERVAL_SECONDS)


def evidence(
    session: Session,
    tenant: UUID,
    day: date,
    hour: int,
    offset: int,
    limit: int,
) -> DailySalesEvidence:
    result, scope, dates = _check(session, tenant, day, limit=24)
    finding = next((item for item in result.findings if item.hour == hour), None)
    amounts = _attribute(session, scope, result.currency, finding) if finding else {}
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
        finding=finding,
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
                cause_amount=amounts.get(row.id),
            )
            for row in sources
        ],
    )
