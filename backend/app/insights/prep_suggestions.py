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


def _sold_out_days(
    session: Session, tenant: UUID, days: list[date], timezone: str
) -> dict[tuple[UUID, Part], set[date]]:
    zone = ZoneInfo(timezone)
    intervals = []
    for day in days:
        starts = [datetime.combine(day, time(hour), zone) for hour in START_HOURS.values()]
        ends = [*starts[1:], starts[0] + timedelta(days=1)]
        intervals.extend(
            (day, part, start, end)
            for part, start, end in zip(START_HOURS, starts, ends, strict=True)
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


def suggest(
    session: Session,
    restaurant_id: UUID,
    business_date: date,
    bookings: tuple[int, int, int],
) -> PrepPlan:
    context = metrics._restaurant(session, restaurant_id)
    if business_date < context.today:
        raise ApiError(422, "prep_date_in_past", "Choose today or a future business date.")
    days = _comparable_days(business_date, context.today)

    order, line = db.Order, db.OrderItem
    local_hour = extract("hour", func.timezone(context.timezone, order.created_at))
    daypart = case(
        (local_hour.between(4, 11), "morning"),
        (local_hour.between(12, 16), "lunch"),
        else_="evening",
    ).label("daypart")
    orders = (
        select(order.id, order.restaurant_id, order.business_date, order.channel, daypart)
        .where(order.restaurant_id == restaurant_id, order.business_date.in_(days))
        .cte("comparable_orders")
    )
    daily = orders.c.business_date
    part = orders.c.daypart
    channel = orders.c.channel
    sample: dict[Part, set[date]] = defaultdict(set)
    dine_in_orders: dict[tuple[date, Part], int] = {}
    order_counts: dict[tuple[date, Part], int] = defaultdict(int)
    for day, period, service, count in session.execute(
        select(daily, part, channel, func.count()).group_by(daily, part, channel)
    ):
        sample[period].add(day)
        order_counts[day, period] += count
        if service == "dine_in":
            dine_in_orders[day, period] = count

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
    recorded_days = sorted(set().union(*sample.values()), reverse=True)
    demand: dict[Part, DaypartDemand] = {}
    if len(recorded_days) >= MIN_SAMPLE_DAYS:
        for period in sample:
            history = {day: order_counts[day, period] for day in recorded_days}
            demand[period] = DaypartDemand(
                expected_orders=ceil(median(history.values())), orders_by_date=history
            )
    return PrepPlan(
        business_date=business_date,
        today=context.today,
        timezone=context.timezone,
        currency=restaurant.menu_currency,
        sample_days=len(recorded_days),
        minimum_sample_days=MIN_SAMPLE_DAYS,
        rows=rows,
        demand=demand,
    )
