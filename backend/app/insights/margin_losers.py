"""Dishes losing the most margin (SCRUM-90, US-037a AC1).

A dish's margin is its menu price minus its recipe cost. The margin lost per dish is the
margin at the start of the period minus the margin today, with today's recipe at both
instants, so only ingredient cost changes (SCRUM-42) and menu price changes move it.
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

UNRANKED_REASONS = ("no_recipe", "recipe_incomplete", "no_price")
# A dish's cost is kept at the precision of ingredient costs, so every reported figure
# is exact and margin_lost_per_dish x units_sold reproduces margin_lost.
COST_STEP = Decimal("0.000001")


@dataclass(frozen=True)
class MarginLoser:
    menu_item_id: uuid.UUID
    name: str
    units_sold: int
    price_then: Decimal
    price_now: Decimal
    cost_then: Decimal  # one dish, rounded half up to COST_STEP
    cost_now: Decimal
    # The cost changes since the start of the period that the dish uses, with the
    # ingredient's name, oldest first.
    changes: list[tuple[IngredientCostChange, str]]

    @property
    def margin_lost_per_dish(self) -> Decimal:
        return (self.price_then - self.cost_then) - (self.price_now - self.cost_now)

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
    ranked: list[MarginLoser]
    unranked: list[Unranked]


def _prices(session: Session, restaurant_id: uuid.UUID, currency: str, at: datetime | None):
    """Menu price of each item at ``at``, or the current one when ``at`` is None."""
    price = MenuItemPrice
    query = select(price.menu_item_id, price.amount).where(
        price.restaurant_id == restaurant_id, price.currency == currency
    )
    if at is None:
        query = query.where(price.valid_to.is_(None))
    else:
        query = query.where(
            price.valid_from <= at, or_(price.valid_to.is_(None), price.valid_to > at)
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
    session: Session, restaurant_id: uuid.UUID, start: date, end: date, starts_at: datetime
) -> MarginReport:
    """Dishes over the business days ``start`` to ``end``; ``starts_at`` is when ``start``
    begins. Ranked highest margin lost first; dishes with no loss or no sale are left out.
    """

    currency = session.scalar(
        select(Restaurant.menu_currency).where(Restaurant.id == restaurant_id)
    )
    change = IngredientCostChange
    changes = session.execute(
        select(change, Ingredient.name)
        .join(
            Ingredient,
            and_(
                Ingredient.restaurant_id == change.restaurant_id,
                Ingredient.id == change.ingredient_id,
            ),
        )
        .where(change.restaurant_id == restaurant_id, change.changed_at >= starts_at)
        .order_by(change.changed_at, change.id)
    ).all()
    dishes = dish_costs_since(
        session, restaurant_id, starts_at, {item.ingredient_id for item, _ in changes}
    )
    prices_then = _prices(session, restaurant_id, currency, starts_at)
    prices_now = _prices(session, restaurant_id, currency, None)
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

    ranked, unranked = [], []
    for item_id, name in session.execute(
        select(MenuItem.id, MenuItem.name).where(MenuItem.restaurant_id == restaurant_id)
    ):
        dish, units = dishes.get(item_id), int(sold.get(item_id, 0))
        then, now = prices_then.get(item_id), prices_now.get(item_id)
        if dish is None or not dish.complete or then is None or now is None:
            reason = (
                "no_recipe" if dish is None else "recipe_incomplete" if not dish.complete
                else "no_price"
            )  # fmt: skip
            unranked.append(Unranked(item_id, name, reason, units))
            continue
        loser = MarginLoser(
            menu_item_id=item_id,
            name=name,
            units_sold=units,
            price_then=then,
            price_now=now,
            cost_then=dish.cost_then.quantize(COST_STEP, ROUND_HALF_UP),
            cost_now=dish.cost_now.quantize(COST_STEP, ROUND_HALF_UP),
            changes=[(item, label) for item, label in changes if item.ingredient_id in dish.uses],
        )
        if loser.margin_lost > 0:
            ranked.append(loser)

    ranked.sort(key=lambda dish: (-dish.margin_lost, dish.name, dish.menu_item_id))
    unranked.sort(key=lambda dish: (-dish.units_sold, dish.name, dish.menu_item_id))
    return MarginReport(currency=currency, ranked=ranked, unranked=unranked)
