"""Recipe costing (SCRUM-41): a dish's cost is calculated from its recipe, not estimated.

Costs are computed on read from the current ingredient costs, so a change to an
ingredient or to a sub-recipe flows into every dish that uses it. All arithmetic
is exact ``Decimal``; only the reported per-unit cost is rounded, half up, to
cents, and the unrounded batch cost is returned alongside it.

Costed amount of one component::

    quantity (converted to the ingredient's base unit, or the sub-recipe's yield unit)
    / (yield_percent / 100)
    x cost of one base unit (ingredient) or of one yield unit (sub-recipe)

Units convert only within a dimension (g/kg, ml/l, piece). Converting between
mass and volume needs a density per ingredient, which is not modelled.

Allergens (SCRUM-43): a dish's allergen set is the union of its ingredients'
labels, through sub-recipes. Once the dish recipe and every sub-recipe it uses are
marked complete, the derived set replaces ``menu_items.allergens``, so the menu,
orders and kitchen tickets show it. Until then the typed labels stay, so a
half-entered recipe never hides an allergen. Labels are compared exactly as
entered; no allergen is inferred by AI.
"""

import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Ingredient, MenuItem, Recipe, RecipeComponent, Restaurant

CENT = Decimal("0.01")

# unit -> (dimension, factor to that dimension's base unit)
_UNITS: dict[str, tuple[str, Decimal]] = {
    "g": ("mass", Decimal(1)),
    "kg": ("mass", Decimal(1000)),
    "ml": ("volume", Decimal(1)),
    "l": ("volume", Decimal(1000)),
    "piece": ("count", Decimal(1)),
}


class RecipeError(ValueError):
    """A recipe cannot be saved or costed as defined."""


class IncompatibleUnitError(RecipeError):
    pass


class RecipeCycleError(RecipeError):
    pass


class RecipeNotFoundError(RecipeError):
    pass


def convert(quantity: Decimal, from_unit: str, to_unit: str) -> Decimal:
    """Convert a quantity between units of the same dimension, exactly."""

    from_dimension, from_factor = _UNITS[from_unit]
    to_dimension, to_factor = _UNITS[to_unit]
    if from_dimension != to_dimension:
        raise IncompatibleUnitError(f"cannot convert {from_unit} to {to_unit}")
    return quantity * from_factor / to_factor


@dataclass(frozen=True)
class RecipeCost:
    batch_cost: Decimal  # unrounded cost of one batch (the whole yield)
    unit_cost: Decimal  # per yield unit, rounded half up to cents
    yield_unit: str
    currency: str


class _Costing:
    """Costs every recipe in one restaurant, loading each table once."""

    def __init__(self, session: Session, restaurant_id: uuid.UUID) -> None:
        self.recipes = {
            recipe.id: recipe
            for recipe in session.scalars(
                select(Recipe).where(Recipe.restaurant_id == restaurant_id)
            )
        }
        self.ingredients = {
            ingredient.id: ingredient
            for ingredient in session.scalars(
                select(Ingredient).where(Ingredient.restaurant_id == restaurant_id)
            )
        }
        self.components: dict[uuid.UUID, list[RecipeComponent]] = {}
        for component in session.scalars(
            select(RecipeComponent)
            .where(RecipeComponent.restaurant_id == restaurant_id)
            .order_by(RecipeComponent.sort_order, RecipeComponent.id)
        ):
            self.components.setdefault(component.recipe_id, []).append(component)
        self._batch_costs: dict[uuid.UUID, Decimal] = {}
        self._allergens: dict[uuid.UUID, frozenset[str]] = {}

    def batch_cost(self, recipe_id: uuid.UUID, path: tuple[uuid.UUID, ...] = ()) -> Decimal:
        if recipe_id in path:
            raise RecipeCycleError("a recipe cannot contain itself through its sub-recipes")
        if recipe_id not in self._batch_costs:
            total = Decimal(0)
            for component in self.components.get(recipe_id, []):
                total += self._component_cost(component, (*path, recipe_id))
            self._batch_costs[recipe_id] = total
        return self._batch_costs[recipe_id]

    def allergens(self, recipe_id: uuid.UUID, path: tuple[uuid.UUID, ...] = ()) -> frozenset[str]:
        if recipe_id in path:
            raise RecipeCycleError("a recipe cannot contain itself through its sub-recipes")
        if recipe_id not in self._allergens:
            found: set[str] = set()
            for component in self.components.get(recipe_id, []):
                if component.ingredient_id is not None:
                    found.update(self.ingredients[component.ingredient_id].allergens)
                else:
                    found |= self.allergens(component.sub_recipe_id, (*path, recipe_id))
            self._allergens[recipe_id] = frozenset(found)
        return self._allergens[recipe_id]

    def unit_cost(self, recipe_id: uuid.UUID, path: tuple[uuid.UUID, ...] = ()) -> Decimal:
        recipe = self.recipes[recipe_id]
        return self.batch_cost(recipe_id, path) / recipe.yield_quantity

    def _component_cost(self, component: RecipeComponent, path: tuple[uuid.UUID, ...]) -> Decimal:
        if component.ingredient_id is not None:
            ingredient = self.ingredients[component.ingredient_id]
            amount = convert(component.quantity, component.unit, ingredient.base_unit)
            unit_cost = ingredient.unit_cost
        else:
            sub_recipe = self.recipes[component.sub_recipe_id]
            amount = convert(component.quantity, component.unit, sub_recipe.yield_unit)
            unit_cost = self.unit_cost(sub_recipe.id, path)
        return amount * 100 / component.yield_percent * unit_cost


