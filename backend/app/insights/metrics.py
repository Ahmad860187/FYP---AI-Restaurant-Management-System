"""The catalog of safe metric functions behind owner questions (SCRUM-65, part 1).

Each metric runs fixed queries over the signed-in restaurant's rows only, computes
exact Decimal figures per currency (USD and LBP are never added together) and returns
the interpretation it used plus the evidence behind it. Nothing here calls a language
model or builds SQL from text; a later model may only choose a metric and parameters.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Select, Text, and_, cast, extract, func, or_, select, text
from sqlalchemy.orm import Session

from app import models as db
from app.errors import ApiError
from app.insights import change, cost_waste_change, periods, waiting_change
from app.schemas import insights as s
from app.schemas.insights import Measure, MetricRow

CENT = Decimal("0.01")
ROLLOVER = f"{db.BUSINESS_DAY_ROLLOVER_HOURS:02d}:00"
_INTERVAL = f"interval '{db.BUSINESS_DAY_ROLLOVER_HOURS} hours'"
# PostgreSQL does the timezone arithmetic, as for order numbers (app/order_numbers.py).
_CONTEXT = text(
    f"""
    SELECT name, timezone, now() AS now,
           ((now() AT TIME ZONE timezone) - {_INTERVAL})::date AS today
    FROM restaurants WHERE id = :restaurant_id
    """
)
_WINDOW = text(
    f"""
    SELECT (CAST(:start AS date) + {_INTERVAL}) AT TIME ZONE CAST(:tz AS text) AS starts_at,
           (CAST(:end AS date) + 1 + {_INTERVAL}) AT TIME ZONE CAST(:tz AS text) AS ends_at
    """
)


@dataclass
class Scope:
    """All a metric may read: one restaurant's business days, as dates and as instants."""

    restaurant_id: UUID
    timezone: str
    now: datetime
    start: date
    end: date
    starts_at: datetime
    ends_at: datetime
    today: date  # the restaurant's current business date


@dataclass
class Outcome:
    rows: list[MetricRow]
    record_ids: list[UUID]
    filters: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    defaults: list[str] = field(default_factory=list)
    recompute: dict[str, Any] = field(default_factory=dict)  # added to evidence.recompute
    # The window actually counted, when it is not the one asked for (sales_change cuts a
    # longer month to the shorter one's days, and today at now): reported instead.
    counted: Any = None
    unavailable_reason: str | None = None


def fixed(value: Decimal) -> str:
    return format(value.quantize(CENT, rounding=ROUND_HALF_UP), "f")


