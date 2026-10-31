"""SCRUM-29: modifiers recorded by their effect on a dish's ingredients.

Worked example used below (USD, synthetic costs):

    Tahini sauce (sub-recipe) yields 500 g
        garlic 50 g x 0.010000 = 0.50    tahini 100 g x 0.015000 = 1.50
        batch 2.00 -> 0.004 per g, allergens: sesame
    Chicken plate (dish) yields 1 piece
        chicken 250 g x 0.012000 = 3.00
        bread   1 piece x 0.300000 = 0.30   (gluten)
        sauce   40 g x 0.004       = 0.16   (sesame)
    Halloumi costs 0.020000 per g (milk)
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import Connection, delete, insert, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models import Ingredient, Modifier, ModifierEffect, Recipe, Restaurant
from app.modifiers import ModifierNotFoundError, add_modifier_effect, modifier_impact
from app.recipes import (
    IncompatibleUnitError,
    RecipeCycleError,
    RecipeError,
    RecipeNotFoundError,
    add_component,
    mark_recipe_complete,
)
from scripts import seed as seed_module

R = seed_module.RESTAURANT_ID
CHICKEN_ITEM = seed_module.seed_id("menu:chicken")
FRIES_ITEM = seed_module.seed_id("menu:fries")
HUMMUS_ITEM = seed_module.seed_id("menu:hummus")


@pytest.fixture
def session(connection: Connection):
    with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
        seed_module.seed(session)
        session.flush()
        yield session


def _ingredient(session: Session, name: str, base_unit: str, cost: str, allergens=()) -> uuid.UUID:
    ingredient = Ingredient(
        restaurant_id=R, name=name, base_unit=base_unit, unit_cost=Decimal(cost),
        currency="USD", allergens=list(allergens),
    )  # fmt: skip
    session.add(ingredient)
    session.flush()
    return ingredient.id


def _recipe(session: Session, name: str, quantity: str, unit: str, **extra) -> uuid.UUID:
    recipe = Recipe(
        restaurant_id=R, name=name, yield_quantity=Decimal(quantity), yield_unit=unit, **extra
    )
    session.add(recipe)
    session.flush()
    return recipe.id


def _modifier(session: Session, name: str, menu_item_id=CHICKEN_ITEM) -> uuid.UUID:
    modifier = Modifier(restaurant_id=R, menu_item_id=menu_item_id, name=name)
    session.add(modifier)
    session.flush()
    return modifier.id


@pytest.fixture
def kitchen(session: Session) -> dict[str, uuid.UUID]:
    ids = {
        "garlic": _ingredient(session, "Garlic", "g", "0.010000"),
        "tahini": _ingredient(session, "Tahini", "g", "0.015000", ["sesame"]),
        "chicken": _ingredient(session, "Chicken breast", "g", "0.012000"),
        "bread": _ingredient(session, "Flatbread", "piece", "0.300000", ["gluten"]),
        "halloumi": _ingredient(session, "Halloumi", "g", "0.020000", ["milk"]),
        "sauce": _recipe(session, "Tahini sauce", "500", "g"),
        "plate": _recipe(session, "Chicken plate", "1", "piece", menu_item_id=CHICKEN_ITEM),
    }
    add = add_component
    add(session, R, ids["sauce"], ingredient_id=ids["garlic"], quantity=Decimal(50), unit="g")
    add(session, R, ids["sauce"], ingredient_id=ids["tahini"], quantity=Decimal(100), unit="g")
    add(session, R, ids["plate"], ingredient_id=ids["chicken"], quantity=Decimal(250), unit="g")
    add(session, R, ids["plate"], ingredient_id=ids["bread"], quantity=Decimal(1), unit="piece")
    add(session, R, ids["plate"], sub_recipe_id=ids["sauce"], quantity=Decimal(40), unit="g")
    return ids


def _finish(session: Session, kitchen) -> None:
    mark_recipe_complete(session, R, kitchen["sauce"])
    mark_recipe_complete(session, R, kitchen["plate"])


def _remove(session, modifier, **component):
    return add_modifier_effect(session, R, modifier, action="remove", **component)


def _add(session, modifier, quantity, unit, **component):
    return add_modifier_effect(
        session, R, modifier, action="add", quantity=Decimal(quantity), unit=unit, **component
    )


# --- cost -------------------------------------------------------------------------------


def test_removing_an_ingredient_lowers_the_dish_cost(session: Session, kitchen):
    no_bread = _modifier(session, "No bread")
    _remove(session, no_bread, ingredient_id=kitchen["bread"])
    assert modifier_impact(session, R, no_bread).cost_delta == Decimal("-0.30")


def test_adding_an_ingredient_raises_the_dish_cost(session: Session, kitchen):
    extra = _modifier(session, "Extra halloumi")
    _add(session, extra, "0.05", "kg", ingredient_id=kitchen["halloumi"])
    impact = modifier_impact(session, R, extra)
    assert (impact.cost_delta, impact.currency) == (Decimal("1.00"), "USD")


def test_replacement_is_a_removal_plus_an_addition(session: Session, kitchen):
    swap = _modifier(session, "Halloumi instead of bread")
    _remove(session, swap, ingredient_id=kitchen["bread"])
    _add(session, swap, "30", "g", ingredient_id=kitchen["halloumi"])
    assert modifier_impact(session, R, swap).cost_delta == Decimal("0.30")  # -0.30 + 0.60


def test_sub_recipes_can_be_removed_or_added(session: Session, kitchen):
    no_sauce = _modifier(session, "No sauce")
    _remove(session, no_sauce, sub_recipe_id=kitchen["sauce"])
    extra_sauce = _modifier(session, "Extra sauce")
    _add(session, extra_sauce, "40", "g", sub_recipe_id=kitchen["sauce"])
    assert modifier_impact(session, R, no_sauce).cost_delta == Decimal("-0.16")
    assert modifier_impact(session, R, extra_sauce).cost_delta == Decimal("0.16")


def test_removed_cost_is_per_dish_when_the_recipe_makes_several(session: Session, kitchen):
    potato = _ingredient(session, "Potato", "g", "0.002000")
    salt = _ingredient(session, "Salt", "g", "0.001000")
    fries = _recipe(session, "Fries batch", "4", "piece", menu_item_id=FRIES_ITEM)
    add_component(session, R, fries, ingredient_id=potato, quantity=Decimal(1000), unit="g")
    add_component(session, R, fries, ingredient_id=salt, quantity=Decimal(40), unit="g")
    no_salt = _modifier(session, "No salt", FRIES_ITEM)
    _remove(session, no_salt, ingredient_id=salt)
    assert modifier_impact(session, R, no_salt).cost_delta == Decimal("-0.01")  # 0.04 / 4


def test_cost_follows_the_current_ingredient_price(session: Session, kitchen):
    extra = _modifier(session, "Extra halloumi")
    _add(session, extra, "50", "g", ingredient_id=kitchen["halloumi"])
    session.get(Ingredient, kitchen["halloumi"]).unit_cost = Decimal("0.030000")
    session.flush()
    assert modifier_impact(session, R, extra).cost_delta == Decimal("1.50")


# --- allergens --------------------------------------------------------------------------


def test_added_ingredient_adds_its_allergens(session: Session, kitchen):
    extra = _modifier(session, "Extra halloumi")
    _add(session, extra, "50", "g", ingredient_id=kitchen["halloumi"])
    impact = modifier_impact(session, R, extra)
    assert (impact.allergens_added, impact.allergens_removed) == (["milk"], [])


def test_removal_drops_an_allergen_only_from_a_finished_recipe(session: Session, kitchen):
    no_bread = _modifier(session, "No bread")
    _remove(session, no_bread, ingredient_id=kitchen["bread"])
    # Half-entered recipe: the typed labels may list more, so nothing is taken away.
    assert modifier_impact(session, R, no_bread).allergens_removed == []
    _finish(session, kitchen)
    assert modifier_impact(session, R, no_bread).allergens_removed == ["gluten"]


def test_allergen_stays_when_another_component_still_brings_it(session: Session, kitchen):
    add_component(
        session,
        R,
        kitchen["plate"],
        ingredient_id=kitchen["tahini"],
        quantity=Decimal(10),
        unit="g",
    )
    _finish(session, kitchen)
    no_sauce = _modifier(session, "No sauce")
    _remove(session, no_sauce, sub_recipe_id=kitchen["sauce"])
    assert modifier_impact(session, R, no_sauce).allergens_removed == []


def test_modifier_adding_an_unfinished_sub_recipe_removes_no_allergen(session: Session, kitchen):
    # Review regression: the new sauce may still contain gluten, so removing the bread
    # must not drop it while that sauce is unfinished.
    _finish(session, kitchen)
    new_sauce = _recipe(session, "Garlic dip", "200", "g")
    add_component(
        session, R, new_sauce, ingredient_id=kitchen["garlic"], quantity=Decimal(50), unit="g"
    )
    swap = _modifier(session, "Garlic dip instead of bread")
    _remove(session, swap, ingredient_id=kitchen["bread"])
    _add(session, swap, "20", "g", sub_recipe_id=new_sauce)
    assert modifier_impact(session, R, swap).allergens_removed == []

    mark_recipe_complete(session, R, new_sauce)
    assert modifier_impact(session, R, swap).allergens_removed == ["gluten"]


# --- what the service checks ------------------------------------------------------------


def test_only_the_dishs_own_components_can_be_removed(session: Session, kitchen):
    modifier = _modifier(session, "No halloumi")
    with pytest.raises(RecipeError, match="component of the dish"):
        _remove(session, modifier, ingredient_id=kitchen["halloumi"])
    with pytest.raises(RecipeError, match="component of the dish"):
        _remove(session, modifier, ingredient_id=kitchen["tahini"])  # only inside the sauce


def test_added_unit_must_match_the_ingredient_dimension(session: Session, kitchen):
    modifier = _modifier(session, "Extra halloumi")
    with pytest.raises(IncompatibleUnitError):
        _add(session, modifier, "50", "ml", ingredient_id=kitchen["halloumi"])


def test_a_dish_cannot_be_added_to_itself(session: Session, kitchen):
    modifier = _modifier(session, "Double plate")
    with pytest.raises(RecipeCycleError):
        _add(session, modifier, "1", "piece", sub_recipe_id=kitchen["plate"])


def test_effects_need_a_dish_with_a_recipe(session: Session, kitchen):
    modifier = _modifier(session, "Extra halloumi", HUMMUS_ITEM)
    with pytest.raises(RecipeNotFoundError):
        _add(session, modifier, "50", "g", ingredient_id=kitchen["halloumi"])


def test_unknown_modifier_is_rejected(session: Session, kitchen):
    with pytest.raises(ModifierNotFoundError):
        modifier_impact(session, R, uuid.uuid4())


# --- what the database enforces ---------------------------------------------------------


def _rejected_by(connection: Connection, statement) -> str | None:
    savepoint = connection.begin_nested()
    with pytest.raises(DBAPIError) as caught:
        connection.execute(statement)
    savepoint.rollback()
    return caught.value.orig.diag.constraint_name


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"action": "remove", "quantity": Decimal(1), "unit": "g"}, "quantity_matches_action"),
        ({"action": "add", "quantity": None, "unit": None}, "quantity_matches_action"),
        # Review regression: NULL > 0 is NULL, which a CHECK alone would let through.
        ({"action": "add", "quantity": None, "unit": "g"}, "quantity_matches_action"),
        ({"action": "add", "quantity": Decimal(0)}, "quantity_matches_action"),
        ({"action": "double"}, "action_known"),
        ({"unit": "cup"}, "unit_known"),
        ({"sub_recipe_id": "sauce"}, "one_component_kind"),
    ],
)
def test_effect_constraints(session: Session, kitchen, connection, overrides, expected):
    row = {
        "restaurant_id": R, "modifier_id": _modifier(session, "Extra halloumi"),
        "action": "add", "ingredient_id": kitchen["halloumi"], "quantity": Decimal(50),
        "unit": "g",
    }  # fmt: skip
    row |= {key: kitchen.get(value, value) if isinstance(value, str) else value
            for key, value in overrides.items()}  # fmt: skip
    statement = insert(ModifierEffect).values(row)
    assert _rejected_by(connection, statement) == f"ck_modifier_effects_{expected}"


def test_effect_cannot_use_another_restaurants_ingredient(session: Session, kitchen, connection):
    other = uuid.uuid4()
    connection.execute(insert(Restaurant).values(id=other, name="Other (synthetic)"))
    other_salt = uuid.uuid4()
    connection.execute(
        insert(Ingredient).values(
            id=other_salt, restaurant_id=other, name="Salt", base_unit="g",
            unit_cost=Decimal(0), currency="USD",
        )
    )  # fmt: skip
    statement = insert(ModifierEffect).values(
        restaurant_id=R, modifier_id=_modifier(session, "Salted"), action="add",
        ingredient_id=other_salt, quantity=Decimal(1), unit="g",
    )  # fmt: skip
    assert _rejected_by(connection, statement) == "fk_modifier_effects_restaurant_id_ingredients"


def test_modifier_names_are_unique_per_dish(session: Session, kitchen, connection):
    _modifier(session, "No bread")
    statement = insert(Modifier).values(restaurant_id=R, menu_item_id=CHICKEN_ITEM, name="No bread")
    assert _rejected_by(connection, statement) == "uq_modifiers_restaurant_id_menu_item_id_name"


def test_used_ingredient_cannot_be_deleted_and_effects_go_with_their_modifier(
    session: Session, kitchen, connection
):
    extra = _modifier(session, "Extra halloumi")
    _add(session, extra, "50", "g", ingredient_id=kitchen["halloumi"])
    used = delete(Ingredient).where(Ingredient.id == kitchen["halloumi"])
    assert _rejected_by(connection, used) == "fk_modifier_effects_restaurant_id_ingredients"

    connection.execute(delete(Modifier).where(Modifier.id == extra))
    remaining = connection.execute(
        select(ModifierEffect.id).where(ModifierEffect.modifier_id == extra)
    ).all()
    assert remaining == []
