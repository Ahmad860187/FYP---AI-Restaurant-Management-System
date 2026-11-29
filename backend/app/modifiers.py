"""Modifier effects (SCRUM-29): what a modifier does to a dish's cost and allergens.

A modifier is recorded by how it changes its dish's recipe (``ModifierEffect``):
``add`` an ingredient or sub-recipe per dish, or ``remove`` one of the dish recipe's
own components. Its effect is computed from the current recipe, never typed::

    cost delta per dish = added costs - removed component costs / dish recipe yield

Allergens follow the SCRUM-43 rule. When the dish recipe, every sub-recipe it uses
and every sub-recipe the modifier adds are complete, the dish's set is re-derived
without the removed components and with the added ones, so "No tahini" can drop
Sesame. Otherwise the typed labels are the baseline and a modifier can only add. A
removed component's allergen stays when another component (e.g. a sauce) brings it.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import MenuItem, Modifier, ModifierEffect, Recipe, RecipeComponent, Restaurant
from app.recipes import (
    CENT,
    RecipeCycleError,
    RecipeError,
    RecipeNotFoundError,
    _Costing,
    _is_complete,
    _uses,
    convert,
)


class ModifierNotFoundError(RecipeError):
    pass


@dataclass(frozen=True)
class ModifierImpact:
    cost_delta: Decimal  # per dish, rounded half up to cents; negative when cheaper
    allergens_added: list[str]
    allergens_removed: list[str]
    currency: str


def add_modifier_effect(
    session: Session,
    restaurant_id: uuid.UUID,
    modifier_id: uuid.UUID,
    *,
    action: str,
    ingredient_id: uuid.UUID | None = None,
    sub_recipe_id: uuid.UUID | None = None,
    quantity: Decimal | None = None,
    unit: str | None = None,
) -> ModifierEffect:
    """Record one effect after checking what the database cannot.

    A removal must name a component of the dish's own recipe; an addition must use a
    unit of the right dimension and must not contain the dish itself.
    """

    modifier = _modifier(session, restaurant_id, modifier_id)
    costing = _Costing(session, restaurant_id)
    validate_effect(
        costing, modifier.menu_item_id, action, ingredient_id, sub_recipe_id, quantity, unit
    )

    effect = ModifierEffect(
        restaurant_id=restaurant_id,
        modifier_id=modifier_id,
        action=action,
        ingredient_id=ingredient_id,
        sub_recipe_id=sub_recipe_id,
        quantity=quantity,
        unit=unit,
    )
    session.add(effect)
    session.flush()
    return effect


def validate_effect(
    costing: _Costing,
    menu_item_id: uuid.UUID,
    action: str,
    ingredient_id: uuid.UUID | None,
    sub_recipe_id: uuid.UUID | None,
    quantity: Decimal | None,
    unit: str | None,
) -> None:
    if (ingredient_id is None) == (sub_recipe_id is None):
        raise RecipeError("an effect is exactly one ingredient or one sub-recipe")
    recipe = _dish_recipe(costing, menu_item_id)
    if action == "remove":
        _component(costing, recipe.id, ingredient_id, sub_recipe_id)
    elif action == "add":
        if quantity is None or unit is None:
            raise RecipeError("an added ingredient or sub-recipe needs a quantity and a unit")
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
            if _uses(costing, sub_recipe_id, recipe.id):
                raise RecipeCycleError("a dish cannot be added to itself")
    else:
        raise RecipeError(f"unknown modifier action {action!r}")


def modifier_impact(
    session: Session, restaurant_id: uuid.UUID, modifier_id: uuid.UUID
) -> ModifierImpact:
    """The modifier's effect on one dish's cost and allergens, from the current recipe."""

    modifier = _modifier(session, restaurant_id, modifier_id)
    costing = _Costing(session, restaurant_id)
    effects = session.scalars(
        select(ModifierEffect).where(
            ModifierEffect.restaurant_id == restaurant_id,
            ModifierEffect.modifier_id == modifier_id,
        )
    ).all()
    currency = session.scalar(
        select(Restaurant.menu_currency).where(Restaurant.id == restaurant_id)
    )
    item = session.get(MenuItem, modifier.menu_item_id)
    return calculate_impact(costing, item, effects, currency)


def calculate_impact(
    costing: _Costing, item: MenuItem, effects: Iterable[ModifierEffect], currency: str
) -> ModifierImpact:
    recipe = _dish_recipe(costing, item.id)
    effects = list(effects)
    added = [effect for effect in effects if effect.action == "add"]
    removed = [
        _component(costing, recipe.id, effect.ingredient_id, effect.sub_recipe_id)
        for effect in effects
        if effect.action == "remove"
    ]

    path = (recipe.id,)
    removed_cost = sum(
        (costing.component_cost(component, path) for component in removed), Decimal(0)
    )
    added_cost = sum((_added_cost(costing, effect, path) for effect in added), Decimal(0))
    cost_delta = added_cost - removed_cost / recipe.yield_quantity

    added_labels = frozenset().union(*(_labels(costing, effect) for effect in added))
    # Removals may drop an allergen only when every recipe involved is finished: the
    # dish, its sub-recipes, and any sub-recipe the modifier adds.
    complete = _is_complete(costing, recipe.id) and all(
        _is_complete(costing, effect.sub_recipe_id)
        for effect in added
        if effect.sub_recipe_id is not None
    )
    if complete:
        before = costing.allergens(recipe.id)
        kept = [c for c in costing.components.get(recipe.id, []) if c not in removed]
        after = frozenset().union(*(_labels(costing, c) for c in kept)) | added_labels
    else:
        # Typed labels may list allergens the half-entered recipe lacks: only add to them.
        before = frozenset(item.allergens)
        after = before | added_labels

    return ModifierImpact(
        cost_delta=cost_delta.quantize(CENT, ROUND_HALF_UP),
        allergens_added=sorted(after - before),
        allergens_removed=sorted(before - after),
        currency=currency,
    )


def recipe_book(session: Session, restaurant_id: uuid.UUID) -> _Costing:
    """The restaurant's recipes, loaded once and shared by every line of an order."""
    return _Costing(session, restaurant_id)