def hours(span: timedelta) -> Decimal:
    return Decimal(span // timedelta(microseconds=1)) / Decimal(3_600_000_000)


def measure(name: str, value: str | int, unit: str) -> Measure:
    return Measure(name=name, value=str(value), unit=unit)


def group(items: Iterable[Any], key: Callable[[Any], Any]) -> dict[Any, list[Any]]:
    groups: dict[Any, list[Any]] = defaultdict(list)
    for item in items:
        groups[key(item)].append(item)
    return dict(sorted(groups.items()))


def _same(model: Any, parent: Any, column: str) -> Any:
    """Tenant-safe join: the same restaurant and the referenced id."""
    return and_(model.restaurant_id == parent.restaurant_id, getattr(model, column) == parent.id)


def _orders_in(scope: Scope, query: Select, channel: s.OrderChannel | None) -> Select:
    query = query.where(
        db.Order.restaurant_id == scope.restaurant_id,
        db.Order.business_date.between(scope.start, scope.end),
    )
    return query.where(db.Order.channel == channel.value) if channel else query


def _channel(query: Any) -> dict[str, str]:
    return {"channel": query.channel.value if query.channel else "all"}


def order_totals_query(scope: Scope, channel: s.OrderChannel | None) -> Select:
    """Tenant-scoped order totals used for reporting and its source evidence."""
    item, off = db.OrderItem, db.OrderDiscount
    gross = select(func.coalesce(func.sum(item.unit_price * item.quantity), 0))
    discount = select(func.coalesce(func.sum(off.amount), 0))
    hour = extract("hour", func.timezone(cast(scope.timezone, Text), db.Order.created_at))
    query = select(
        db.Order.id,
        db.Order.currency,
        db.Order.channel,
        db.Order.business_date,
        db.Order.display_number,
        db.Order.created_at.label("placed_at"),
        hour.label("hour"),
        gross.where(_same(item, db.Order, "order_id")).scalar_subquery().label("gross"),
        discount.where(_same(off, db.Order, "order_id")).scalar_subquery().label("discount"),
    )
    return _orders_in(scope, query, channel)


def _order_totals(session: Session, scope: Scope, channel: s.OrderChannel | None) -> list[Any]:
    query = order_totals_query(scope, channel).order_by(db.Order.created_at, db.Order.id)
    return list(session.execute(query))


def sales_summary(session: Session, scope: Scope, query: s.SalesSummaryQuery) -> Outcome:
    orders = _order_totals(session, scope, query.channel)
    rows = []
    for currency, bucket in group(orders, lambda order: order.currency).items():
        gross = sum((order.gross for order in bucket), Decimal(0))
        off = sum((order.discount for order in bucket), Decimal(0))
        measures = [
            measure("orders", len(bucket), "orders"),
            measure("gross_sales", fixed(gross), currency),
            measure("discounts", fixed(off), currency),
            measure("net_sales", fixed(gross - off), currency),
            measure("average_order_value", fixed((gross - off) / len(bucket)), currency),
        ]
        rows.append(MetricRow(label=currency, key=currency, measures=measures))
    notes = [
        "Net sales are order lines minus discounts; tips are not sales. Orders count whether "
        "or not the bill is paid. Average order value is net sales per order, rounded half up."
    ]
    return Outcome(rows, [order.id for order in orders], _channel(query), notes)


def sales_breakdown(session: Session, scope: Scope, query: s.SalesBreakdownQuery) -> Outcome:
    orders = _order_totals(session, scope, query.channel)
    hourly = query.by == "hour"

    def bucket_of(order: Any) -> tuple[int, str]:
        return (int(order.hour) if hourly else order.business_date.isoweekday(), order.currency)

    dates = [scope.start + timedelta(days=n) for n in range((scope.end - scope.start).days + 1)]
    rows = []
    for (bucket, currency), sold in group(orders, bucket_of).items():
        net = sum((order.gross - order.discount for order in sold), Decimal(0))
        measures = [
            measure("orders", len(sold), "orders"),
            measure("net_sales", fixed(net), currency),
        ]
        if hourly:
            label = f"{bucket:02d}:00-{(bucket + 1) % 24:02d}:00"
        else:
            label = s.WEEKDAYS[bucket - 1].title()
            days = sum(day.isoweekday() == bucket for day in dates)
            measures.append(measure("business_days", days, "days"))
        rows.append(MetricRow(label=label, key=str(bucket), measures=measures))
    notes = [
        "Hours are when each order was placed, in restaurant time."
        if hourly
        else "Weekdays are business days: an order at 01:00 on Saturday counts for Friday.",
        f"{'Hours' if hourly else 'Weekdays'} without orders are not listed.",
    ]
    return Outcome(rows, [order.id for order in orders], _channel(query) | {"by": query.by}, notes)


def top_dishes(session: Session, scope: Scope, query: s.TopDishesQuery) -> Outcome:
    item, dish = db.OrderItem, db.MenuItem
    lines_query = (
        select(item.id, item.menu_item_id, dish.name, item.quantity, item.unit_price, item.currency)
        .join(db.Order, _same(item, db.Order, "order_id"))
        .join(dish, _same(item, dish, "menu_item_id"))
    )
    lines_query = _orders_in(scope, lines_query, query.channel).order_by(item.created_at, item.id)
    lines = list(session.execute(lines_query))
    dishes = group(lines, lambda line: line.menu_item_id).values()
    ranked = sorted(dishes, key=lambda sold: (-sum(line.quantity for line in sold), sold[0].name))
    rows = []
    for sold in ranked[: query.limit]:
        measures = [measure("quantity_sold", sum(line.quantity for line in sold), "items")]
        for currency, priced in group(sold, lambda line: line.currency).items():
            total = sum((line.unit_price * line.quantity for line in priced), Decimal(0))
            measures.append(measure("sales", fixed(total), currency))
        rows.append(MetricRow(label=sold[0].name, key=str(sold[0].menu_item_id), measures=measures))
    notes = [
        "Ranked by quantity sold; ties are ordered by name.",
        "Dish sales are line prices before order discounts.",
    ]
    filters = _channel(query) | {"limit": str(query.limit), "ranked_by": "quantity_sold"}
    return Outcome(rows, [line.id for line in lines], filters, notes)


def sold_out_time(session: Session, scope: Scope, query: s.SoldOutTimeQuery) -> Outcome:
    off, dish = db.MenuItemUnavailability, db.MenuItem
    spans_query = (
        select(off.id, off.menu_item_id, dish.name, off.started_at, off.ended_at)
        .join(dish, _same(off, dish, "menu_item_id"))
        .where(
            off.restaurant_id == scope.restaurant_id,
            off.reason == "sold_out",
            off.started_at < scope.ends_at,
            or_(off.ended_at.is_(None), off.ended_at > scope.starts_at),
        )
    )
    spans = list(session.execute(spans_query.order_by(off.started_at, off.id)))

    def inside(span: Any) -> Decimal:
        end = min(span.ended_at or scope.now, scope.ends_at)
        return hours(end - max(span.started_at, scope.starts_at))

    rows = []
    for (name, item_id), bucket in group(
        spans, lambda span: (span.name, span.menu_item_id)
    ).items():
        measures = [
            measure("times_sold_out", len(bucket), "periods"),
            measure("hours_sold_out", fixed(sum(map(inside, bucket), Decimal(0))), "hours"),
        ]
        rows.append(MetricRow(label=name, key=str(item_id), measures=measures))
    notes = ["Only time inside the period is counted; periods still open count up to now."]
    if still := sorted({span.name for span in spans if span.ended_at is None}):
        notes.append(f"Still marked sold out now: {', '.join(still)}.")
    return Outcome(rows, [span.id for span in spans], {"reason": "sold_out"}, notes)


_CHANNELS = {"dine_in": "Dine-in", "takeaway": "Takeaway"}
_CHANGE_NOTES = [
    "Net sales are order lines minus discounts; tips are not sales.",
    "The change is split by channel, by two-hour band of the time orders were placed "
    "(restaurant time) and by dish (line sales before discounts, with Discounts as one more "
    "contributor); each split adds up to the whole change. A split is listed only when its "
    "largest contributor grew or fell clearly faster than the rest of that split; then its "
    "contributors that did so, and any large one moving the other way.",
    "Both periods are counted for the same length of time from their start (up to now when "
    "today is included).",
    "share_of_change_percent is a contributor's part of the change; points is its change as "
    "a percentage of the earlier net sales.",
    "Staff are never compared or ranked.",
]


@dataclass
class Change:
    """A sales_change result plus what its evidence needs: the comparison and every order."""

    outcome: Outcome
    compared: Scope
    sales: list[change.Sale]

    def records(self, contributor: str) -> list[UUID]:
        """Orders of both periods behind a row key such as ``channel:takeaway:USD``."""
        key, _, currency = contributor.rpartition(":")
        return [sale.id for sale in self.sales if sale.currency == currency and sale.matches(key)]

    def amounts(self, contributor: str) -> dict[UUID, Decimal]:
        """Each order's own part of a row (its dish lines, its discount, or its net sales),
        so a contributor's before and after figures add up from its evidence records."""
        key, behind = contributor.rpartition(":")[0], set(self.records(contributor))
        return {
            sale.id: sale.net if key == "total" else sale.parts()[key]
            for sale in self.sales
            if sale.id in behind
        }


def _percent(part: Decimal, whole: Decimal) -> str:
    return fixed(part * 100 / whole) if part else "0.00"


def _moved(before: Decimal, after: Decimal, currency: str) -> list[Measure]:
    figures = {"before": before, "after": after, "change": after - before}
    return [measure(name, fixed(value), currency) for name, value in figures.items()]


def _whole_month(start: date, end: date) -> bool:
    return start.day == 1 and (end + periods.DAY).day == 1 and end - start < timedelta(days=31)


def _compared(
    session: Session, scope: Scope, query: s.ComparisonQuery
) -> tuple[Scope, Scope, Scope, list[str], list[str]]:
    """The two periods actually compared (explained, then compared), the explained period's
    business days as reported (the dates counted, before any cut at the time it is now), the
    defaults used for them and their notes.

    Both are counted for the same length of time from their start, so a change is never
    caused by the hours today has not had yet (AC3) or by one period simply being longer:
    a period that includes today is compared up to the same time, and periods of different
    lengths are refused, except a month (or a month so far) against a whole month.
    """
    defaults, notes = [], []
    if query.compare_to is None or query.compare_to == s.Period():
        if query.period is not None and query.period.weekday is not None:
            start = end = scope.start - timedelta(weeks=1)
            default = periods.COMPARE_SAME_WEEKDAY
        else:
            length = scope.end - scope.start + periods.DAY
            start, end = scope.start - length, scope.start - periods.DAY
            default = periods.COMPARE_DAYS_BEFORE
        defaults.append(default)
    else:
        asked = periods.resolve(query.compare_to, scope.today)
        start, end = asked.start, asked.end
        notes = [f"Comparison period: {note}" for note in asked.notes]
    if start <= scope.end and scope.start <= end:
        message = "The comparison period overlaps the period to explain."
        raise ApiError(422, "compare_overlaps", message)
    if start > scope.end:
        message = "The comparison period must come before the period to explain."
        raise ApiError(422, "compare_after_period", message)
    month = (scope.start.year, scope.start.month)
    months = scope.start.day == 1 and month == (scope.end.year, scope.end.month)
    if (end - start) != (scope.end - scope.start) and not (months and _whole_month(start, end)):
        days = (scope.end - scope.start).days + 1
        message = f"The comparison period must have the same number of days ({days})."
        raise ApiError(422, "compare_length_differs", message)
    explained = scope
    shorter = min(end - start, scope.end - scope.start)
    if end - start != shorter:  # a longer month compared: its first days only
        end = start + shorter
        defaults.append(periods.COMPARE_SAME_DAYS)
    elif scope.end - scope.start != shorter:  # a longer month explained: its first days only
        last = scope.start + shorter
        _, ends_at = _window(session, last, last, scope.timezone)
        explained = replace(scope, end=last, ends_at=ends_at)
        defaults.append(periods.COMPARE_SAME_DAYS)
    starts_at, ends_at = _window(session, start, end, scope.timezone)
    compared = replace(scope, start=start, end=end, starts_at=starts_at, ends_at=ends_at)
    reported = explained  # whole business days: what the result and its evidence report
    if scope.now < explained.ends_at:  # today is not over: up to the same time in both
        span = scope.now - explained.starts_at
        explained = replace(explained, ends_at=scope.now)
        compared = replace(compared, ends_at=min(ends_at, starts_at + span))
        defaults.append(periods.COMPARE_SAME_TIME)
    return explained, compared, reported, defaults, notes


def _sales(
    session: Session,
    scope: Scope,
    query: s.SalesChangeQuery,
    period: change.PeriodName,
    *,
    hour_of_day: int | None = None,
) -> list[change.Sale]:
    """One period's orders with their line sales per dish, in ONE statement.

    A single statement reads one snapshot even under READ COMMITTED, so an order committed
    while the period is read is either fully in (totals and dishes) or fully out; reading
    dishes and totals separately could count it in one and not the other. Gross is the sum
    of the order's dish lines, so the dish split always adds up to the total.
    """
    item, off = db.OrderItem, db.OrderDiscount
    discount = select(func.coalesce(func.sum(off.amount), 0))
    discount = discount.where(_same(off, db.Order, "order_id")).scalar_subquery()
    hour = extract("hour", func.timezone(cast(scope.timezone, Text), db.Order.created_at))
    rows = select(
        db.Order.id,
        db.Order.currency,
        db.Order.channel,
        hour.label("hour"),
        discount.label("discount"),
        item.menu_item_id,
        func.sum(item.unit_price * item.quantity).label("amount"),
    ).outerjoin(item, _same(item, db.Order, "order_id"))
    # Business days, cut at ends_at when the periods are compared up to the same time.
    rows = _orders_in(scope, rows, query.channel).where(db.Order.created_at < scope.ends_at)
    if hour_of_day is not None:
        rows = rows.where(hour == hour_of_day)
    rows = rows.group_by(db.Order.id, item.menu_item_id)
    sales: dict[UUID, change.Sale] = {}
    for row in session.execute(rows.order_by(db.Order.created_at, db.Order.id, item.menu_item_id)):
        sale = sales.get(row.id)
        if sale is None:
            sale = sales[row.id] = change.Sale(
                row.id, period, row.currency, row.channel, int(row.hour), Decimal(0), row.discount
            )
        if row.menu_item_id is not None:
            sale.dishes[row.menu_item_id] = row.amount
            sale.gross += row.amount
    return list(sales.values())


def _change_label(key: str, names: dict[UUID, str]) -> str:
    kind, _, value = key.partition(":")
    if kind == "channel":
        return _CHANNELS.get(value, value)
    if kind == "hour":
        return f"{int(value):02d}:00-{(int(value) + 2) % 24:02d}:00"
    return names[UUID(value)] if kind == "dish" else "Discounts"


def explain_change(
    session: Session,
    scope: Scope,
    query: s.SalesChangeQuery,
    max_days: int | None = None,
    *,
    hour_of_day: int | None = None,
) -> Change:
    """Why net sales changed (SCRUM-143). ``max_days`` caps the comparison (evidence pages)."""
    explained, compared, reported, defaults, notes = _compared(session, scope, query)
    if max_days is not None and (compared.end - compared.start).days >= max_days:
        message = f"Evidence covers at most {max_days} business days in each period."
        raise ApiError(422, "evidence_period_too_long", message)
    before = _sales(session, compared, query, "compared", hour_of_day=hour_of_day)
    after = _sales(session, explained, query, "explained", hour_of_day=hour_of_day)
    dish_ids = {dish for sale in before + after for dish in sale.dishes}
    dish = db.MenuItem
    names = dict(
        session.execute(
            select(dish.id, dish.name).where(
                dish.restaurant_id == scope.restaurant_id, dish.id.in_(sorted(dish_ids))
            )
        ).all()
    )

    def label(key: str) -> str:
        return _change_label(key, names)

    rows, explained = [], set()
    first, last = periods.show(compared.start), periods.show(compared.end)
    notes.append(f"Compared with {first if first == last else f'{first} to {last}'}.")
    if periods.COMPARE_SAME_TIME in defaults:
        clock = scope.now.astimezone(ZoneInfo(scope.timezone)).strftime("%H:%M")
        notes.append(f"Both periods are counted up to {clock} (restaurant time) on their last day.")
    for currency, found in change.explain_each(before, after, query.limit, label).items():
        total = _moved(found.before, found.after, currency)
        if found.before:
            total.append(measure("change_percent", _percent(found.change, found.before), "percent"))
        rows.append(MetricRow(label="Net sales", key=f"total:{currency}", measures=total))
        for part in found.contributors:
            share = _percent(part.change, found.change)
            figures = _moved(part.before, part.after, currency) + [
                measure("share_of_change_percent", share, "percent"),
                measure("points", _percent(part.change, found.before), "points"),
            ]
            key = f"{part.key}:{currency}"
            rows.append(MetricRow(label=label(part.key), key=key, measures=figures))
        explained.add("yes" if found.contributors else "no")
        if found.reason:
            cause = "the data does not show a single cause for the change"
            notes.append(f"{currency}: {cause} ({found.reason}).")
    sales = before + after if compared.start < scope.start else after + before
    span = {"start_date": compared.start.isoformat(), "end_date": compared.end.isoformat()}
    filters = _channel(query) | {
        "compared_with": f"{span['start_date']}..{span['end_date']}",
        "explained": explained.pop() if len(explained) == 1 else "partly" if explained else "no",
        "limit": str(query.limit),
    }
    ids = [sale.id for sale in sales]
    outcome = Outcome(rows, ids, filters, _CHANGE_NOTES + notes, defaults, {"compare_to": span})
    outcome.counted = reported if reported != scope else None
    return Change(outcome, compared, sales)


def sales_change(session: Session, scope: Scope, query: s.SalesChangeQuery) -> Outcome:
    return explain_change(session, scope, query).outcome


_WASTE_MISSING = "Food waste is not recorded yet. There are no measured amounts to compare."
_OPERATING_SOURCES = {
    "food_cost": (
        "food_cost_order",
        (
            "orders",
            "order_items",
            "stock_movements",
            "stock_processed_order_lines",
            "ingredients",
            "ingredient_cost_changes",
        ),
    ),
    "waiting_time": (
        "served_order_line",
        ("orders", "order_items", "order_item_status_events", "kitchen_stations"),
    ),
    "waste": ("waste", ()),
}


def measured_change(
    session: Session, scope: Scope, query: s.OperatingChangeQuery
) -> tuple[Outcome, cost_waste_change.FoodCostChange | waiting_change.WaitingChange | None]:
    """Compute both the displayed comparison and the records it can open."""
    newer, older, reported, defaults, notes = _compared(session, scope, query)
    span = {"start_date": older.start.isoformat(), "end_date": older.end.isoformat()}
    filters = _channel(query) | {
        "compared_with": f"{span['start_date']}..{span['end_date']}",
        "limit": str(query.limit),
        "explained": "no",
        "figure": query.figure,
    }
    if periods.COMPARE_SAME_TIME in defaults:
        clock = scope.now.astimezone(ZoneInfo(scope.timezone)).strftime("%H:%M")
        notes.append(f"Both periods are counted up to {clock} (restaurant time) on their last day.")
    outcome = Outcome(
        [],
        [],
        filters,
        notes,
        defaults,
        {"compare_to": span},
        reported,
    )
    if query.figure == "waste":
        outcome.unavailable_reason = _WASTE_MISSING
        return outcome, None
    if query.figure == "food_cost":
        comparison = cost_waste_change.explain(
            session, older, newer, channel=query.channel, limit=query.limit
        )
        ids = [order.id for order in comparison.orders]
        outcome.notes.extend(cost_waste_change.NOTES)
        if comparison.zero_usage_lines:
            outcome.notes.append(
                f"Processed order lines with no ingredient deductions (zero cost): "
                f"{comparison.zero_usage_lines}."
            )
    else:
        comparison = waiting_change.compare(session, newer, older, query.channel, query.limit)
        ids = [sample.id for sample in comparison.samples]
        outcome.notes.extend(waiting_change.NOTES)
    outcome.rows = comparison.rows
    outcome.record_ids = ids if comparison.rows else []
    outcome.filters["explained"] = "yes" if comparison.explained else "no"
    if comparison.reason:
        outcome.notes.append(comparison.reason)
        if not comparison.rows:
            outcome.unavailable_reason = comparison.reason
    return outcome, comparison


def _measured_outcome(session: Session, scope: Scope, query: s.OperatingChangeQuery) -> Outcome:
    return measured_change(session, scope, query)[0]


@dataclass(frozen=True)
class Metric:
    query: type[s.RequestModel]
    compute: Callable[[Session, Scope, Any], Outcome]
    tables: tuple[str, ...]
    record_kind: str
    empty: str
    # Used instead of `empty` when a filter was set: it may be what excluded every row.
    empty_filtered: str = ""

    def source(self, query: s.MetricQuery) -> tuple[str, tuple[str, ...]]:
        if isinstance(query, s.OperatingChangeQuery):
            return _OPERATING_SOURCES[query.figure]
        return self.record_kind, self.tables

    def unavailable(self, query: Any) -> str:
        channel = getattr(query, "channel", None)
        if channel is None or not self.empty_filtered:
            return self.empty
        return self.empty_filtered.format(filter=f"channel = {channel.value}")


_SALES = ("orders", "order_items", "order_discounts")
_NO_ORDERS = "No orders were placed in this period."
_NO_MATCH = "No orders matched the filter {filter} in this period."
METRICS = {
    "sales_summary": Metric(
        s.SalesSummaryQuery, sales_summary, _SALES, "order", _NO_ORDERS, _NO_MATCH
    ),
    "sales_breakdown": Metric(
        s.SalesBreakdownQuery, sales_breakdown, _SALES, "order", _NO_ORDERS, _NO_MATCH
    ),
    "top_dishes": Metric(
        s.TopDishesQuery,
        top_dishes,
        ("orders", "order_items", "menu_items"),
        "order_item",
        "No dishes were sold in this period.",
        "No dishes were sold in orders matching the filter {filter} in this period.",
    ),
    "sold_out_time": Metric(
        s.SoldOutTimeQuery,
        sold_out_time,
        ("menu_item_unavailability", "menu_items"),
        "unavailability_period",
        "No dish was marked sold out in this period.",
    ),
    "sales_change": Metric(
        s.SalesChangeQuery,
        sales_change,
        (*_SALES, "menu_items"),
        "order",
        "No orders were placed in either period.",
        "No orders matched the filter {filter} in either period.",
    ),
    "operating_change": Metric(
        s.OperatingChangeQuery,
        _measured_outcome,
        (),
        "comparison",
        "There is insufficient recorded data to compare both periods.",
    ),
}


def parse_query(name: str, arguments: dict[str, Any]) -> Any:
    """Validate a tool call: a known metric plus its arguments. A restaurant is rejected."""
    if name not in METRICS:
        raise ApiError(422, "metric_unknown", f"There is no metric called {name!r}.")
    return METRICS[name].query.model_validate({**arguments, "metric": name})


def restaurant_context(session: Session, restaurant_id: UUID) -> Any:
    """Read the restaurant's timezone, current instant and business date."""
    row = session.execute(_CONTEXT, {"restaurant_id": restaurant_id}).one_or_none()
    if row is None:
        raise ApiError(404, "restaurant_not_found", "Restaurant was not found.")
    return row


_restaurant = restaurant_context


def _parameters(model: type[s.RequestModel]) -> dict[str, Any]:
    schema = model.model_json_schema()
    schema["properties"].pop("metric")
    schema["required"].remove("metric")
    if not schema["required"]:
        del schema["required"]
    return schema


def catalog(session: Session, restaurant_id: UUID) -> s.MetricCatalog:
    restaurant = _restaurant(session, restaurant_id)
    specs = [
        s.MetricSpec(
            name=name, description=metric.query.__doc__ or "", parameters=_parameters(metric.query)
        )
        for name, metric in METRICS.items()
    ]
    return s.MetricCatalog(today=restaurant.today, timezone=restaurant.timezone, metrics=specs)


def business_window(
    session: Session, start: date, end: date, timezone: str
) -> tuple[Any, Any]:
    """The instants business days ``start`` to ``end`` begin and end (04:00 to 04:00)."""
    bounds = {"start": start, "end": end, "tz": timezone}
    starts_at, ends_at = session.execute(_WINDOW, bounds).one()
    return starts_at, ends_at


_window = business_window


def resolve_scope(session: Session, restaurant_id: UUID, query: Any) -> tuple[Any, Any, Scope]:
    """Shared business-date, timezone and clipping bounds for metrics and evidence."""
    restaurant = _restaurant(session, restaurant_id)
    period = periods.resolve(query.period, restaurant.today)
    starts_at, ends_at = _window(session, period.start, period.end, restaurant.timezone)
    scope = Scope(
        restaurant_id,
        restaurant.timezone,
        restaurant.now,
        period.start,
        period.end,
        starts_at,
        ends_at,
        restaurant.today,
    )
    return restaurant, period, scope


def run(session: Session, restaurant_id: UUID, query: Any) -> s.MetricResult:
    """Compute one metric for the authorized restaurant."""
    restaurant, period, scope = resolve_scope(session, restaurant_id, query)
    metric = METRICS[query.metric]
    record_kind, tables = metric.source(query)
    outcome = metric.compute(session, scope, query)
    ids = [str(record_id) for record_id in outcome.record_ids]
    used = outcome.counted or scope  # the dates and instants actually counted
    dates = {"start_date": used.start.isoformat(), "end_date": used.end.isoformat()}
    description = period.description
    if used.end != period.end:
        description += f"; counted {periods.show(used.start)} to {periods.show(used.end)}"
    description += f" (business days run {ROLLOVER} to {ROLLOVER} {scope.timezone})"
    missing = s.Unavailable(
        code="no_data", message=outcome.unavailable_reason or metric.unavailable(query)
    )
    return s.MetricResult(
        metric=query.metric,
        status="ok" if outcome.rows else "unavailable",
        unavailable=None if outcome.rows else missing,
        interpretation=s.Interpretation(
            restaurant_id=restaurant_id,
            restaurant_name=restaurant.name,
            timezone=scope.timezone,
            period=s.PeriodUsed(
                start_date=used.start,
                end_date=used.end,
                starts_at=used.starts_at,
                ends_at=used.ends_at,
                description=description,
            ),
            filters=outcome.filters,
            defaults_applied=period.defaults + outcome.defaults,
            notes=period.notes + outcome.notes,
        ),
        rows=outcome.rows,
        evidence=s.Evidence(
            tables=list(tables),
            record_kind=record_kind,
            record_count=len(ids),
            record_ids=ids[: s.MAX_EVIDENCE_IDS],
            ids_truncated=len(ids) > s.MAX_EVIDENCE_IDS,
            recompute=query.model_dump(mode="json", exclude_none=True)
            | {"period": dates}
            | outcome.recompute,
        ),
    )
