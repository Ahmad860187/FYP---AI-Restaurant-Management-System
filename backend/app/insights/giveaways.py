"""What the restaurant gave away, in money (SCRUM-93).

Only discounts are recorded today (``order_discounts``, US-003a), so they are the only
category with a figure. Voids, comps and refunds have no records yet and are reported as
not recorded, never as zero. A discount belongs to the business day of its order, the
same rule as the ``sales_summary`` metric, so the two always agree.

By service: a discount counts in the service of its order's local time (morning 04:00 to
12:00, lunch 12:00 to 17:00, evening 17:00 to 04:00, ``app.service_periods``). By item: a
discount is on the whole order, so it is split over the order's lines in proportion to
their value (``allocate``). Not broken down by employee (waits for SCRUM-95, findings
about an employee stated fairly).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import Select, Text, and_, case, cast, extract, func, select
from sqlalchemy.orm import Session

from app.insights.metrics import CENT
from app.models import (
    DiscountReason,
    MenuItem,
    Order,
    OrderDiscount,
    OrderItem,
    OrderItemStatusEvent,
)
from app.service_periods import START_HOURS, Part

PERCENT_STEP = Decimal("0.01")
NOT_RECORDED = ("voids", "comps", "refunds")


@dataclass(frozen=True)
class ReasonTotal:
    reason_id: uuid.UUID
    reason_label: str  # the reason's name today; each discount keeps its recorded label
    amount: Decimal
    discounts: int
    orders: int


@dataclass(frozen=True)
class ServiceTotal:
    service: Part
    amount: Decimal
    discounts: int
    orders: int


@dataclass(frozen=True)
class ItemTotal:
    menu_item_id: uuid.UUID | None  # None: discounts on orders with no line value
    item_label: str  # the dish's name today
    amount: Decimal
    lines: int  # order lines that received a share
    orders: int


@dataclass(frozen=True)
class CurrencyTotal:
    currency: str
    orders: int  # every order in the period, discounted or not
    gross_sales: Decimal  # order lines before discounts
    reasons: list[ReasonTotal]  # largest amount first
    services: list[ServiceTotal]  # always morning, lunch, evening
    items: list[ItemTotal]  # largest amount first, "not allocated" last

    @property
    def discounts(self) -> Decimal:
        return sum((reason.amount for reason in self.reasons), Decimal(0))


def share(amount: Decimal, gross_sales: Decimal) -> Decimal | None:
    """Percentage of gross sales, rounded half up to 0.01; None when nothing was sold."""
    if gross_sales == 0:
        return None
    return (amount * 100 / gross_sales).quantize(PERCENT_STEP, ROUND_HALF_UP)


UNALLOCATED_LABEL = "Not allocated"


def allocate(amount: Decimal, weights: Sequence[Decimal]) -> list[Decimal] | None:
    """Split ``amount`` over ``weights`` in proportion, in whole cents, summing exactly.

    Each share is the floor of its exact part; the cents left over (fewer than the number
    of weights) go one each to the largest remainders, ties to the earlier weight. None
    when the weights add up to zero, as there is nothing to be proportional to.
    """
    units = int(amount / CENT)
    if Decimal(units) * CENT != amount:
        raise ValueError(f"{amount} is not a whole number of cents")
    values = [int(weight / CENT) for weight in weights]
    total = sum(values)
    if total <= 0:
        return None
    floors = [units * value // total for value in values]
    remainders = [units * value % total for value in values]
    left = units - sum(floors)
    for index in sorted(range(len(values)), key=lambda i: (-remainders[i], i))[:left]:
        floors[index] += 1
    return [Decimal(share) * CENT for share in floors]


def service_of_order(timezone: str):
    """The service an order's local time falls in, start inclusive and end exclusive.

    Hours before the first start (00:00 to 03:59) are the last service of the previous
    business day, which is already the order's business date.
    """
    hour = extract("hour", func.timezone(cast(timezone, Text), Order.created_at))
    latest_first = sorted(START_HOURS.items(), key=lambda item: item[1], reverse=True)
    return case(*((hour >= start, part) for part, start in latest_first), else_=latest_first[0][0])


def _in_period(query: Select, restaurant_id: uuid.UUID, start: date, end: date) -> Select:
    return query.where(
        Order.restaurant_id == restaurant_id, Order.business_date.between(start, end)
    )


def _discounts_of_orders(query: Select) -> Select:
    """Tenant-safe join from discounts to their orders."""
    return query.join(
        Order,
        and_(
            Order.restaurant_id == OrderDiscount.restaurant_id,
            Order.id == OrderDiscount.order_id,
        ),
    )


def totals(
    session: Session, restaurant_id: uuid.UUID, start: date, end: date, timezone: str
) -> list[CurrencyTotal]:
    """One entry per currency that has orders in the business days ``start`` to ``end``.

    A reason is one row whatever it was called when each discount was applied, so the
    row and ``discounts(reason_id=…)`` always count the same records.
    """

    line_total = (
        select(func.coalesce(func.sum(OrderItem.unit_price * OrderItem.quantity), 0))
        .where(OrderItem.restaurant_id == Order.restaurant_id, OrderItem.order_id == Order.id)
        .scalar_subquery()
    )
    sales = session.execute(
        _in_period(
            select(Order.currency, func.count(), func.coalesce(func.sum(line_total), 0)),
            restaurant_id,
            start,
            end,
        )
        .group_by(Order.currency)
        .order_by(Order.currency)
    ).all()
    amount = func.sum(OrderDiscount.amount)
    reasons: dict[str, list[ReasonTotal]] = {}
    for currency, reason_id, label, total, discounts, orders in session.execute(
        _in_period(
            _discounts_of_orders(
                select(
                    OrderDiscount.currency,
                    OrderDiscount.reason_id,
                    DiscountReason.label,
                    amount,
                    func.count(),
                    func.count(OrderDiscount.order_id.distinct()),
                )
            ).join(
                DiscountReason,
                and_(
                    DiscountReason.restaurant_id == OrderDiscount.restaurant_id,
                    DiscountReason.id == OrderDiscount.reason_id,
                ),
            ),
            restaurant_id,
            start,
            end,
        )
        .group_by(OrderDiscount.currency, OrderDiscount.reason_id, DiscountReason.label)
        .order_by(amount.desc(), DiscountReason.label, OrderDiscount.reason_id)
    ):
        reasons.setdefault(currency, []).append(
            ReasonTotal(reason_id, label, total, discounts, orders)
        )
    service = service_of_order(timezone)
    by_service: dict[tuple[str, str], ServiceTotal] = {}
    for currency, part, total, discounts, orders in session.execute(
        _in_period(
            _discounts_of_orders(
                select(
                    OrderDiscount.currency,
                    service,
                    func.sum(OrderDiscount.amount),
                    func.count(),
                    func.count(OrderDiscount.order_id.distinct()),
                )
            ),
            restaurant_id,
            start,
            end,
        ).group_by(OrderDiscount.currency, service)
    ):
        by_service[currency, part] = ServiceTotal(part, total, discounts, orders)
    items = _item_totals(item_shares(session, restaurant_id, start, end))
    return [
        CurrencyTotal(
            currency,
            orders,
            gross,
            reasons.get(currency, []),
            [
                by_service.get((currency, part), ServiceTotal(part, Decimal(0), 0, 0))
                for part in START_HOURS
            ],
            items.get(currency, []),
        )
        for currency, orders, gross in sales
    ]


@dataclass(frozen=True)
class DiscountPage:
    count: int
    amounts: dict[str, Decimal]  # sum of every matching discount, per currency
    rows: list[tuple[OrderDiscount, Order, Part]]  # one page: order time, then when applied


def discounts(
    session: Session,
    restaurant_id: uuid.UUID,
    start: date,
    end: date,
    timezone: str,
    *,
    reason_id: uuid.UUID | None = None,
    service: Part | None = None,
    offset: int = 0,
    limit: int = 50,
) -> DiscountPage:
    """The discounts behind a figure of ``totals``, with their sum over all pages."""
    part = service_of_order(timezone)

    def matching(query: Select) -> Select:
        query = _in_period(_discounts_of_orders(query), restaurant_id, start, end)
        if reason_id is not None:
            query = query.where(OrderDiscount.reason_id == reason_id)
        return query if service is None else query.where(part == service)

    sums = session.execute(
        matching(
            select(OrderDiscount.currency, func.count(), func.sum(OrderDiscount.amount))
        ).group_by(OrderDiscount.currency)
    ).all()
    rows = session.execute(
        matching(select(OrderDiscount, Order, part))
        .order_by(Order.created_at, OrderDiscount.created_at, OrderDiscount.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return DiscountPage(
        count=sum(count for _, count, _ in sums),
        amounts={currency: total for currency, _, total in sorted(sums)},
        rows=[(discount, order, service) for discount, order, service in rows],
    )


@dataclass(frozen=True)
class Line:
    id: uuid.UUID
    menu_item_id: uuid.UUID
    item_label: str  # the dish's name today
    quantity: int
    value: Decimal  # unit price times quantity, before discounts


@dataclass(frozen=True)
class ItemShare:
    discount: OrderDiscount
    order: Order
    line: Line | None  # None: the order's lines are worth nothing, so not allocated
    order_value: Decimal
    amount: Decimal


def _first_event():
    """The identity of a line's first status event: the order it was submitted in."""
    return (
        select(func.min(OrderItemStatusEvent.id))
        .where(
            OrderItemStatusEvent.restaurant_id == OrderItem.restaurant_id,
            OrderItemStatusEvent.order_item_id == OrderItem.id,
            OrderItemStatusEvent.from_status.is_(None),
        )
        .scalar_subquery()
    )