def recipe_cost(session: Session, restaurant_id: uuid.UUID, recipe_id: uuid.UUID) -> RecipeCost:
    """Cost of one recipe in the restaurant's menu currency."""

    costing = _Costing(session, restaurant_id)
    recipe = costing.recipes.get(recipe_id)
    if recipe is None:
        raise RecipeNotFoundError(f"recipe {recipe_id} not found")
    batch = costing.batch_cost(recipe_id)
    # Ingredient costs are pinned to the menu currency by a foreign key.
    currency = session.scalar(
        select(Restaurant.menu_currency).where(Restaurant.id == restaurant_id)
    )
    return RecipeCost(
        batch_cost=batch,
        unit_cost=(batch / recipe.yield_quantity).quantize(CENT, ROUND_HALF_UP),
        yield_unit=recipe.yield_unit,
        currency=currency,
    )


def recipe_allergens(session: Session, restaurant_id: uuid.UUID, recipe_id: uuid.UUID) -> list[str]:
    """Allergen labels of a recipe, derived from its ingredients and sub-recipes, sorted."""

    costing = _Costing(session, restaurant_id)
    if recipe_id not in costing.recipes:
        raise RecipeNotFoundError(f"recipe {recipe_id} not found")
    return sorted(costing.allergens(recipe_id))


def sync_dish_allergens(
    session: Session, restaurant_id: uuid.UUID, changed_recipe_id: uuid.UUID | None = None
) -> None:
    """Set each finished dish recipe's menu item allergens to the set derived from it.

    A dish is updated only when its recipe and every sub-recipe it uses are complete;
    otherwise its hand-entered labels stay. With ``changed_recipe_id``, only dishes
    that are or use that recipe are touched. Call with no recipe after changing an
    ingredient's allergens. Past orders keep their snapshot.
    """

    costing = _Costing(session, restaurant_id)
    for recipe in costing.recipes.values():
        if recipe.menu_item_id is None:
            continue
        if changed_recipe_id is not None and not _uses(costing, recipe.id, changed_recipe_id):
            continue
        if not _is_complete(costing, recipe.id):
            continue
        session.execute(
            update(MenuItem)
            .where(MenuItem.restaurant_id == restaurant_id, MenuItem.id == recipe.menu_item_id)
            .values(allergens=sorted(costing.allergens(recipe.id)))
        )
    session.flush()


def mark_recipe_complete(
    session: Session, restaurant_id: uuid.UUID, recipe_id: uuid.UUID, complete: bool = True
) -> None:
    """Record that every component is entered, so the recipe's allergens can be trusted."""

    recipe = session.scalar(
        select(Recipe).where(Recipe.restaurant_id == restaurant_id, Recipe.id == recipe_id)
    )
    if recipe is None:
        raise RecipeNotFoundError(f"recipe {recipe_id} not found")
    recipe.is_complete = complete
    session.flush()
    sync_dish_allergens(session, restaurant_id, recipe_id)


def add_component(
    session: Session,
    restaurant_id: uuid.UUID,
    recipe_id: uuid.UUID,
    *,
    quantity: Decimal,
    unit: str,
    ingredient_id: uuid.UUID | None = None,
    sub_recipe_id: uuid.UUID | None = None,
    yield_percent: Decimal = Decimal(100),
    sort_order: int = 0,
) -> RecipeComponent:
    """Add a component after checking what the database cannot: units and cycles.

    Saving it re-derives the allergens of finished dishes that use this recipe (SCRUM-43).

    The database still enforces tenancy, one component kind, positive quantities
    and the yield range.
    """

    if (ingredient_id is None) == (sub_recipe_id is None):
        raise RecipeError("a component is exactly one ingredient or one sub-recipe")
    costing = _Costing(session, restaurant_id)
    if recipe_id not in costing.recipes:
        raise RecipeNotFoundError(f"recipe {recipe_id} not found")
    if ingredient_id is not None:
        ingredient = costing.ingredients.get(ingredient_id)
        if ingredient is None:
            raise RecipeError(f"ingredient {ingredient_id} not found")
        convert(Decimal(1), unit, ingredient.base_unit)
    else:
        sub_recipe = costing.recipes.get(sub_recipe_id)
        if sub_recipe is None:
            raise RecipeNotFoundError(f"recipe {sub_recipe_id} not found")
        convert(Decimal(1), unit, sub_recipe.yield_unit)
        if sub_recipe_id == recipe_id or _uses(costing, sub_recipe_id, recipe_id):
            raise RecipeCycleError("a recipe cannot contain itself through its sub-recipes")

    component = RecipeComponent(
        restaurant_id=restaurant_id,
        recipe_id=recipe_id,
        ingredient_id=ingredient_id,
        sub_recipe_id=sub_recipe_id,
        quantity=quantity,
        unit=unit,
        yield_percent=yield_percent,
        sort_order=sort_order,
    )
    session.add(component)
    session.flush()
    sync_dish_allergens(session, restaurant_id, recipe_id)
    return component


def _uses(costing: _Costing, recipe_id: uuid.UUID, target_id: uuid.UUID) -> bool:
    """True if ``recipe_id`` contains ``target_id``, directly or through sub-recipes."""

    pending, seen = [recipe_id], set()
    while pending:
        current = pending.pop()
        if current == target_id:
            return True
        if current in seen:
            continue
        seen.add(current)
        pending.extend(
            component.sub_recipe_id
            for component in costing.components.get(current, [])
            if component.sub_recipe_id is not None
        )
    return False


def _is_complete(costing: _Costing, recipe_id: uuid.UUID) -> bool:
    """True if ``recipe_id`` and every sub-recipe it uses are marked complete."""

    pending, seen = [recipe_id], set()
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        if not costing.recipes[current].is_complete:
            return False
        pending.extend(
            component.sub_recipe_id
            for component in costing.components.get(current, [])
            if component.sub_recipe_id is not None
        )
    return True
