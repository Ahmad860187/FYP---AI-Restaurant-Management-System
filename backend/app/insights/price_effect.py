"""The measured effect of an approved price change (SCRUM-92, US-037c AC3).

An approved change is measured over a defined period: ``measure_days`` business days
before the day it took effect and the same number after it. The change day itself mixes
both prices and is left out. Until the after window is complete, the result is
``measuring`` and no figure is shown.

The effect is margin per open day (a day with any order): dishes sold that day times
(price − the recipe cost frozen at approval). The frozen cost isolates the price change
from later ingredient changes, so a finished result never moves. It is only computed
while the old price held through the whole before window and the approved price
through the whole after window; any other price in effect gives ``price_changed``.
The 95% range uses day-to-day variation. A range crossing zero, shifted order
traffic or a shared sales spike makes the result uncertain. The historical
comparison cannot identify an unrecorded holiday or event by name.
"""

import uuid
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from statistics import mean, stdev
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.insights.metrics import CENT
from app.insights.price_suggestion import Z95, business_date, spread
from app.models import (
    BUSINESS_DAY_ROLLOVER_HOURS,
    MenuItemPrice,
    Order,
    OrderItem,
    PriceChangeApproval,
)

MIN_OPEN_DAYS = 7
UncertainReason = Literal["interval_overlaps_zero", "other_order_volume_changed"]


@dataclass(frozen=True)
class Window:
    start: date
    end: date
    open_days: int
    dishes_sold: int
    dishes_per_day: Decimal | None
    margin_per_day: Decimal | None  # dishes per day x (price - cost now)
    sales_by_day: dict[date, Decimal]
    other_sales_by_day: dict[date, Decimal]


@dataclass(frozen=True)
class Outcome:
    status: Literal["measuring", "measured", "uncertain", "unavailable"]
    reason: Literal["window_open", "price_changed", "not_enough_days"] | UncertainReason | None = (
        None
    )
    expected_margin: Decimal | None = None
    observed_margin: Decimal | None = None
    margin_difference: Decimal | None = None


@dataclass(frozen=True)
class PriceEffect:
    approval: PriceChangeApproval
    effective_date: date  # business date the new price started
    # "measuring", "measured", "not_enough_days", or "price_changed": another price was
    # in effect during a window (a manual edit or a later approval).
    status: str
    measured_from: date  # first business day the result is complete after
    cost_per_dish: Decimal  # frozen at approval
    before: Window
    after: Window
    margin_change_per_day: Decimal | None
    margin_change_low: Decimal | None
    margin_change_high: Decimal | None
    verdict: str | None  # "gain", "loss" or "uncertain"
    uncertainty_reason: UncertainReason | None

    def outcome(self) -> Outcome:
        """Compare margins over the open days in the completed after window."""
        if self.status == "measuring":
            return Outcome("measuring", "window_open")
        if self.status == "price_changed":
            return Outcome("unavailable", "price_changed")
        if self.status == "not_enough_days":
            return Outcome("unavailable", "not_enough_days")
        if self.verdict == "uncertain":
            return Outcome("uncertain", self.uncertainty_reason)
        expected = (self.before.margin_per_day * self.after.open_days).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
        observed = (
            self.after.dishes_sold * (self.approval.new_price - self.cost_per_dish)
        ).quantize(CENT, rounding=ROUND_HALF_UP)
        return Outcome(
            "measured",
            expected_margin=expected,
            observed_margin=observed,
            margin_difference=observed - expected,
        )


def order_evidence(approval: PriceChangeApproval, start: date, end: date):
    """The order records counted in the window, including zero-quantity orders."""
    repriced = OrderItem.menu_item_id == approval.menu_item_id
    units = func.sum(OrderItem.quantity)
    return (
        select(
            Order.id.label("order_id"),
            Order.business_date,
            Order.display_number,
            func.coalesce(units.filter(repriced), 0).label("dishes_sold"),
            func.coalesce(units.filter(~repriced), 0).label("other_dishes_sold"),
        )
        .outerjoin(
            OrderItem,
            and_(
                OrderItem.restaurant_id == Order.restaurant_id,
                OrderItem.order_id == Order.id,
            ),
        )
        .where(
            Order.restaurant_id == approval.restaurant_id,
            Order.currency == approval.currency,
            Order.business_date.between(start, end),
        )
        .group_by(Order.id, Order.business_date, Order.display_number)
    )


def _window(
    session: Session,
    approval: PriceChangeApproval,
    start: date,
    end: date,
    price: Decimal,
) -> tuple[Window, list[Decimal], list[Decimal]]:
    daily = order_evidence(approval, start, end).subquery()
    rows = session.execute(
        select(
            daily.c.business_date,
            func.sum(daily.c.dishes_sold),
            func.sum(daily.c.other_dishes_sold),
            func.count().filter(daily.c.dishes_sold == 0),
        )
        .group_by(daily.c.business_date)
        .order_by(daily.c.business_date)
    ).all()
    sales = {day: Decimal(units) for day, units, _, _ in rows}
    other_sales = {day: Decimal(units) for day, _, units, _ in rows}
    other_orders = [Decimal(count) for _, _, _, count in rows]
    days = list(sales.values())
    margins = [units * (price - approval.cost_per_dish) for units in days]
    return (
        Window(
            start=start,
            end=end,
            open_days=len(days),
            dishes_sold=int(sum(days)),
            dishes_per_day=Decimal(mean(days)) if days else None,
            margin_per_day=Decimal(mean(margins)) if margins else None,
            sales_by_day=sales,
            other_sales_by_day=other_sales,
        ),
        margins,
        other_orders,
    )