def item_shares(
    session: Session, restaurant_id: uuid.UUID, start: date, end: date
) -> list[ItemShare]:
    """Every discount of the period split over its order's lines (``allocate``).

    By order time, then when the discount was applied, then line order: the receipt's
    order (the line's first status event, as ``ordering._lines``), then when the line was
    added, then id. A share that rounds to zero is left out; a discount on an order
    whose lines are worth nothing is one share without a line.
    """
    found = session.execute(
        _in_period(
            select(OrderItem, MenuItem.name).join(
                Order,
                and_(
                    Order.restaurant_id == OrderItem.restaurant_id,
                    Order.id == OrderItem.order_id,
                ),
            ),
            restaurant_id,
            start,
            end,
        )
        .join(
            MenuItem,
            and_(
                MenuItem.restaurant_id == OrderItem.restaurant_id,
                MenuItem.id == OrderItem.menu_item_id,
            ),
        )
        .where(
            select(OrderDiscount.id)
            .where(
                OrderDiscount.restaurant_id == Order.restaurant_id,
                OrderDiscount.order_id == Order.id,
            )
            .exists()
        )
        .order_by(_first_event().nulls_last(), OrderItem.created_at, OrderItem.id)
    ).all()
    lines: dict[uuid.UUID, list[Line]] = {}
    for item, name in found:
        lines.setdefault(item.order_id, []).append(
            Line(item.id, item.menu_item_id, name, item.quantity, item.unit_price * item.quantity)
        )
    shares = []
    for discount, order in session.execute(
        _in_period(
            _discounts_of_orders(select(OrderDiscount, Order)), restaurant_id, start, end
        ).order_by(Order.created_at, OrderDiscount.created_at, OrderDiscount.id)
    ).all():
        order_lines = lines.get(order.id, [])
        value = sum((line.value for line in order_lines), Decimal(0))
        split = allocate(discount.amount, [line.value for line in order_lines])
        if split is None:
            shares.append(ItemShare(discount, order, None, value, discount.amount))
            continue
        shares.extend(
            ItemShare(discount, order, line, value, amount)
            for line, amount in zip(order_lines, split, strict=True)
            if amount
        )
    return shares


def _item_totals(shares: list[ItemShare]) -> dict[str, list[ItemTotal]]:
    grouped: dict[tuple[str, uuid.UUID | None], list[ItemShare]] = {}
    for item_share in shares:
        key = (item_share.discount.currency, item_share.line and item_share.line.menu_item_id)
        grouped.setdefault(key, []).append(item_share)
    result: dict[str, list[ItemTotal]] = {}
    for (currency, menu_item_id), group in grouped.items():
        result.setdefault(currency, []).append(
            ItemTotal(
                menu_item_id,
                group[0].line.item_label if group[0].line else UNALLOCATED_LABEL,
                sum((item_share.amount for item_share in group), Decimal(0)),
                len({item_share.line.id for item_share in group if item_share.line}),
                len({item_share.order.id for item_share in group}),
            )
        )
    for items in result.values():
        items.sort(
            key=lambda item: (
                item.menu_item_id is None,
                -item.amount,
                item.item_label,
                str(item.menu_item_id),
            )
        )
    return result
