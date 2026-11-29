"""Validate and save menu configuration using the existing recipe graph."""

from collections import defaultdict
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import models as db
from app import modifiers, recipes
from app.errors import ApiError
from app.schemas import menu_configuration as schema

Book = recipes._Costing


def _dishes(session: Session, tenant: UUID) -> dict[UUID, db.MenuItem]:
    return {
        item.id: item
        for item in session.scalars(
            select(db.MenuItem)
            .where(db.MenuItem.restaurant_id == tenant)
            .order_by(db.MenuItem.name, db.MenuItem.id)
        )
    }


def _modifiers_and_effects(session: Session, tenant: UUID):
    choices = session.scalars(
        select(db.Modifier)
        .where(db.Modifier.restaurant_id == tenant)
        .order_by(db.Modifier.sort_order, db.Modifier.name, db.Modifier.id)
    ).all()
    effects: dict[UUID, list[db.ModifierEffect]] = defaultdict(list)
    for effect in session.scalars(
        select(db.ModifierEffect)
        .where(db.ModifierEffect.restaurant_id == tenant)
        .order_by(db.ModifierEffect.sort_order, db.ModifierEffect.created_at, db.ModifierEffect.id)
    ):
        effects[effect.modifier_id].append(effect)
    return choices, effects


def _recipe_view(book: Book, recipe: db.Recipe, currency: str) -> schema.ConfiguredRecipe:
    return schema.ConfiguredRecipe(
        id=recipe.id,
        version=recipe.version,
        menu_item_id=recipe.menu_item_id,
        name=recipe.name,
        yield_quantity=recipe.yield_quantity,
        yield_unit=recipe.yield_unit,
        is_complete=recipe.is_complete,
        components=book.components.get(recipe.id, []),
        unit_cost=recipes._priced(book, recipe, currency).unit_cost,
        allergens=sorted(book.allergens(recipe.id)),
        allergens_complete=recipes._is_complete(book, recipe.id),
    )


def _modifier_view(
    book: Book,
    item: db.MenuItem,
    choice: db.Modifier,
    effects: list[db.ModifierEffect],
    currency: str,
) -> schema.ConfiguredModifier:
    impact, error = None, None
    try:
        if effects:
            for effect in effects:
                _validate_effect(book, item.id, effect)
            impact = modifiers.calculate_impact(book, item, effects, currency)
        else:
            error = "Choose an ingredient or sub-recipe effect."
    except recipes.RecipeError as exc:
        # Older or inactive modifiers can be repaired even if their recipe changed.
        error = str(exc)
    return schema.ConfiguredModifier(
        id=choice.id,
        version=choice.version,
        name=choice.name,
        menu_item_id=choice.menu_item_id,
        is_active=choice.is_active,
        effects=effects,
        impact=impact,
        configuration_error=error,
    )


def read(session: Session, tenant: UUID) -> schema.MenuConfiguration:
    # Match the ordering transaction's shared lock. Configuration writes take the
    # restaurant's NO KEY UPDATE lock in staff_auth before reading the graph.
    currency = session.scalar(
        select(db.Restaurant.menu_currency)
        .where(db.Restaurant.id == tenant)
        .with_for_update(read=True)
    )
    book, dishes = Book(session, tenant), _dishes(session, tenant)
    choices, effects = _modifiers_and_effects(session, tenant)
    return schema.MenuConfiguration(
        currency=currency,
        dishes=list(dishes.values()),
        ingredients=sorted(book.ingredients.values(), key=lambda item: (item.name, item.id)),
        recipes=[
            _recipe_view(book, recipe, currency)
            for recipe in sorted(book.recipes.values(), key=lambda item: (item.name, item.id))
        ],
        modifiers=[
            _modifier_view(book, dishes[choice.menu_item_id], choice, effects[choice.id], currency)
            for choice in choices
        ],
    )


def _check_version(saved: db.Recipe | db.Modifier | None, version: int) -> None:
    if saved is None and version:
        raise ApiError(404, "configuration_not_found", "The entry was not found.")
    if saved is not None and saved.version != version:
        raise ApiError(
            409, "configuration_changed", "This entry changed. Reload before editing it again."
        )


def _unique_components(rows: list) -> None:
    if len({(row.ingredient_id, row.sub_recipe_id) for row in rows}) != len(rows):
        raise recipes.RecipeError("Use each ingredient or sub-recipe only once per entry.")


def _validate_effect(book: Book, dish_id: UUID, effect: db.ModifierEffect) -> None:
    modifiers.validate_effect(
        book,
        dish_id,
        effect.action,
        effect.ingredient_id,
        effect.sub_recipe_id,
        effect.quantity,
        effect.unit,
    )


