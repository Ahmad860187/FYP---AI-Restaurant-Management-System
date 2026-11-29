"""Prep quantities using comparable weekdays and table bookings."""

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
from math import ceil
from statistics import median
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy import case, extract, func, or_, select
from sqlalchemy.orm import Session

from app import models as db
from app import ordering, recipes
from app.errors import ApiError
from app.insights import metrics
from app.schemas.common import UtcDatetime

Part = Literal["morning", "lunch", "evening"]
START_HOURS: dict[Part, int] = {
    "morning": db.BUSINESS_DAY_ROLLOVER_HOURS,
    "lunch": 12,
    "evening": 17,
}
LOOKBACK_WEEKS = 8
MIN_SAMPLE_DAYS = 3


class PrepBasis(BaseModel):
    dates: list[date]
    sold_out_dates: list[date]
    typical_quantity: int | None = None
    bookings_raised_quantity: bool = False
    bookings_ignored: bool = False


class PrepSuggestion(BaseModel):
    item_id: UUID
    item: str
    morning: int | None
    lunch: int | None
    evening: int | None
    waste_per_extra_portion: Decimal | None
    sales_per_missing_portion: Decimal | None
    basis: dict[Part, PrepBasis]


class DaypartDemand(BaseModel):
    expected_orders: int
    orders_by_date: dict[date, int]


class PrepPlan(BaseModel):
    business_date: date
    today: date
    timezone: str
    currency: str
    sample_days: int
    minimum_sample_days: int
    rows: list[PrepSuggestion]
    demand: dict[Part, DaypartDemand] = Field(default_factory=dict)


class ForecastOrderSource(BaseModel):
    id: UUID
    business_date: date
    display_number: int
    placed_at: UtcDatetime
    channel: str


class PrepOrderSource(ForecastOrderSource):
    dish_quantity: int


class DemandEvidence(BaseModel):
    business_date: date
    timezone: str
    minimum_sample_days: int
    sample_days: int
    estimate: DaypartDemand | None
    record_count: int
    next_offset: int | None
    records: list[ForecastOrderSource]


class PrepStockoutSource(BaseModel):
    id: UUID
    business_date: date
    starts_at: UtcDatetime
    ends_at: UtcDatetime | None


class PrepEvidence(BaseModel):
    business_date: date
    timezone: str
    item: str
    part: Part
    bookings: int
    quantity: int | None
    minimum_sample_days: int
    basis: PrepBasis
    stockouts: list[PrepStockoutSource]
    record_count: int
    next_offset: int | None
    records: list[PrepOrderSource]


def _comparable_days(requested: date, today: date) -> list[date]:
    last_completed = today - timedelta(days=1)
    latest = last_completed - timedelta(days=(last_completed.weekday() - requested.weekday()) % 7)
    return [latest - timedelta(weeks=index) for index in range(LOOKBACK_WEEKS)]


def _quantities(
    takeaways: list[int], dine_in: list[int], dine_in_orders: int, bookings: int
) -> tuple[int, int]:
    totals = [Fraction(take + dine) for take, dine in zip(takeaways, dine_in, strict=True)]
    baseline = ceil(median(totals))
    if not dine_in_orders:
        return baseline, baseline
    booked = Fraction(bookings * sum(dine_in), dine_in_orders)
    return baseline, max(baseline, ceil(booked + median(map(Fraction, takeaways))))


def daypart_windows(day: date, zone: ZoneInfo) -> dict[Part, tuple[datetime, datetime]]:
    """Return the restaurant-local windows in a business day."""
    starts = [datetime.combine(day, time(hour), zone) for hour in START_HOURS.values()]
    ends = [*starts[1:], starts[0] + timedelta(days=1)]
    return dict(zip(START_HOURS, zip(starts, ends, strict=True), strict=True))


def _sold_out_days(
    session: Session, tenant: UUID, days: list[date], timezone: str
) -> dict[tuple[UUID, Part], set[date]]:
    zone = ZoneInfo(timezone)
    intervals = []
    for day in days:
        intervals.extend(
            (day, part, start, end) for part, (start, end) in daypart_windows(day, zone).items()
        )
    rollover = time(db.BUSINESS_DAY_ROLLOVER_HOURS)
    window_start = datetime.combine(min(days), rollover, zone)
    window_end = datetime.combine(max(days) + timedelta(days=1), rollover, zone)
    stockout = db.MenuItemUnavailability
    result: dict[tuple[UUID, Part], set[date]] = defaultdict(set)
    for item, begins, ends in session.execute(
        select(stockout.menu_item_id, stockout.started_at, stockout.ended_at).where(
            stockout.restaurant_id == tenant,
            stockout.reason == "sold_out",
            stockout.started_at < window_end,
            or_(stockout.ended_at.is_(None), stockout.ended_at > window_start),
        )
    ):
        for date_, part, part_start, part_end in intervals:
            if begins < part_end and (ends is None or begins < ends and ends > part_start):
                result[item, part].add(date_)
    return result


