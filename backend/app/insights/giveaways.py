"""What the restaurant gave away, in money (SCRUM-93).

Only discounts are recorded today (``order_discounts``, US-003a), so they are the only
category with a figure. Voids, comps and refunds have no records yet and are reported as
not recorded, never as zero. A discount belongs to the business day of its order, the
same rule as the ``sales_summary`` metric, so the two always agree.

Not broken down by shift (no shift model), by item (a discount is on the whole order) or
by employee (waits for SCRUM-95, findings about an employee stated fairly).
"""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import Select, and_, func, select
from sqlalchemy.orm import Session

from app.models import DiscountReason, Order, OrderDiscount, OrderItem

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
class CurrencyTotal:
    currency: str
    orders: int  # every order in the period, discounted or not
    gross_sales: Decimal  # order lines before discounts
    reasons: list[ReasonTotal]  # largest amount first

    @property
    def discounts(self) -> Decimal:
        return sum((reason.amount for reason in self.reasons), Decimal(0))


def share(amount: Decimal, gross_sales: Decimal) -> Decimal | None:
    """Percentage of gross sales, rounded half up to 0.01; None when nothing was sold."""
    if gross_sales == 0:
        return None
    return (amount * 100 / gross_sales).quantize(PERCENT_STEP, ROUND_HALF_UP)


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
    session: Session, restaurant_id: uuid.UUID, start: date, end: date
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
    return [
        CurrencyTotal(currency, orders, gross, reasons.get(currency, []))
        for currency, orders, gross in sales
    ]


@dataclass(frozen=True)
class DiscountPage:
    count: int
    amounts: dict[str, Decimal]  # sum of every matching discount, per currency
    rows: list[tuple[OrderDiscount, Order]]  # one page, by order time, then when applied


def discounts(
    session: Session,
    restaurant_id: uuid.UUID,
    start: date,
    end: date,
    *,
    reason_id: uuid.UUID | None = None,
    offset: int = 0,
    limit: int = 50,
) -> DiscountPage:
    """The discounts behind a figure of ``totals``, with their sum over all pages."""

    def matching(query: Select) -> Select:
        query = _in_period(_discounts_of_orders(query), restaurant_id, start, end)
        return query if reason_id is None else query.where(OrderDiscount.reason_id == reason_id)

    sums = session.execute(
        matching(
            select(OrderDiscount.currency, func.count(), func.sum(OrderDiscount.amount))
        ).group_by(OrderDiscount.currency)
    ).all()
    rows = session.execute(
        matching(select(OrderDiscount, Order))
        .order_by(Order.created_at, OrderDiscount.created_at, OrderDiscount.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return DiscountPage(
        count=sum(count for _, count, _ in sums),
        amounts={currency: total for currency, _, total in sorted(sums)},
        rows=[(discount, order) for discount, order in rows],
    )