def _check_dependent_modifiers(session: Session, tenant: UUID, book: Book, recipe: db.Recipe):
    choices, effects = _modifiers_and_effects(session, tenant)
    for choice in choices:
        if not choice.is_active:
            continue
        for effect in effects[choice.id]:
            touches_recipe = choice.menu_item_id == recipe.menu_item_id or (
                effect.sub_recipe_id is not None
                and recipes._uses(book, effect.sub_recipe_id, recipe.id)
            )
            if touches_recipe:
                try:
                    _validate_effect(book, choice.menu_item_id, effect)
                except recipes.RecipeError as exc:
                    raise recipes.RecipeError(
                        f'Update or deactivate modifier "{choice.name}" first. {exc}'
                    ) from exc


def save_recipe(session: Session, tenant: UUID, recipe_id: UUID, body: schema.RecipeConfig):
    book = Book(session, tenant)
    recipe = book.recipes.get(recipe_id)
    existing = recipe is not None
    _check_version(recipe, body.version)
    if existing and recipe.menu_item_id != body.menu_item_id:
        raise recipes.RecipeError(
            "A saved recipe stays attached to its original dish or sub-recipe."
        )
    if body.menu_item_id is not None and body.menu_item_id not in _dishes(session, tenant):
        raise ApiError(404, "dish_not_found", "The dish was not found.")
    if body.is_complete and not body.components:
        raise recipes.RecipeError("A complete recipe needs at least one component.")

    values = body.model_dump(exclude={"components", "version"})
    if recipe is None:
        recipe = db.Recipe(id=recipe_id, restaurant_id=tenant, **values)
    else:
        for key, value in values.items():
            setattr(recipe, key, value)
    book.recipes[recipe_id] = recipe
    components = [
        db.RecipeComponent(
            restaurant_id=tenant, recipe_id=recipe_id, sort_order=index, **component.model_dump()
        )
        for index, component in enumerate(body.components)
    ]
    _unique_components(components)
    book.components[recipe_id] = components
    for component in components:
        recipes.validate_component(
            book, recipe_id, component.unit, component.ingredient_id, component.sub_recipe_id
        )
    for parent_id, rows in book.components.items():
        for row in rows:
            if row.sub_recipe_id == recipe_id:
                recipes.validate_component(book, parent_id, row.unit, None, recipe_id)
    with session.no_autoflush:
        _check_dependent_modifiers(session, tenant, book, recipe)

    recipe.version = body.version + 1
    session.add(recipe)
    session.flush()
    session.execute(
        delete(db.RecipeComponent).where(
            db.RecipeComponent.restaurant_id == tenant, db.RecipeComponent.recipe_id == recipe_id
        )
    )
    session.add_all(components)
    session.flush()
    recipes.sync_dish_allergens(session, tenant, recipe_id, include_draft_additions=True)


def save_modifier(session: Session, tenant: UUID, modifier_id: UUID, body: schema.ModifierConfig):
    dishes = _dishes(session, tenant)
    if body.menu_item_id not in dishes:
        raise ApiError(404, "dish_not_found", "The dish was not found.")
    if body.is_active and not body.effects:
        raise recipes.RecipeError("An active modifier needs at least one effect.")
    choice = session.scalar(
        select(db.Modifier).where(
            db.Modifier.restaurant_id == tenant, db.Modifier.id == modifier_id
        )
    )
    _check_version(choice, body.version)
    if choice is not None and choice.menu_item_id != body.menu_item_id:
        raise recipes.RecipeError("A saved modifier stays attached to its original dish.")
    if choice is None:
        choice = db.Modifier(id=modifier_id, restaurant_id=tenant, menu_item_id=body.menu_item_id)
    effects = [
        db.ModifierEffect(
            restaurant_id=tenant,
            modifier_id=modifier_id,
            sort_order=position,
            **effect.model_dump(),
        )
        for position, effect in enumerate(body.effects)
    ]
    _unique_components(effects)
    book = Book(session, tenant)
    for effect in effects:
        if body.is_active:
            _validate_effect(book, body.menu_item_id, effect)
        elif (
            effect.ingredient_id is not None and effect.ingredient_id not in book.ingredients
        ) or (effect.sub_recipe_id is not None and effect.sub_recipe_id not in book.recipes):
            raise recipes.RecipeError("Choose components from this restaurant.")

    choice.name = body.name
    choice.is_active = body.is_active
    choice.version = body.version + 1
    session.add(choice)
    session.flush()
    session.execute(
        delete(db.ModifierEffect).where(
            db.ModifierEffect.restaurant_id == tenant, db.ModifierEffect.modifier_id == modifier_id
        )
    )
    session.add_all(effects)
    session.flush()
