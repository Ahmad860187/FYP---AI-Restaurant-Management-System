"""The catalog of safe metric functions behind owner questions (SCRUM-65, part 1).

Each metric runs fixed queries over the signed-in restaurant's rows only, computes
exact Decimal figures per currency (USD and LBP are never added together) and returns
the interpretation it used plus the evidence behind it. Nothing here calls a language
model or builds SQL from text; a later model may only choose a metric and parameters.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Select, Text, and_, cast, extract, func, or_, select, text
from sqlalchemy.orm import Session

from app import models as db
from app.errors import ApiError
from app.insights import periods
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


@dataclass
class Outcome:
    rows: list[MetricRow]
    record_ids: list[UUID]
    filters: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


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


@dataclass(frozen=True)
class Metric:
    query: type[s.RequestModel]
    compute: Callable[[Session, Scope, Any], Outcome]
    tables: tuple[str, ...]
    record_kind: str
    empty: str
    # Used instead of `empty` when a filter was set: it may be what excluded every row.
    empty_filtered: str = ""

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
}


def parse_query(name: str, arguments: dict[str, Any]) -> Any:
    """Validate a tool call: a known metric plus its arguments. A restaurant is rejected."""
    if name not in METRICS:
        raise ApiError(422, "metric_unknown", f"There is no metric called {name!r}.")
    return METRICS[name].query.model_validate({**arguments, "metric": name})


def _restaurant(session: Session, restaurant_id: UUID) -> Any:
    row = session.execute(_CONTEXT, {"restaurant_id": restaurant_id}).one_or_none()
    if row is None:
        raise ApiError(404, "restaurant_not_found", "Restaurant was not found.")
    return row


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


def resolve_scope(session: Session, restaurant_id: UUID, query: Any) -> tuple[Any, Any, Scope]:
    """Shared business-date, timezone and clipping bounds for metrics and evidence."""
    restaurant = _restaurant(session, restaurant_id)
    period = periods.resolve(query.period, restaurant.today)
    bounds = {"start": period.start, "end": period.end, "tz": restaurant.timezone}
    starts_at, ends_at = session.execute(_WINDOW, bounds).one()
    scope = Scope(
        restaurant_id,
        restaurant.timezone,
        restaurant.now,
        period.start,
        period.end,
        starts_at,
        ends_at,
    )
    return restaurant, period, scope


def run(session: Session, restaurant_id: UUID, query: Any) -> s.MetricResult:
    """Compute one metric for the authorized restaurant."""
    restaurant, period, scope = resolve_scope(session, restaurant_id, query)
    metric = METRICS[query.metric]
    outcome = metric.compute(session, scope, query)
    ids = [str(record_id) for record_id in outcome.record_ids]
    dates = {"start_date": period.start.isoformat(), "end_date": period.end.isoformat()}
    description = (
        f"{period.description} (business days run {ROLLOVER} to {ROLLOVER} {scope.timezone})"
    )
    missing = s.Unavailable(code="no_data", message=metric.unavailable(query))
    return s.MetricResult(
        metric=query.metric,
        status="ok" if outcome.rows else "unavailable",
        unavailable=None if outcome.rows else missing,
        interpretation=s.Interpretation(
            restaurant_id=restaurant_id,
            restaurant_name=restaurant.name,
            timezone=scope.timezone,
            period=s.PeriodUsed(
                start_date=period.start,
                end_date=period.end,
                starts_at=scope.starts_at,
                ends_at=scope.ends_at,
                description=description,
            ),
            filters=outcome.filters,
            defaults_applied=period.defaults,
            notes=period.notes + outcome.notes,
        ),
        rows=outcome.rows,
        evidence=s.Evidence(
            tables=list(metric.tables),
            record_kind=metric.record_kind,
            record_count=len(ids),
            record_ids=ids[: s.MAX_EVIDENCE_IDS],
            ids_truncated=len(ids) > s.MAX_EVIDENCE_IDS,
            recompute=query.model_dump(mode="json", exclude_none=True) | {"period": dates},
        ),
    )