def allergens_with_modifiers(
    session: Session,
    restaurant_id: uuid.UUID,
    item: MenuItem,
    modifier_ids: Iterable[uuid.UUID],
    book: _Costing | None = None,
) -> list[str]:
    """A dish's allergen labels with the chosen modifiers applied (SCRUM-39, US-010a AC2).

    Without modifiers the dish's own labels are returned unchanged. An addition always
    adds its labels. A removal follows the SCRUM-43 rule: it drops a label only when the
    dish recipe, its sub-recipes and every sub-recipe added are complete, and only a label
    that the removed components brought and nothing left on the plate brings. The dish's
    own labels are the baseline, so a half-entered recipe, or a recipe changed since the
    modifier was set up, never hides an allergen.
    """

    modifier_ids = set(modifier_ids)
    if not modifier_ids:
        return list(item.allergens)
    costing = book or _Costing(session, restaurant_id)
    effects = session.scalars(
        select(ModifierEffect).where(
            ModifierEffect.restaurant_id == restaurant_id,
            ModifierEffect.modifier_id.in_(modifier_ids),
        )
    ).all()
    added = [effect for effect in effects if effect.action == "add"]
    added_labels = frozenset().union(*(_labels(costing, effect) for effect in added))
    labels = set(item.allergens) | added_labels
    removals = [
        (effect.ingredient_id, effect.sub_recipe_id)
        for effect in effects
        if effect.action == "remove"
    ]
    recipe = next((r for r in costing.recipes.values() if r.menu_item_id == item.id), None)
    complete = (
        recipe is not None
        and _is_complete(costing, recipe.id)
        and all(
            _is_complete(costing, effect.sub_recipe_id)
            for effect in added
            if effect.sub_recipe_id is not None
        )
    )
    if removals and complete:
        components = costing.components.get(recipe.id, [])
        kept = [c for c in components if (c.ingredient_id, c.sub_recipe_id) not in removals]
        kept_labels = frozenset().union(*(_labels(costing, c) for c in kept))
        labels -= costing.allergens(recipe.id) - kept_labels - added_labels
    return sorted(labels)


def _modifier(session: Session, restaurant_id: uuid.UUID, modifier_id: uuid.UUID) -> Modifier:
    modifier = session.scalar(
        select(Modifier).where(Modifier.restaurant_id == restaurant_id, Modifier.id == modifier_id)
    )
    if modifier is None:
        raise ModifierNotFoundError(f"modifier {modifier_id} not found")
    return modifier


def _dish_recipe(costing: _Costing, menu_item_id: uuid.UUID) -> Recipe:
    for recipe in costing.recipes.values():
        if recipe.menu_item_id == menu_item_id:
            return recipe
    raise RecipeNotFoundError("the dish has no recipe, so a modifier's effect cannot be known")


def _component(
    costing: _Costing,
    recipe_id: uuid.UUID,
    ingredient_id: uuid.UUID | None,
    sub_recipe_id: uuid.UUID | None,
) -> RecipeComponent:
    for component in costing.components.get(recipe_id, []):
        if component.ingredient_id == ingredient_id and component.sub_recipe_id == sub_recipe_id:
            return component
    raise RecipeError("a modifier can only remove a component of the dish's own recipe")


def _added_cost(costing: _Costing, effect: ModifierEffect, path: tuple[uuid.UUID, ...]) -> Decimal:
    if effect.ingredient_id is not None:
        ingredient = costing.ingredients[effect.ingredient_id]
        return convert(effect.quantity, effect.unit, ingredient.base_unit) * ingredient.unit_cost
    sub_recipe = costing.recipes[effect.sub_recipe_id]
    amount = convert(effect.quantity, effect.unit, sub_recipe.yield_unit)
    return amount * costing.unit_cost(sub_recipe.id, path)


def _labels(costing: _Costing, item: ModifierEffect | RecipeComponent) -> frozenset[str]:
    if item.ingredient_id is not None:
        return frozenset(costing.ingredients[item.ingredient_id].allergens)
    return costing.allergens(item.sub_recipe_id)
