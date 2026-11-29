"""The measured effect of an approved price change (SCRUM-92, US-037c AC3).

An approved change is measured over a defined period: ``measure_days`` business days
before the day it took effect and the same number after it. The change day itself mixes
both prices and is left out. Until the after window is complete, the result is
``measuring`` and no figure is shown.

The effect is margin per open day (a day with any order): dishes sold that day times
(price − today's recipe cost). Holding the cost at today's isolates the price change from
later ingredient changes. The 95% range comes from the day-to-day spread on each side;
when it includes zero, the effect is ``uncertain``, never a firm number. Seasons, events
or other menu changes are not separated out.
"""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from statistics import mean

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.insights.price_suggestion import business_date, daily_sales, spread
from app.models import PriceChangeApproval
from app.recipes import dish_costs_since

MIN_OPEN_DAYS = 7


@dataclass(frozen=True)
class Window:
    start: date
    end: date
    open_days: int
    dishes_sold: int
    dishes_per_day: Decimal | None
    margin_per_day: Decimal | None  # dishes per day x (price - cost now)


@dataclass(frozen=True)
class PriceEffect:
    approval: PriceChangeApproval
    effective_date: date  # business date the new price started
    status: str  # "measuring", "measured" or "not_enough_days"
    measured_from: date  # first business day the result is complete after
    cost_now: Decimal | None  # one dish, unrounded; None without a complete recipe
    before: Window
    after: Window
    margin_change_per_day: Decimal | None
    margin_change_low: Decimal | None
    margin_change_high: Decimal | None
    verdict: str | None  # "gain", "loss" or "uncertain"


def _window(
    session: Session,
    restaurant_id: uuid.UUID,
    item_id: uuid.UUID,
    start: date,
    end: date,
    price: Decimal,
    cost: Decimal | None,
) -> tuple[Window, list[Decimal]]:
    days = daily_sales(session, restaurant_id, item_id, start, end) if start <= end else []
    margins = [] if cost is None else [units * (price - cost) for units in days]
    return (
        Window(
            start=start,
            end=end,
            open_days=len(days),
            dishes_sold=int(sum(days)),
            dishes_per_day=Decimal(mean(days)) if days else None,
            margin_per_day=Decimal(mean(margins)) if margins else None,
        ),
        margins,
    )


def find(
    session: Session, restaurant_id: uuid.UUID, approval_id: uuid.UUID
) -> PriceChangeApproval | None:
    return session.scalar(
        select(PriceChangeApproval).where(
            PriceChangeApproval.restaurant_id == restaurant_id,
            PriceChangeApproval.id == approval_id,
        )
    )


def measure(
    session: Session,
    approval: PriceChangeApproval,
    timezone: str,
    today: date,
) -> PriceEffect:
    """``today`` is the restaurant's current business date; only complete days count."""
    restaurant_id, item_id = approval.restaurant_id, approval.menu_item_id
    effective = business_date(approval.approved_at, timezone)
    days = timedelta(days=approval.measure_days)
    dish = dish_costs_since(session, restaurant_id, approval.approved_at, None, set()).get(item_id)
    cost = dish.cost_end if dish is not None and dish.complete else None
    last_complete = today - timedelta(days=1)
    before, margins_before = _window(
        session,
        restaurant_id,
        item_id,
        effective - days,
        effective - timedelta(days=1),
        approval.old_price,
        cost,
    )
    after, margins_after = _window(
        session,
        restaurant_id,
        item_id,
        effective + timedelta(days=1),
        min(effective + days, last_complete),
        approval.new_price,
        cost,
    )
    measured_from = effective + days + timedelta(days=1)
    if today < measured_from:
        status = "measuring"
    elif cost is None or min(before.open_days, after.open_days) < MIN_OPEN_DAYS:
        status = "not_enough_days"
    else:
        status = "measured"
    change = low = high = verdict = None
    if status == "measured":
        change = after.margin_per_day - before.margin_per_day
        # 95% half-width of a difference of two means: the two half-widths combined.
        half = (spread(margins_before) ** 2 + spread(margins_after) ** 2).sqrt()
        low, high = change - half, change + half
        verdict = "gain" if low > 0 else "loss" if high < 0 else "uncertain"
    return PriceEffect(
        approval=approval,
        effective_date=effective,
        status=status,
        measured_from=measured_from,
        cost_now=cost,
        before=before,
        after=after,
        margin_change_per_day=change,
        margin_change_low=low,
        margin_change_high=high,
        verdict=verdict,
    )