def _difference_range(before: list[Decimal], after: list[Decimal]) -> tuple[Decimal, Decimal]:
    difference = mean(after) - mean(before)
    half = (spread(before) ** 2 + spread(after) ** 2).sqrt()
    return difference - half, difference + half


def _volume_shifted(before: list[Decimal], after: list[Decimal]) -> bool:
    low, high = _difference_range(before, after)
    return low > 0 or high < 0


def _upper_daily_volume(by_day: dict[date, Decimal]) -> Decimal:
    volumes = list(by_day.values())
    return max(max(volumes), mean(volumes) + Z95 * stdev(volumes))


def _shared_sales_spike(reference: Window, compared: Window) -> bool:
    """A single busy day can be diluted in an average across the whole window."""
    repriced_limit = _upper_daily_volume(reference.sales_by_day)
    other_limit = _upper_daily_volume(reference.other_sales_by_day)
    return any(
        units > repriced_limit and compared.other_sales_by_day[day] > other_limit
        for day, units in compared.sales_by_day.items()
    )


def _day_start(day: date, timezone: str) -> datetime:
    local = datetime.combine(day, time(BUSINESS_DAY_ROLLOVER_HOURS), ZoneInfo(timezone))
    return local.astimezone(UTC)


def price_held(
    session: Session, approval: PriceChangeApproval, starts_at: datetime, ends_at: datetime
) -> bool:
    """True if the old price held from ``starts_at`` to the approval and the approved price
    from then to ``ends_at``, with no other price in between.

    Back-to-back rows with the same amount are one price: saving a price unchanged opens a
    new history row but is not a change, so it must not invalidate the measurement."""
    price = MenuItemPrice
    rows = session.scalars(
        select(price)
        .where(
            price.restaurant_id == approval.restaurant_id,
            price.menu_item_id == approval.menu_item_id,
            price.currency == approval.currency,
            price.valid_from < ends_at,
            or_(price.valid_to.is_(None), price.valid_to > starts_at),
        )
        .order_by(price.valid_from)
    ).all()
    spans: list[dict] = []  # amount, start, end, ids: unbroken runs of one amount
    for row in rows:
        last = spans[-1] if spans else None
        if last and last["amount"] == row.amount and last["end"] == row.valid_from:
            last["end"], last["ids"] = row.valid_to, [*last["ids"], row.id]
        else:
            spans.append(
                {
                    "amount": row.amount,
                    "start": row.valid_from,
                    "end": row.valid_to,
                    "ids": [row.id],
                }
            )
    if len(spans) != 2:
        return False
    old, new = spans
    return (
        old["amount"] == approval.old_price
        and old["start"] <= starts_at
        and old["end"] == new["start"]
        and new["ids"][0] == approval.price_id
        and (new["end"] is None or new["end"] >= ends_at)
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
    effective = business_date(approval.approved_at, timezone)
    days = timedelta(days=approval.measure_days)
    cost = approval.cost_per_dish
    last_complete = today - timedelta(days=1)
    before, margins_before, other_before = _window(
        session,
        approval,
        effective - days,
        effective - timedelta(days=1),
        approval.old_price,
    )
    after, margins_after, other_after = _window(
        session,
        approval,
        effective + timedelta(days=1),
        min(effective + days, last_complete),
        approval.new_price,
    )
    measured_from = effective + days + timedelta(days=1)
    # Checked up to now while measuring, so a later price change shows at once.
    held = price_held(
        session,
        approval,
        _day_start(before.start, timezone),
        min(_day_start(measured_from, timezone), datetime.now(UTC)),
    )
    if not held:
        status = "price_changed"
        # The margins assume the old and approved prices held; another price was in
        # effect, so they would value sales at the wrong price. Sales counts are facts.
        before = replace(before, margin_per_day=None)
        after = replace(after, margin_per_day=None)
    elif today < measured_from:
        status = "measuring"
    elif min(before.open_days, after.open_days) < MIN_OPEN_DAYS:
        status = "not_enough_days"
    else:
        status = "measured"
    change = low = high = verdict = uncertainty = None
    if status == "measured":
        change = after.margin_per_day - before.margin_per_day
        low, high = _difference_range(margins_before, margins_after)
        if (
            _volume_shifted(other_before, other_after)
            or _volume_shifted(
                list(before.other_sales_by_day.values()), list(after.other_sales_by_day.values())
            )
            or _shared_sales_spike(before, after)
            or _shared_sales_spike(after, before)
        ):
            # Other dishes can reveal a demand shift even within the same orders.
            verdict, uncertainty = "uncertain", "other_order_volume_changed"
            change = low = high = None
        elif low > 0:
            verdict = "gain"
        elif high < 0:
            verdict = "loss"
        else:
            verdict, uncertainty = "uncertain", "interval_overlaps_zero"
    return PriceEffect(
        approval=approval,
        effective_date=effective,
        status=status,
        measured_from=measured_from,
        cost_per_dish=cost,
        before=before,
        after=after,
        margin_change_per_day=change,
        margin_change_low=low,
        margin_change_high=high,
        verdict=verdict,
        uncertainty_reason=uncertainty,
    )
