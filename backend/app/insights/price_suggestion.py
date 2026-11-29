"""Suggested price for a dish losing margin (SCRUM-91, US-037b AC2).

The suggested price restores the margin the dish had when the period started:
today's price plus the margin lost per dish, rounded up to the cent. Nothing is
changed: approving a price is SCRUM-92, and prices are never changed automatically.

Two demand figures are given, both from recorded rows only:

- **Break-even:** the share of sales the dish can lose at the suggested price before
  it earns less total margin than today. Exact, no model.
- **Expected effect:** estimated from this dish's own past menu price changes. For each
  change, average daily sales on the restaurant's open days in the 28 business days
  before and after it (stopping at the next change and before today) give an arc
  elasticity, with a 95% range from the day-to-day spread. A change needs 7 open days
  on each side and some sales before it. Without one, the effect is ``not_enough_history``
  and never guessed. Other causes (season, events) are not separated out.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, ROUND_UP, Decimal
from statistics import mean, median, stdev
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.insights.margin_losers import MarginLoser
from app.models import BUSINESS_DAY_ROLLOVER_HOURS, MenuItemPrice, Order, OrderItem

CENT = Decimal("0.01")
WINDOW_DAYS = 28
MIN_OPEN_DAYS = 7
Z95 = Decimal("1.96")
ELASTICITY_STEP = Decimal("0.01")
PERCENT_STEP = Decimal("0.1")
ARC_STEP = Decimal("0.000000000001")


@dataclass(frozen=True)
class PastPriceChange:
    """One recorded menu price change of the dish and the sales around it."""

    changed_at: datetime
    old_price: Decimal
    new_price: Decimal
    days_before: int  # open days measured
    days_after: int
    daily_before: Decimal  # dishes per open day
    daily_after: Decimal
    elasticity: Decimal
    elasticity_low: Decimal
    elasticity_high: Decimal


@dataclass(frozen=True)
class DemandEffect:
    # "estimated", "not_enough_history", or "out_of_range": the measured elasticity puts
    # the suggested price outside what the arc formula can project (no figure is given).
    status: str
    change_percent: Decimal | None  # expected change in dishes sold at the suggested price
    change_percent_low: Decimal | None
    change_percent_high: Decimal | None
    elasticity: Decimal | None
    basis: list[PastPriceChange]  # every past change that could be measured


@dataclass(frozen=True)
class PriceSuggestion:
    dish: MarginLoser
    suggested_price: Decimal
    margin_restored_per_dish: Decimal  # suggested_price - price_end (today's price)
    margin_now_per_dish: Decimal
    break_even_drop_percent: Decimal | None  # None when today's margin is not positive
    demand: DemandEffect


def _arc(new: Decimal, old: Decimal) -> Decimal:
    """Change relative to the midpoint, so a rise and its undo are symmetric."""
    return (new - old) * 2 / (new + old)


def business_date(at: datetime, timezone: str) -> date:
    local = at.astimezone(ZoneInfo(timezone))
    return (local - timedelta(hours=BUSINESS_DAY_ROLLOVER_HOURS)).date()


def daily_sales(
    session: Session, restaurant_id: uuid.UUID, item_id: uuid.UUID, start: date, end: date
) -> list[Decimal]:
    """Dishes sold on each day of ``start..end`` that the restaurant took any order."""
    return list(daily_sales_by_date(session, restaurant_id, item_id, start, end).values())


def daily_sales_by_date(
    session: Session, restaurant_id: uuid.UUID, item_id: uuid.UUID, start: date, end: date
) -> dict[date, Decimal]:
    """Units sold by business day, including zero on open days without a sale of the dish."""
    open_days = select(Order.business_date).where(
        Order.restaurant_id == restaurant_id, Order.business_date.between(start, end)
    )
    sold = dict(
        session.execute(
            select(Order.business_date, func.sum(OrderItem.quantity))
            .join(
                OrderItem,
                and_(
                    OrderItem.restaurant_id == Order.restaurant_id,
                    OrderItem.order_id == Order.id,
                ),
            )
            .where(
                Order.restaurant_id == restaurant_id,
                Order.business_date.between(start, end),
                OrderItem.menu_item_id == item_id,
            )
            .group_by(Order.business_date)
        ).all()
    )
    return {
        day: Decimal(sold.get(day, 0))
        for day in session.scalars(open_days.distinct().order_by(Order.business_date))
    }


def spread(days: list[Decimal]) -> Decimal:
    """95% half-width of the mean of daily sales."""
    if len(days) < 2:
        return Decimal(0)
    return Z95 * Decimal(stdev(days)) / Decimal(len(days)).sqrt()


def past_changes(
    session: Session,
    restaurant_id: uuid.UUID,
    item_id: uuid.UUID,
    currency: str,
    timezone: str,
    today: date,
) -> list[PastPriceChange]:
    prices = session.execute(
        select(MenuItemPrice.valid_from, MenuItemPrice.amount)
        .where(
            MenuItemPrice.restaurant_id == restaurant_id,
            MenuItemPrice.menu_item_id == item_id,
            MenuItemPrice.currency == currency,
        )
        .order_by(MenuItemPrice.valid_from)
    ).all()
    dates = [business_date(at, timezone) for at, _ in prices]
    measured = []
    for index in range(1, len(prices)):
        (_, old), (at, new) = prices[index - 1], prices[index]
        if old <= 0 or new == old:
            continue
        # The change day mixes both prices and today is not over, so neither is measured.
        day, opened = dates[index], dates[index - 1]
        following = dates[index + 1] if index + 1 < len(prices) else today
        before = daily_sales(
            session,
            restaurant_id,
            item_id,
            max(day - timedelta(WINDOW_DAYS), opened + timedelta(1)),
            day - timedelta(1),
        )
        after = daily_sales(
            session,
            restaurant_id,
            item_id,
            day + timedelta(1),
            min(day + timedelta(WINDOW_DAYS), following - timedelta(1), today - timedelta(1)),
        )
        if len(before) < MIN_OPEN_DAYS or len(after) < MIN_OPEN_DAYS:
            continue
        q0, q1 = Decimal(mean(before)), Decimal(mean(after))
        if q0 <= 0:
            continue
        s0, s1, price = spread(before), spread(after), _arc(new, old)
        bounds = [
            _arc(max(q1 + a, Decimal(0)), max(q0 + b, CENT)) / price
            for a in (-s1, s1)
            for b in (-s0, s0)
        ]
        measured.append(
            PastPriceChange(
                changed_at=at,
                old_price=old,
                new_price=new,
                days_before=len(before),
                days_after=len(after),
                daily_before=q0,
                daily_after=q1,
                elasticity=_arc(q1, q0) / price,
                elasticity_low=min(bounds),
                elasticity_high=max(bounds),
            )
        )
    return measured


def _demand_change(elasticity: Decimal, new: Decimal, old: Decimal) -> Decimal | None:
    """Percent change in dishes sold for ``old -> new`` under an arc elasticity.

    An arc change lies in [-2, 2): -2 is a fall to zero, and 2 or more has no finite
    answer (a rise from nothing). Outside that range there is no projection: None.
    """
    # Rounded before the check: Decimal division can turn an exact 2 into 1.999…9, which
    # would pass the bound and blow up the projection.
    change = (elasticity * _arc(new, old)).quantize(ARC_STEP, ROUND_HALF_UP)
    if not Decimal(-2) <= change < 2:
        return None
    return ((2 + change) / (2 - change) - 1) * 100


def _demand(basis: list[PastPriceChange], new: Decimal, old: Decimal) -> DemandEffect:
    if not basis:
        return DemandEffect("not_enough_history", None, None, None, None, [])
    central = Decimal(median(change.elasticity for change in basis))
    low = min(change.elasticity_low for change in basis)
    high = max(change.elasticity_high for change in basis)
    elasticity = central.quantize(ELASTICITY_STEP, ROUND_HALF_UP)
    moves = [_demand_change(e, new, old) for e in (central, low, high)]
    if None in moves:
        return DemandEffect("out_of_range", None, None, None, elasticity, basis)
    return DemandEffect(
        "estimated",
        moves[0].quantize(PERCENT_STEP, ROUND_HALF_UP),
        min(moves).quantize(PERCENT_STEP, ROUND_HALF_UP),
        max(moves).quantize(PERCENT_STEP, ROUND_HALF_UP),
        elasticity,
        basis,
    )


def suggest(
    session: Session,
    restaurant_id: uuid.UUID,
    dish: MarginLoser,
    currency: str,
    timezone: str,
    today: date,
) -> PriceSuggestion:
    """``today`` is the restaurant's current business date."""
    suggested = (dish.price_end + dish.margin_lost_per_dish).quantize(CENT, ROUND_UP)
    margin_now = dish.price_end - dish.cost_end
    margin_new = suggested - dish.cost_end
    break_even = None
    if margin_now > 0:
        break_even = ((margin_new - margin_now) * 100 / margin_new).quantize(
            PERCENT_STEP, ROUND_HALF_UP
        )
    basis = past_changes(
        session,
        restaurant_id,
        dish.menu_item_id,
        currency,
        timezone,
        today,
    )
    demand = _demand(basis, suggested, dish.price_end)
    return PriceSuggestion(
        dish=dish,
        suggested_price=suggested,
        margin_restored_per_dish=suggested - dish.price_end,
        margin_now_per_dish=margin_now,
        break_even_drop_percent=break_even,
        demand=demand,
    )
