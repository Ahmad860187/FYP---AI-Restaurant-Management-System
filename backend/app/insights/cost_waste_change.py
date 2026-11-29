"""Explain recorded ingredient costs for sold dishes using historical stock deductions."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, func, or_, select, true
from sqlalchemy.orm import Session

from app import models as db
from app.insights.change import (
    MIN_CHANGE_PERCENT,
    MIN_ORDERS,
    MIN_SHARE_PERCENT,
    SMALL_CHANGE,
    TOO_FEW_ORDERS,
    Contributor,
    PeriodName,
    stands_out,
)
from app.schemas.insights import Measure, MetricRow
from app.schemas.orders import OrderChannel

if TYPE_CHECKING:
    from app.insights.metrics import Scope

NOTES = [
    "Food cost here is the recorded ingredient cost of sold dishes, calculated from stock "
    "deductions multiplied by the ingredient unit cost in effect when each order was placed.",
    "For an ingredient with no recorded price change, its recorded unit cost is used from "
    "the ingredient's creation onward. Orders missing stock usage or a historical unit cost "
    "make the comparison unavailable.",
    "Contributor amounts show which ingredients account for the change. They reflect both "
    "usage and price, and exclude purchases, waste and overhead.",
]


@dataclass(frozen=True)
class CostUsage:
    key: str
    movement_id: int
    name: str
    quantity: Decimal
    unit: str
    unit_cost: Decimal
    cost_change_id: int | None
    cost_basis: str
    amount: Decimal

    def evidence(self) -> dict[str, Any]:
        return {
            "stock_movement_id": self.movement_id,
            "ingredient": self.name,
            "quantity": format(self.quantity, "f"),
            "unit": self.unit,
            "unit_cost": format_money(self.unit_cost),
            "ingredient_cost_change_id": self.cost_change_id,
            "cost_basis": self.cost_basis,
            "amount": format_money(self.amount),
        }


@dataclass
class CostOrder:
    id: UUID
    period: PeriodName
    currency: str
    channel: str
    created_at: datetime
    business_date: date
    display_number: int
    parts: dict[str, Decimal] = field(default_factory=dict)
    usage: list[CostUsage] = field(default_factory=list)

    @property
    def total(self) -> Decimal:
        return sum(self.parts.values(), Decimal(0))


@dataclass
class FoodCostChange:
    rows: list[MetricRow] = field(default_factory=list)
    orders: list[CostOrder] = field(default_factory=list)
    reason: str | None = None
    zero_usage_lines: int = 0

    @property
    def explained(self) -> bool:
        return len(self.rows) > 1

    def evidence(
        self, contributor: str | None, timezone: ZoneInfo
    ) -> list[tuple[UUID, dict[str, Any]]]:
        key, _, currency = (contributor or "total:").rpartition(":")
        return [
            (
                order.id,
                {
                    "period": order.period,
                    "order_id": order.id,
                    "display_number": order.display_number,
                    "channel": order.channel,
                    "business_date": order.business_date,
                    "created_at": order.created_at.astimezone(timezone).isoformat(),
                    "contributor_amount": format_money(
                        order.total if key == "total" else order.parts[key]
                    ),
                    "currency": order.currency,
                    "ingredient_costs": [
                        usage.evidence()
                        for usage in order.usage
                        if key == "total" or usage.key == key
                    ],
                },
            )
            for order in self.orders
            if (not currency or order.currency == currency)
            and (key == "total" or key in order.parts)
        ]


def format_money(amount: Decimal) -> str:
    """Keep full ledger precision so source contributions sum back to the reported total."""
    whole, _, fraction = format(amount, "f").partition(".")
    return f"{whole}.{fraction.rstrip('0').ljust(2, '0')}"


def _in_period(scope: "Scope"):
    order = db.Order
    return and_(
        order.business_date.between(scope.start, scope.end),
        order.created_at >= scope.starts_at,
        order.created_at < scope.ends_at,
    )


def _cost_rows(
    session: Session, compared: "Scope", explained: "Scope", channel: OrderChannel | None
):
    order, item, movement = db.Order, db.OrderItem, db.StockMovement
    ingredient, history = db.Ingredient, db.IngredientCostChange
    processed = db.StockProcessedOrderLine
    history_where = (
        history.restaurant_id == ingredient.restaurant_id,
        history.ingredient_id == ingredient.id,
    )
    previous = (
        select(history.id, history.new_unit_cost.label("unit_cost"))
        .where(*history_where, history.changed_at < order.created_at)
        .order_by(history.changed_at.desc(), history.id.desc())
        .limit(1)
        .correlate(order, ingredient)
        .lateral("previous_cost")
    )
    following = (
        select(history.id, history.old_unit_cost.label("unit_cost"))
        # The cost at the boundary is the pre-change value, as in recipes._Costing.
        .where(*history_where, history.changed_at >= order.created_at)
        .order_by(history.changed_at, history.id)
        .limit(1)
        .correlate(order, ingredient)
        .lateral("following_cost")
    )
    # With no change history, the current unit cost is the original recorded cost.
    unit_cost = func.coalesce(previous.c.unit_cost, following.c.unit_cost, ingredient.unit_cost)
    cost = case((ingredient.created_at <= order.created_at, -movement.quantity * unit_cost))
    earlier, later = _in_period(compared), _in_period(explained)
    query = (
        select(
            order.id.label("order_id"),
            case((earlier, "compared"), else_="explained").label("period"),
            order.channel,
            order.created_at,
            order.business_date,
            order.display_number,
            ingredient.id.label("ingredient_id"),
            ingredient.name,
            ingredient.currency,
            order.currency.label("order_currency"),
            processed.order_item_id.is_not(None).label("stock_processed"),
            ingredient.base_unit,
            movement.id.label("movement_id"),
            (-movement.quantity).label("quantity"),
            unit_cost.label("unit_cost"),
            func.coalesce(previous.c.id, following.c.id).label("cost_change_id"),
            case(
                (previous.c.id.is_not(None), "new_unit_cost"),
                (following.c.id.is_not(None), "old_unit_cost"),
                else_="ingredient_unit_cost",
            ).label("cost_basis"),
            cost.label("cost"),
        )
        .select_from(order)
        .outerjoin(item, and_(item.restaurant_id == order.restaurant_id, item.order_id == order.id))
        .outerjoin(
            processed,
            and_(processed.restaurant_id == item.restaurant_id, processed.order_item_id == item.id),
        )
        .outerjoin(
            movement,
            and_(
                movement.restaurant_id == item.restaurant_id,
                movement.order_item_id == item.id,
                movement.kind == "sale",
            ),
        )
        .outerjoin(
            ingredient,
            and_(
                ingredient.restaurant_id == movement.restaurant_id,
                ingredient.id == movement.ingredient_id,
            ),
        )
        .outerjoin(previous, true())
        .outerjoin(following, true())
        .where(order.restaurant_id == explained.restaurant_id, or_(earlier, later))
        .order_by(order.created_at, order.id, item.id, movement.id)
    )
    if channel:
        query = query.where(order.channel == channel.value)
    return session.execute(query)


def _figures(part: Contributor, currency: str) -> list[Measure]:
    return [
        Measure(name=name, value=format_money(amount), unit=currency)
        for name, amount in zip(
            ("before", "after", "change"), (part.before, part.after, part.change), strict=True
        )
    ]


def _rank(parts: list[Contributor], total: Contributor, limit: int, names: dict[str, str]):
    ranked = sorted(parts, key=lambda part: (-abs(part.change), names[part.key], part.key))
    movers = [part for part in ranked if part.change * total.change > 0]
    if not movers or movers[0].change * 100 / total.change < MIN_SHARE_PERCENT:
        return []
    if len(parts) > 1 and not stands_out(movers[0], total.change, total.before):
        return []
    movers = [
        part for part in movers if len(parts) == 1 or stands_out(part, total.change, total.before)
    ][:limit]
    counters = [
        part
        for part in ranked
        if part.change * total.change < 0
        and abs(part.change) * 100 >= MIN_SHARE_PERCENT * abs(total.change)
    ][:limit]
    return [*movers, *counters]


def explain(
    session: Session,
    compared: "Scope",
    explained: "Scope",
    *,
    limit: int,
    channel: OrderChannel | None = None,
) -> FoodCostChange:
    """Compare matched windows without treating missing historical deductions as zero."""
    orders: dict[UUID, CostOrder] = {}
    names: dict[str, str] = {}
    zero_usage_lines = 0
    for row in _cost_rows(session, compared, explained, channel):
        no_usage = row.movement_id is None and row.stock_processed
        if row.cost is None and not no_usage:
            return FoodCostChange(
                reason="Ingredient stock usage or its historical cost is missing for sold dishes."
            )
        order = orders.get(row.order_id)
        if order is None:
            order = orders[row.order_id] = CostOrder(
                row.order_id,
                row.period,
                row.order_currency if no_usage else row.currency,
                row.channel,
                row.created_at,
                row.business_date,
                row.display_number,
            )
        if no_usage:
            zero_usage_lines += 1
            continue
        key = f"ingredient:{row.ingredient_id}"
        order.parts[key] = order.parts.get(key, Decimal(0)) + row.cost
        order.usage.append(
            CostUsage(
                key,
                row.movement_id,
                row.name,
                row.quantity,
                row.base_unit,
                row.unit_cost,
                row.cost_change_id,
                row.cost_basis,
                row.cost,
            )
        )
        names[key] = row.name

    before = [order for order in orders.values() if order.period == "compared"]
    after = [order for order in orders.values() if order.period == "explained"]
    if not before or not after:
        return FoodCostChange(reason="Both periods need sales with recorded ingredient usage.")

    currency = after[0].currency  # Ingredient costs share their restaurant's menu currency.
    totals = Contributor(
        "total", sum(order.total for order in before), sum(order.total for order in after)
    )
    totals_row = MetricRow(
        label="Recorded ingredient cost of sold dishes",
        key=f"total:{currency}",
        measures=_figures(totals, currency),
    )
    result = FoodCostChange([totals_row], list(orders.values()), zero_usage_lines=zero_usage_lines)
    if min(len(before), len(after)) < MIN_ORDERS:
        result.reason = TOO_FEW_ORDERS
    elif totals.before <= 0:
        result.reason = "no earlier ingredient cost to compare with"
    elif abs(totals.change) * 100 < MIN_CHANGE_PERCENT * totals.before:
        result.reason = SMALL_CHANGE
    if result.reason:
        return result

    amounts: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for index, bucket in enumerate((before, after)):
        for order in bucket:
            for key, amount in order.parts.items():
                amounts[key][index] += amount
    parts = [Contributor(key, old, new) for key, (old, new) in amounts.items()]
    for part in _rank(parts, totals, limit, names):
        measures = _figures(part, currency)
        shares = (part.change * 100 / totals.change).quantize(Decimal("0.01"), ROUND_HALF_UP)
        measures.append(
            Measure(name="share_of_change_percent", value=format(shares, "f"), unit="percent")
        )
        result.rows.append(
            MetricRow(label=names[part.key], key=f"{part.key}:{currency}", measures=measures)
        )
    if not result.explained:
        result.reason = "no ingredient stands out in the recorded cost change"
    return result
