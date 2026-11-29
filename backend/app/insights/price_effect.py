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
The 95% range comes from the day-to-day spread on each side;
when it includes zero, the effect is ``uncertain``, never a firm number. Seasons, events
or other menu changes are not separated out.
"""

import uuid
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from statistics import mean
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.insights.price_suggestion import business_date, daily_sales_by_date, spread
from app.models import BUSINESS_DAY_ROLLOVER_HOURS, MenuItemPrice, PriceChangeApproval

MIN_OPEN_DAYS = 7


@dataclass(frozen=True)
class Window:
    start: date
    end: date
    open_days: int
    dishes_sold: int
    dishes_per_day: Decimal | None
    margin_per_day: Decimal | None  # dishes per day x (price - cost now)
    sales_by_day: dict[date, Decimal]


@dataclass(frozen=True)
class Outcome:
    status: Literal["measuring", "measured", "uncertain", "unavailable"]
    reason: (
        Literal["window_open", "price_changed", "not_enough_days", "interval_overlaps_zero"] | None
    ) = None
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

    def outcome(self) -> Outcome:
        """Compare margins over the open days in the completed after window."""
        if self.status == "measuring":
            return Outcome("measuring", "window_open")
        if self.status == "price_changed":
            return Outcome("unavailable", "price_changed")
        if self.status == "not_enough_days":
            return Outcome("unavailable", "not_enough_days")
        if self.verdict == "uncertain":
            return Outcome("uncertain", "interval_overlaps_zero")
        expected = self.before.margin_per_day * self.after.open_days
        observed = self.after.dishes_sold * (self.approval.new_price - self.cost_per_dish)
        return Outcome(
            "measured",
            expected_margin=expected,
            observed_margin=observed,
            margin_difference=observed - expected,
        )


def _window(
    session: Session,
    restaurant_id: uuid.UUID,
    item_id: uuid.UUID,
    start: date,
    end: date,
    price: Decimal,
    cost: Decimal,
) -> tuple[Window, list[Decimal]]:
    sales = daily_sales_by_date(session, restaurant_id, item_id, start, end) if start <= end else {}
    days = list(sales.values())
    margins = [units * (price - cost) for units in days]
    return (
        Window(
            start=start,
            end=end,
            open_days=len(days),
            dishes_sold=int(sum(days)),
            dishes_per_day=Decimal(mean(days)) if days else None,
            margin_per_day=Decimal(mean(margins)) if margins else None,
            sales_by_day=sales,
        ),
        margins,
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
    restaurant_id, item_id = approval.restaurant_id, approval.menu_item_id
    effective = business_date(approval.approved_at, timezone)
    days = timedelta(days=approval.measure_days)
    cost = approval.cost_per_dish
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
        cost_per_dish=cost,
        before=before,
        after=after,
        margin_change_per_day=change,
        margin_change_low=low,
        margin_change_high=high,
        verdict=verdict,
    )
