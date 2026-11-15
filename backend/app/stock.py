"""Stock depletion (SCRUM-44, US-011d): what a sold dish used comes off stock.

When an order is saved, ``record_sale`` writes one ``sale`` row per order line and
ingredient into the ``stock_movements`` ledger: the dish recipe's components, through
sub-recipes and their yields, scaled to one dish (``1 / recipe yield``) and the line
quantity. Modifiers chosen for a line change it: ``remove`` drops one of the dish
recipe's own components, ``add`` adds its quantity per dish. On-hand stock is the
sum of an ingredient's movements, in its base unit.

Rules:

* Stock never blocks a sale. Stock can go negative (counts lag reality), and if the
  deduction itself fails, ``record_sale`` undoes only the stock rows and logs it;
  the order is still saved.
* A dish with no recipe deducts nothing: what it uses is not known.
* Each order line is deducted once: a ``stock_processed_order_lines`` marker is written
  for every processed line, even one that used nothing (no recipe, an empty or fully
  removed recipe, usage rounding to zero), so a retry cannot double count or deduct a
  past sale against a recipe changed since. A unique index also guards the sale rows.
* Quantities are exact ``Decimal``, rounded half up to a thousandth of a base unit
  (0.001 g) per line and ingredient.

The modifiers chosen for each line are read from ``order_item_modifiers`` (SCRUM-39)
unless the caller passes them.
"""

import logging
import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    STOCK_MOVEMENT_KINDS,
    Modifier,
    ModifierEffect,
    OrderItem,
    OrderItemModifier,
    Recipe,
    StockMovement,
    StockProcessedOrderLine,
)
from app.recipes import RecipeCycleError, RecipeError, _Costing, convert

logger = logging.getLogger(__name__)

STOCK_STEP = Decimal("0.001")  # stock_movements.quantity is NUMERIC(14, 3)

Usage = dict[uuid.UUID, Decimal]


def record_sale(session: Session, restaurant_id: uuid.UUID, order_id: uuid.UUID) -> None:
    """Deduct a newly saved order from stock without ever failing the order.

    Runs in a savepoint inside the order's transaction: if the deduction fails (for
    example a broken recipe, or quantities too large to round), only the stock rows are
    undone and a warning is logged. Any error is caught: stock must never fail a sale.
    """

    try:
        with session.begin_nested():
            deplete_stock_for_order(session, restaurant_id, order_id)
    except Exception:
        logger.warning(
            "Stock was not deducted for order %s; the order is saved", order_id, exc_info=True
        )


def deplete_stock_for_order(
    session: Session,
    restaurant_id: uuid.UUID,
    order_id: uuid.UUID,
    modifiers: Mapping[uuid.UUID, Iterable[uuid.UUID]] | None = None,
) -> dict[uuid.UUID, Usage]:
    """Write the ``sale`` movements for every line of an order; return them per line.

    ``modifiers`` maps an order line id to the modifier ids chosen for it; when omitted,
    the modifiers saved on the order's lines are used. Every line processed gets a
    ``stock_processed_order_lines`` marker, even when it used nothing; marked lines are
    skipped, so calling this twice changes nothing.
    """

    if modifiers is None:
        modifiers = _saved_modifiers(session, restaurant_id, order_id)
    lines = list(
        session.scalars(
            select(OrderItem)
            .where(OrderItem.restaurant_id == restaurant_id, OrderItem.order_id == order_id)
            .order_by(OrderItem.id)
        )
    )
    done = set(
        session.scalars(
            select(StockProcessedOrderLine.order_item_id).where(
                StockProcessedOrderLine.restaurant_id == restaurant_id,
                StockProcessedOrderLine.order_item_id.in_([line.id for line in lines]),
            )
        )
    )
    costing = _Costing(session, restaurant_id)
    dish_recipes = {r.menu_item_id: r for r in costing.recipes.values() if r.menu_item_id}
    used: dict[uuid.UUID, Usage] = {}
    for line in lines:
        if line.id in done:
            continue
        effects = _effects(session, restaurant_id, line.menu_item_id, modifiers.get(line.id, ()))
        recipe = dish_recipes.get(line.menu_item_id)
        session.add(StockProcessedOrderLine(restaurant_id=restaurant_id, order_item_id=line.id))
        if recipe is None:
            continue
        usage = {
            ingredient_id: (amount * line.quantity).quantize(STOCK_STEP, ROUND_HALF_UP)
            for ingredient_id, amount in dish_usage(costing, recipe, effects).items()
        }
        usage = {ingredient_id: amount for ingredient_id, amount in usage.items() if amount}
        session.add_all(
            StockMovement(
                restaurant_id=restaurant_id,
                ingredient_id=ingredient_id,
                kind="sale",
                quantity=-amount,
                order_item_id=line.id,
            )
            for ingredient_id, amount in sorted(usage.items())
        )
        used[line.id] = usage
    session.flush()
    return used


