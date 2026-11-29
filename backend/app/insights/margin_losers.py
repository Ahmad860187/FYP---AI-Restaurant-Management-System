"""Dishes losing the most margin (SCRUM-90, US-037a AC1).

A dish's margin is its menu price minus its recipe cost. The margin lost per dish is the
margin at the start of the period minus the margin at its end (now, if the period
includes today), with today's recipe at both instants, so only ingredient cost changes
(SCRUM-42) and menu price changes inside the period move it.
Dishes are ranked by margin lost per dish multiplied by how many were sold in the
period, highest first. Everything is exact ``Decimal`` computed from recorded rows: the
ingredient cost history, the menu price history and the order lines.

A dish whose cost or price is not known is never ranked, and never shown as a zero: it
is listed separately with the reason. Menu prices are never changed (no automatic
repricing); suggesting a price is SCRUM-91.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session

from app.models import (
    Ingredient,
    IngredientCostChange,
    MenuItem,
    MenuItemPrice,
    Order,
    OrderItem,
    Restaurant,
)
from app.recipes import dish_costs_since

UNRANKED_REASONS = ("no_recipe", "recipe_incomplete", "new_since_start", "no_price")
# A dish's cost is kept at the precision of ingredient costs, so every reported figure
# is exact and margin_lost_per_dish x units_sold reproduces margin_lost.
COST_STEP = Decimal("0.000001")


@dataclass(frozen=True)
class MarginLoser:
    menu_item_id: uuid.UUID
    name: str
    units_sold: int
    price_start: Decimal
    price_end: Decimal
    cost_start: Decimal  # one dish, rounded half up to COST_STEP
    cost_end: Decimal
    # The cost changes inside the compared window that the dish uses, with the
    # ingredient's name, oldest first.
    changes: list[tuple[IngredientCostChange, str]]

    @property
    def margin_lost_per_dish(self) -> Decimal:
        return (self.price_start - self.cost_start) - (self.price_end - self.cost_end)

    @property
    def margin_lost(self) -> Decimal:
        return self.margin_lost_per_dish * self.units_sold


@dataclass(frozen=True)
class Unranked:
    menu_item_id: uuid.UUID
    name: str
    reason: str  # one of UNRANKED_REASONS, the first that applies
    units_sold: int


@dataclass(frozen=True)
class MarginReport:
    currency: str
    compared_to: datetime  # the end of the comparison: the period's end, or now
    ranked: list[MarginLoser]
    unranked: list[Unranked]
    # Every dish whose margin is known, losing or not, by menu item (SCRUM-91).
    computed: dict[uuid.UUID, MarginLoser]


def _prices(session: Session, restaurant_id: uuid.UUID, currency: str, at: datetime | None):
    """Menu price of each item in effect just before ``at``, or the current one when
    ``at`` is None.

    "Just before" is the rule ingredient costs follow too (a change at ``at`` is not yet
    applied), so a price that starts exactly at a period's end, the next business day's
    rollover, belongs to the next day.
    """
    price = MenuItemPrice
    query = select(price.menu_item_id, price.amount).where(
        price.restaurant_id == restaurant_id, price.currency == currency
    )
    if at is None:
        query = query.where(price.valid_to.is_(None))
    else:
        query = query.where(
            price.valid_from < at, or_(price.valid_to.is_(None), price.valid_to >= at)
        )
    return dict(session.execute(query).all())


def _units_sold(query: Select, restaurant_id: uuid.UUID, start: date, end: date) -> Select:
    return (
        query.join(
            Order,
            and_(Order.restaurant_id == OrderItem.restaurant_id, Order.id == OrderItem.order_id),
        )
        .where(Order.restaurant_id == restaurant_id, Order.business_date.between(start, end))
        .group_by(OrderItem.menu_item_id)
    )


def report(
    session: Session,
    restaurant_id: uuid.UUID,
    start: date,
    end: date,
    starts_at: datetime,
    ends_at: datetime,
    *,
    compare_now: bool = False,
) -> MarginReport:
    """Dishes over the business days ``start`` to ``end``, which run ``starts_at`` to
    ``ends_at``. Prices and costs are compared at ``starts_at`` and at ``ends_at``, or now
    when the period has not ended. Ranked highest margin lost first; dishes with no loss
    or no sale are left out. ``compare_now`` compares with now even for a past period
    (a price suggestion is always about today's price).
    """
    now = session.scalar(select(func.now()))
    until = ends_at if ends_at <= now and not compare_now else None  # None: today's

    currency = session.scalar(
        select(Restaurant.menu_currency).where(Restaurant.id == restaurant_id)
    )
    change = IngredientCostChange
    window = [change.restaurant_id == restaurant_id, change.changed_at >= starts_at]
    if until is not None:
        window.append(change.changed_at < until)
    changes = session.execute(
        select(change, Ingredient.name)
        .join(
            Ingredient,
            and_(
                Ingredient.restaurant_id == change.restaurant_id,
                Ingredient.id == change.ingredient_id,
            ),
        )
        .where(*window)
        .order_by(change.changed_at, change.id)
    ).all()
    dishes = dish_costs_since(
        session, restaurant_id, starts_at, until, {item.ingredient_id for item, _ in changes}
    )
    prices_start = _prices(session, restaurant_id, currency, starts_at)
    prices_end = _prices(session, restaurant_id, currency, until)
    sold = dict(
        session.execute(
            _units_sold(
                select(OrderItem.menu_item_id, func.sum(OrderItem.quantity)).where(
                    OrderItem.currency == currency
                ),
                restaurant_id,
                start,
                end,
            )
        ).all()
    )

    ranked, unranked, computed = [], [], {}
    for item_id, name in session.execute(
        select(MenuItem.id, MenuItem.name).where(MenuItem.restaurant_id == restaurant_id)
    ):
        dish, units = dishes.get(item_id), int(sold.get(item_id, 0))
        first, last = prices_start.get(item_id), prices_end.get(item_id)
        reason = (
            "no_recipe" if dish is None
            else "recipe_incomplete" if not dish.complete
            else "no_price" if last is None
            else "new_since_start" if first is None
            else None
        )  # fmt: skip
        if reason is not None:
            unranked.append(Unranked(item_id, name, reason, units))
            continue
        loser = MarginLoser(
            menu_item_id=item_id,
            name=name,
            units_sold=units,
            price_start=first,
            price_end=last,
            cost_start=dish.cost_start.quantize(COST_STEP, ROUND_HALF_UP),
            cost_end=dish.cost_end.quantize(COST_STEP, ROUND_HALF_UP),
            changes=[(item, label) for item, label in changes if item.ingredient_id in dish.uses],
        )
        computed[item_id] = loser
        if loser.margin_lost > 0:
            ranked.append(loser)

    ranked.sort(key=lambda dish: (-dish.margin_lost, dish.name, dish.menu_item_id))
    unranked.sort(key=lambda dish: (-dish.units_sold, dish.name, dish.menu_item_id))
    return MarginReport(
        currency=currency,
        compared_to=until or now,
        ranked=ranked,
        unranked=unranked,
        computed=computed,
    )
