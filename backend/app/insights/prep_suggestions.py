"""Prep quantities using comparable weekdays and table bookings."""

from collections import defaultdict
from datetime import date, timedelta
from fractions import Fraction
from math import ceil
from statistics import median
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import case, extract, func, select
from sqlalchemy.orm import Session

from app import models as db
from app.errors import ApiError
from app.insights import metrics

PARTS = ("morning", "lunch", "evening")
LOOKBACK_WEEKS = 8


class PrepSuggestion(BaseModel):
    item_id: UUID
    item: str
    morning: int | None
    lunch: int | None
    evening: int | None


class PrepPlan(BaseModel):
    business_date: date
    timezone: str
    sample_days: int
    rows: list[PrepSuggestion]


def _comparable_days(requested: date, today: date) -> list[date]:
    last_completed = today - timedelta(days=1)
    latest = last_completed - timedelta(days=(last_completed.weekday() - requested.weekday()) % 7)
    return [latest - timedelta(weeks=index) for index in range(LOOKBACK_WEEKS)]


def _quantity(
    takeaways: list[int], dine_in: list[int], dine_in_orders: int, bookings: int
) -> int:
    totals = [Fraction(take + dine) for take, dine in zip(takeaways, dine_in, strict=True)]
    baseline = ceil(median(totals))
    if not dine_in_orders:
        return baseline
    booked = Fraction(bookings * sum(dine_in), dine_in_orders)
    return max(baseline, ceil(booked + median(map(Fraction, takeaways))))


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
    sample: set[date] = set()
    order_counts: dict[str, int] = defaultdict(int)
    for day, period, service, count in session.execute(
        select(daily, part, channel, func.count()).group_by(daily, part, channel)
    ):
        sample.add(day)
        if service == "dine_in":
            order_counts[period] += count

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
        .where(db.MenuItem.restaurant_id == restaurant_id, db.MenuItem.is_available)
        .order_by(db.MenuItem.name, db.MenuItem.id)
    )
    seen = {item_id for item_id, *_ in quantities}
    rows: list[PrepSuggestion] = []
    for item_id, name in items:
        estimates: dict[str, int | None] = dict.fromkeys(PARTS)
        if item_id in seen:
            for period, count in zip(PARTS, bookings, strict=True):
                takeaways = [
                    quantities.get((item_id, day, period, "takeaway"), 0) for day in sample
                ]
                dine_in = [quantities.get((item_id, day, period, "dine_in"), 0) for day in sample]
                estimates[period] = _quantity(takeaways, dine_in, order_counts[period], count)
        rows.append(PrepSuggestion(item_id=item_id, item=name, **estimates))
    return PrepPlan(
        business_date=business_date, timezone=context.timezone, sample_days=len(sample), rows=rows
    )