def _comparable_orders(restaurant_id: UUID, days: list[date], timezone: str):
    order = db.Order
    local_hour = extract("hour", func.timezone(timezone, order.created_at))
    daypart = case(
        (local_hour.between(4, 11), "morning"),
        (local_hour.between(12, 16), "lunch"),
        else_="evening",
    ).label("daypart")
    return (
        select(
            order.id,
            order.restaurant_id,
            order.business_date,
            order.channel,
            daypart,
            order.display_number,
            order.created_at,
        )
        .where(order.restaurant_id == restaurant_id, order.business_date.in_(days))
        .cte("comparable_orders")
    )


def _order_history(session: Session, orders):
    """Count all orders by comparable date, daypart, and service channel."""
    daily, part, channel = orders.c.business_date, orders.c.daypart, orders.c.channel
    counts = defaultdict(int)
    dine_in = {}
    sample = defaultdict(set)
    for day, period, service, count in session.execute(
        select(daily, part, channel, func.count()).group_by(daily, part, channel)
    ):
        sample[period].add(day)
        counts[day, period] += count
        if service == "dine_in":
            dine_in[day, period] = count
    return sample, counts, dine_in


def _demand(sample, counts) -> tuple[list[date], dict[Part, DaypartDemand]]:
    dates = sorted(set().union(*sample.values()), reverse=True)
    estimates = {}
    if len(dates) >= MIN_SAMPLE_DAYS:
        for part in sample:
            history = {day: counts[day, part] for day in dates}
            estimates[part] = DaypartDemand(
                expected_orders=ceil(median(history.values())), orders_by_date=history
            )
    return dates, estimates


def _plan_day(today: date, business_date: date, as_of: date | None) -> date:
    plan_day = as_of or today
    if plan_day > today or plan_day.toordinal() <= (LOOKBACK_WEEKS + 1) * 7:
        raise ApiError(422, "invalid_prep_reference_date", "Choose a supported plan date.")
    if business_date < plan_day:
        raise ApiError(422, "prep_date_in_past", "Choose today or a future business date.")
    return plan_day


def suggest(
    session: Session,
    restaurant_id: UUID,
    business_date: date,
    bookings: tuple[int, int, int],
    *,
    as_of: date | None = None,
) -> PrepPlan:
    context = metrics._restaurant(session, restaurant_id)
    plan_day = _plan_day(context.today, business_date, as_of)
    days = _comparable_days(business_date, plan_day)
    line = db.OrderItem
    orders = _comparable_orders(restaurant_id, days, context.timezone)
    daily = orders.c.business_date
    part = orders.c.daypart
    channel = orders.c.channel
    sample, order_counts, dine_in_orders = _order_history(session, orders)

    quantities = {
        (item_id, day, period, service): count
        for item_id, day, period, service, count in session.execute(
            select(line.menu_item_id, daily, part, channel, func.sum(line.quantity))
            .join_from(
                orders,
                line,
                (line.restaurant_id == orders.c.restaurant_id) & (line.order_id == orders.c.id),
            )
            .group_by(line.menu_item_id, daily, part, channel)
        )
    }

    items = session.execute(
        select(db.MenuItem.id, db.MenuItem.name)
        .where(db.MenuItem.restaurant_id == restaurant_id)
        .order_by(db.MenuItem.name, db.MenuItem.id)
    ).all()
    restaurant = ordering._restaurant(session, restaurant_id)
    prices = ordering._prices(session, restaurant)
    waste = recipes.dish_portion_costs(session, restaurant_id, {item.id for item in items})
    sold_out = _sold_out_days(session, restaurant_id, days, context.timezone)
    seen = {item_id for item_id, *_ in quantities}
    rows: list[PrepSuggestion] = []
    for item_id, name in items:
        estimates: dict[Part, int | None] = dict.fromkeys(START_HOURS)
        basis: dict[Part, PrepBasis] = {}
        for period, count in zip(START_HOURS, bookings, strict=True):
            excluded = sample[period] & sold_out.get((item_id, period), set())
            comparable = sorted(sample[period] - excluded, reverse=True)
            evidence = PrepBasis(dates=comparable, sold_out_dates=sorted(excluded, reverse=True))
            basis[period] = evidence
            if len(comparable) < MIN_SAMPLE_DAYS or item_id not in seen:
                continue
            takeaways = [
                quantities.get((item_id, day, period, "takeaway"), 0) for day in comparable
            ]
            dine_in = [quantities.get((item_id, day, period, "dine_in"), 0) for day in comparable]
            typical, quantity = _quantities(
                takeaways,
                dine_in,
                sum(dine_in_orders.get((day, period), 0) for day in comparable),
                count,
            )
            evidence.typical_quantity = typical
            evidence.bookings_raised_quantity = quantity > typical
            evidence.bookings_ignored = count > 0 and not any(dine_in)
            estimates[period] = quantity
        rows.append(
            PrepSuggestion(
                item_id=item_id,
                item=name,
                waste_per_extra_portion=waste.get(item_id),
                sales_per_missing_portion=prices.get(item_id),
                basis=basis,
                **estimates,
            )
        )
    recorded_days, demand = _demand(sample, order_counts)
    return PrepPlan(
        business_date=business_date,
        today=plan_day,
        timezone=context.timezone,
        currency=restaurant.menu_currency,
        sample_days=len(recorded_days),
        minimum_sample_days=MIN_SAMPLE_DAYS,
        rows=rows,
        demand=demand,
    )