def dish_usage(costing: _Costing, recipe: Recipe, effects: Iterable[ModifierEffect] = ()) -> Usage:
    """Exact base-unit amount of each ingredient one dish uses, with its modifiers."""

    effects = list(effects)
    removed = {
        (effect.ingredient_id, effect.sub_recipe_id)
        for effect in effects
        if effect.action == "remove"
    }
    own = {(c.ingredient_id, c.sub_recipe_id) for c in costing.components.get(recipe.id, [])}
    if not removed <= own:
        raise RecipeError("a modifier can only remove a component of the dish's own recipe")

    usage: Usage = defaultdict(Decimal)
    per_dish = 1 / recipe.yield_quantity
    for component in costing.components.get(recipe.id, []):
        if (component.ingredient_id, component.sub_recipe_id) in removed:
            continue
        _use(costing, usage, component, factor=per_dish, path=(recipe.id,))
    for effect in effects:
        if effect.action == "add":  # quantity is already per dish, with no yield loss
            _use(costing, usage, effect, factor=Decimal(1), path=(recipe.id,))
    return dict(usage)


def stock_on_hand(
    session: Session, restaurant_id: uuid.UUID, ingredient_ids: Iterable[uuid.UUID] | None = None
) -> Usage:
    """Current stock per ingredient in its base unit (only ingredients with movements)."""

    query = (
        select(StockMovement.ingredient_id, func.sum(StockMovement.quantity))
        .where(StockMovement.restaurant_id == restaurant_id)
        .group_by(StockMovement.ingredient_id)
    )
    if ingredient_ids is not None:
        query = query.where(StockMovement.ingredient_id.in_(list(ingredient_ids)))
    return {ingredient_id: total for ingredient_id, total in session.execute(query)}


def record_stock_change(
    session: Session,
    restaurant_id: uuid.UUID,
    ingredient_id: uuid.UUID,
    quantity: Decimal,
    *,
    kind: str,
) -> StockMovement:
    """Record a delivery (positive) or a counted adjustment (either sign), in base units."""

    if kind == "sale" or kind not in STOCK_MOVEMENT_KINDS:
        raise ValueError("kind must be 'delivery' or 'adjustment'; sales come from orders")
    if not isinstance(quantity, Decimal) or quantity != quantity.quantize(STOCK_STEP):
        raise ValueError("quantity must be a Decimal with at most 3 decimals")
    movement = StockMovement(
        restaurant_id=restaurant_id, ingredient_id=ingredient_id, kind=kind, quantity=quantity
    )
    session.add(movement)
    session.flush()
    return movement


def _use(
    costing: _Costing,
    usage: Usage,
    part,  # a RecipeComponent or an "add" ModifierEffect
    *,
    factor: Decimal,
    path: tuple[uuid.UUID, ...],
) -> None:
    yield_share = 100 / getattr(part, "yield_percent", Decimal(100))
    if part.ingredient_id is not None:
        ingredient = costing.ingredients[part.ingredient_id]
        amount = convert(part.quantity, part.unit, ingredient.base_unit)
        usage[part.ingredient_id] += amount * yield_share * factor
        return
    if part.sub_recipe_id in path:
        raise RecipeCycleError("a recipe cannot contain itself through its sub-recipes")
    sub_recipe = costing.recipes[part.sub_recipe_id]
    amount = convert(part.quantity, part.unit, sub_recipe.yield_unit)
    batches = amount * yield_share * factor / sub_recipe.yield_quantity
    for component in costing.components.get(sub_recipe.id, []):
        _use(costing, usage, component, factor=batches, path=(*path, sub_recipe.id))


def _saved_modifiers(
    session: Session, restaurant_id: uuid.UUID, order_id: uuid.UUID
) -> dict[uuid.UUID, list[uuid.UUID]]:
    chosen: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    rows = session.execute(
        select(OrderItemModifier.order_item_id, OrderItemModifier.modifier_id)
        .join(
            OrderItem,
            (OrderItem.id == OrderItemModifier.order_item_id)
            & (OrderItem.restaurant_id == OrderItemModifier.restaurant_id),
        )
        .where(OrderItem.restaurant_id == restaurant_id, OrderItem.order_id == order_id)
        .order_by(OrderItemModifier.order_item_id, OrderItemModifier.position)
    )
    for line_id, modifier_id in rows:
        chosen[line_id].append(modifier_id)
    return chosen


def _effects(
    session: Session,
    restaurant_id: uuid.UUID,
    menu_item_id: uuid.UUID,
    modifier_ids: Iterable[uuid.UUID],
) -> list[ModifierEffect]:
    modifier_ids = set(modifier_ids)
    if not modifier_ids:
        return []
    found = set(
        session.scalars(
            select(Modifier.id).where(
                Modifier.restaurant_id == restaurant_id,
                Modifier.menu_item_id == menu_item_id,
                Modifier.id.in_(modifier_ids),
            )
        )
    )
    if found != modifier_ids:
        raise RecipeError("every chosen modifier must belong to the dish on that order line")
    return list(
        session.scalars(
            select(ModifierEffect)
            .where(
                ModifierEffect.restaurant_id == restaurant_id,
                ModifierEffect.modifier_id.in_(modifier_ids),
            )
            .order_by(ModifierEffect.id)
        )
    )