def demand_evidence(
    session: Session, tenant: UUID, day: date, part: Part, as_of: date, offset: int, limit: int
) -> DemandEvidence:
    context = metrics._restaurant(session, tenant)
    plan_day = _plan_day(context.today, day, as_of)
    orders = _comparable_orders(tenant, _comparable_days(day, plan_day), context.timezone)
    sample, counts, _ = _order_history(session, orders)
    dates, demand = _demand(sample, counts)
    estimate = demand.get(part)
    count = sum(estimate.orders_by_date.values()) if estimate else 0
    records = []
    if count > offset:
        records = [
            ForecastOrderSource(
                id=row.id,
                business_date=row.business_date,
                display_number=row.display_number,
                placed_at=row.created_at,
                channel=row.channel,
            )
            for row in session.execute(
                select(orders)
                .where(orders.c.daypart == part)
                .order_by(orders.c.business_date, orders.c.created_at, orders.c.id)
                .offset(offset)
                .limit(limit)
            )
        ]
    return DemandEvidence(
        business_date=day,
        timezone=context.timezone,
        minimum_sample_days=MIN_SAMPLE_DAYS,
        sample_days=len(dates),
        estimate=estimate,
        record_count=count,
        next_offset=offset + limit if offset + limit < count else None,
        records=records,
    )


def evidence(
    session: Session,
    tenant: UUID,
    day: date,
    item_id: UUID,
    part: Part,
    bookings: int,
    offset: int,
    limit: int,
    as_of: date | None = None,
) -> PrepEvidence:
    counts = tuple(bookings if key == part else 0 for key in START_HOURS)
    plan = suggest(session, tenant, day, counts, as_of=as_of)
    dish = next((row for row in plan.rows if row.item_id == item_id), None)
    if dish is None:
        raise ApiError(404, "menu_item_not_found", "Dish was not found.")
    basis = dish.basis[part]
    orders = _comparable_orders(tenant, basis.dates, plan.timezone)
    daypart = orders.c.daypart == part
    count = session.scalar(select(func.count()).select_from(orders).where(daypart))
    item = db.OrderItem
    quantity = (
        select(func.coalesce(func.sum(item.quantity), 0))
        .where(
            item.restaurant_id == orders.c.restaurant_id,
            item.order_id == orders.c.id,
            item.menu_item_id == item_id,
        )
        .scalar_subquery()
        .label("dish_quantity")
    )
    sources = session.execute(
        select(orders, quantity)
        .where(daypart)
        .order_by(orders.c.business_date, orders.c.created_at, orders.c.id)
        .offset(offset)
        .limit(limit)
    )
    stockouts = []
    item_out = db.MenuItemUnavailability
    zone = ZoneInfo(plan.timezone)
    for excluded in basis.sold_out_dates:
        start, end = daypart_windows(excluded, zone)[part]
        stockout = session.scalar(
            select(item_out)
            .where(
                item_out.restaurant_id == tenant,
                item_out.menu_item_id == item_id,
                item_out.reason == "sold_out",
                item_out.started_at < end,
                or_(
                    item_out.ended_at.is_(None),
                    (item_out.ended_at > item_out.started_at) & (item_out.ended_at > start),
                ),
            )
            .order_by(item_out.started_at, item_out.id)
            .limit(1)
        )
        if stockout is not None:
            stockouts.append(
                PrepStockoutSource(
                    id=stockout.id,
                    business_date=excluded,
                    starts_at=stockout.started_at,
                    ends_at=stockout.ended_at,
                )
            )
    return PrepEvidence(
        business_date=day,
        timezone=plan.timezone,
        item=dish.item,
        part=part,
        bookings=bookings,
        quantity=getattr(dish, part),
        minimum_sample_days=plan.minimum_sample_days,
        basis=basis,
        stockouts=stockouts,
        record_count=count,
        next_offset=offset + limit if offset + limit < count else None,
        records=[
            PrepOrderSource(
                id=row.id,
                business_date=row.business_date,
                display_number=row.display_number,
                placed_at=row.created_at,
                channel=row.channel,
                dish_quantity=row.dish_quantity,
            )
            for row in sources
        ],
    )
