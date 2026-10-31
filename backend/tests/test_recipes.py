"""SCRUM-41: recipes of ingredients and sub-recipes, costed from their components.
SCRUM-43: a dish's allergens are derived from its recipe.

Worked example used below (USD, synthetic costs):

    Garlic sauce (sub-recipe) yields 500 g
        garlic  50 g at 80 % yield  -> 62.5 g x 0.010000 = 0.625
        oil     0.4 l = 400 ml      -> 400 ml x 0.004000 = 1.600
        batch 2.225 -> 0.00445 per g
    Chicken plate (dish) yields 1 piece
        chicken      0.25 kg = 250 g x 0.012000 = 3.000
        garlic sauce 40 g x 0.00445            = 0.178
        bread        1 piece x 0.300000        = 0.300
        batch 3.478 -> 3.48 per piece
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import Connection, delete, insert, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models import Ingredient, MenuItem, OrderItem, Recipe, RecipeComponent, Restaurant
from app.recipes import (
    IncompatibleUnitError,
    RecipeCycleError,
    RecipeError,
    RecipeNotFoundError,
    add_component,
    convert,
    mark_recipe_complete,
    recipe_allergens,
    recipe_cost,
    sync_dish_allergens,
)
from scripts import seed as seed_module

R = seed_module.RESTAURANT_ID
CHICKEN_ITEM = seed_module.seed_id("menu:chicken")

# --- unit conversion (no database) ------------------------------------------------------


@pytest.mark.parametrize(
    ("quantity", "from_unit", "to_unit", "expected"),
    [
        ("0.25", "kg", "g", "250"),
        ("400", "ml", "l", "0.4"),
        ("1.5", "l", "ml", "1500"),
        ("3", "piece", "piece", "3"),
    ],
)
def test_units_convert_exactly_within_a_dimension(quantity, from_unit, to_unit, expected):
    assert convert(Decimal(quantity), from_unit, to_unit) == Decimal(expected)


@pytest.mark.parametrize(("from_unit", "to_unit"), [("g", "ml"), ("kg", "piece"), ("l", "g")])
def test_units_never_convert_across_dimensions(from_unit, to_unit):
    with pytest.raises(IncompatibleUnitError):
        convert(Decimal(1), from_unit, to_unit)


# --- fixtures ---------------------------------------------------------------------------


@pytest.fixture
def session(connection: Connection):
    with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
        seed_module.seed(session)
        session.flush()
        yield session


def _ingredient(session: Session, name: str, base_unit: str, unit_cost: str, **extra) -> uuid.UUID:
    ingredient = Ingredient(
        restaurant_id=R,
        name=name,
        base_unit=base_unit,
        unit_cost=Decimal(unit_cost),
        currency="USD",
        **extra,
    )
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


@pytest.fixture
def kitchen(session: Session) -> dict[str, uuid.UUID]:
    ids = {
        "garlic": _ingredient(session, "Garlic", "g", "0.010000", allergens=[]),
        "oil": _ingredient(session, "Sunflower oil", "ml", "0.004000"),
        "chicken": _ingredient(session, "Chicken breast", "g", "0.012000"),
        "bread": _ingredient(session, "Flatbread", "piece", "0.300000", allergens=["gluten"]),
        "sauce": _recipe(session, "Garlic sauce", "500", "g"),
        "plate": _recipe(session, "Chicken plate", "1", "piece", menu_item_id=CHICKEN_ITEM),
    }
    add = add_component
    add(session, R, ids["sauce"], ingredient_id=ids["garlic"], quantity=Decimal(50), unit="g",
        yield_percent=Decimal(80))  # fmt: skip
    add(session, R, ids["sauce"], ingredient_id=ids["oil"], quantity=Decimal("0.4"), unit="l")
    add(session, R, ids["plate"], ingredient_id=ids["chicken"], quantity=Decimal("0.25"), unit="kg")
    add(session, R, ids["plate"], sub_recipe_id=ids["sauce"], quantity=Decimal(40), unit="g")
    add(session, R, ids["plate"], ingredient_id=ids["bread"], quantity=Decimal(1), unit="piece")
    return ids


def _rejected_by(connection: Connection, statement) -> str | None:
    savepoint = connection.begin_nested()
    with pytest.raises(DBAPIError) as caught:
        connection.execute(statement)
    savepoint.rollback()
    return caught.value.orig.diag.constraint_name


# --- costing ----------------------------------------------------------------------------


def test_sub_recipe_cost_includes_quantity_unit_and_yield(session: Session, kitchen):
    cost = recipe_cost(session, R, kitchen["sauce"])

    assert cost.batch_cost == Decimal("2.225")
    assert cost.unit_cost == Decimal("0.00")  # 0.00445 per g rounds to zero cents
    assert (cost.yield_unit, cost.currency) == ("g", "USD")


def test_dish_cost_is_calculated_from_its_recipe(session: Session, kitchen):
    cost = recipe_cost(session, R, kitchen["plate"])

    assert cost.batch_cost == Decimal("3.478")
    assert cost.unit_cost == Decimal("3.48")
    assert cost.yield_unit == "piece"


def test_sub_recipe_cost_flows_into_every_dish_that_uses_it(session: Session, kitchen):
    wrap = _recipe(session, "Chicken wrap", "2", "piece")
    add_component(session, R, wrap, sub_recipe_id=kitchen["sauce"], quantity=Decimal(100), unit="g")
    assert recipe_cost(session, R, wrap).batch_cost == Decimal("0.445")

    session.execute(
        update(Ingredient)
        .where(Ingredient.id == kitchen["garlic"])
        .values(unit_cost=Decimal("0.02"))
    )
    session.expire_all()

    # Sauce batch: 62.5 g x 0.02 + 1.6 = 2.85 -> 0.0057 per g.
    assert recipe_cost(session, R, kitchen["plate"]).batch_cost == Decimal("3.528")
    wrap_cost = recipe_cost(session, R, wrap)
    assert wrap_cost.batch_cost == Decimal("0.57")
    assert wrap_cost.unit_cost == Decimal("0.29")  # 0.285 per piece, rounded half up


def test_recipe_without_components_costs_nothing(session: Session):
    recipe = _recipe(session, "Empty draft", "1", "piece")
    assert recipe_cost(session, R, recipe).batch_cost == Decimal(0)


# --- validation the database cannot do --------------------------------------------------


def test_component_unit_must_match_the_ingredient_dimension(session: Session, kitchen):
    with pytest.raises(IncompatibleUnitError):
        add_component(
            session,
            R,
            kitchen["plate"],
            ingredient_id=kitchen["oil"],
            quantity=Decimal(5),
            unit="g",
        )


def test_sub_recipes_cannot_form_a_cycle(session: Session, kitchen):
    with pytest.raises(RecipeCycleError):
        add_component(
            session, R, kitchen["sauce"], sub_recipe_id=kitchen["plate"], quantity=Decimal(1),
            unit="piece",
        )  # fmt: skip
    with pytest.raises(RecipeCycleError):
        add_component(
            session, R, kitchen["sauce"], sub_recipe_id=kitchen["sauce"], quantity=Decimal(1),
            unit="g",
        )  # fmt: skip


def test_component_is_exactly_one_ingredient_or_sub_recipe(session: Session, kitchen):
    with pytest.raises(RecipeError):
        add_component(session, R, kitchen["plate"], quantity=Decimal(1), unit="g")


# --- database constraints ---------------------------------------------------------------


def _component_row(kitchen, **overrides) -> dict:
    row = {
        "restaurant_id": R,
        "recipe_id": kitchen["sauce"],
        "ingredient_id": kitchen["chicken"],
        "quantity": Decimal(1),
        "unit": "g",
    }
    return row | overrides


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"sub_recipe_id": "plate"}, "ck_recipe_components_one_component_kind"),
        ({"ingredient_id": None}, "ck_recipe_components_one_component_kind"),
        ({"quantity": Decimal(0)}, "ck_recipe_components_quantity_positive"),
        ({"unit": "cup"}, "ck_recipe_components_unit_known"),
        ({"yield_percent": Decimal(0)}, "ck_recipe_components_yield_percent_range"),
        ({"yield_percent": Decimal("100.01")}, "ck_recipe_components_yield_percent_range"),
        (
            {"ingredient_id": None, "sub_recipe_id": "sauce"},
            "ck_recipe_components_not_self",
        ),
    ],
)
def test_component_constraints(session: Session, kitchen, connection, overrides, expected):
    resolved = {k: kitchen.get(v, v) if isinstance(v, str) else v for k, v in overrides.items()}
    statement = insert(RecipeComponent).values(_component_row(kitchen, **resolved))
    assert _rejected_by(connection, statement) == expected


def test_component_cannot_use_another_restaurants_ingredient(session: Session, kitchen, connection):
    other = uuid.uuid4()
    connection.execute(insert(Restaurant).values(id=other, name="Other (synthetic)"))
    other_ingredient = uuid.uuid4()
    connection.execute(
        insert(Ingredient).values(
            id=other_ingredient, restaurant_id=other, name="Salt", base_unit="g",
            unit_cost=Decimal(0), currency="USD",
        )
    )  # fmt: skip
    statement = insert(RecipeComponent).values(
        _component_row(kitchen, ingredient_id=other_ingredient)
    )
    assert _rejected_by(connection, statement) == "fk_recipe_components_restaurant_id_ingredients"


def test_ingredient_cost_uses_the_restaurants_menu_currency(session: Session, connection):
    statement = insert(Ingredient).values(
        restaurant_id=R, name="Lemon", base_unit="piece", unit_cost=Decimal(1), currency="LBP"
    )
    assert _rejected_by(connection, statement) == "fk_ingredients_restaurant_id_restaurants"


def test_sub_recipe_cannot_reference_a_nonexistent_restaurant(session: Session, connection):
    statement = insert(Recipe).values(
        restaurant_id=uuid.uuid4(), name="Orphan sauce", yield_quantity=Decimal(500),
        yield_unit="g", menu_item_id=None,
    )  # fmt: skip
    assert _rejected_by(connection, statement) == "fk_recipes_restaurant_id_restaurants"


def test_menu_item_has_at_most_one_recipe(session: Session, kitchen, connection):
    statement = insert(Recipe).values(
        restaurant_id=R, name="Second chicken recipe", yield_quantity=Decimal(1),
        yield_unit="piece", menu_item_id=CHICKEN_ITEM,
    )  # fmt: skip
    assert _rejected_by(connection, statement) == "uq_recipes_restaurant_id_menu_item_id"


def test_used_ingredients_and_sub_recipes_cannot_be_deleted(session: Session, kitchen, connection):
    used_ingredient = delete(Ingredient).where(Ingredient.id == kitchen["garlic"])
    assert _rejected_by(connection, used_ingredient) == (
        "fk_recipe_components_restaurant_id_ingredients"
    )
    used_sub_recipe = delete(Recipe).where(Recipe.id == kitchen["sauce"])
    assert _rejected_by(connection, used_sub_recipe) == "fk_recipe_components_sub_recipe_id_recipes"


def test_deleting_a_dish_recipe_removes_its_components(session: Session, kitchen, connection):
    connection.execute(delete(Recipe).where(Recipe.id == kitchen["plate"]))
    remaining = connection.execute(
        RecipeComponent.__table__.select().where(RecipeComponent.recipe_id == kitchen["plate"])
    ).all()
    assert remaining == []


# --- derived allergens (SCRUM-43) -------------------------------------------------------
#
# Policy: a dish's allergens are derived only once its recipe and every sub-recipe it
# uses are marked complete; until then the hand-entered labels stay.

HUMMUS_ITEM = seed_module.seed_id("menu:hummus")  # seeded with typed labels Sesame, Wheat


def _menu_allergens(session: Session, item_id: uuid.UUID) -> list[str]:
    session.expire_all()
    return session.scalar(select(MenuItem.allergens).where(MenuItem.id == item_id))


def _finish(session: Session, *recipe_ids: uuid.UUID) -> None:
    for recipe_id in recipe_ids:
        mark_recipe_complete(session, R, recipe_id)


def test_half_entered_recipe_keeps_the_typed_labels(session: Session, kitchen):
    hummus = _recipe(session, "Hummus recipe", "1", "piece", menu_item_id=HUMMUS_ITEM)
    add_component(
        session, R, hummus, sub_recipe_id=kitchen["sauce"], quantity=Decimal(20), unit="g"
    )
    # The recipe so far derives no allergens, but it is not finished, so nothing is hidden.
    assert recipe_allergens(session, R, hummus) == []
    assert _menu_allergens(session, HUMMUS_ITEM) == ["Sesame", "Wheat"]


def test_finished_recipe_derives_the_dishs_allergens(session: Session, kitchen):
    _finish(session, kitchen["sauce"], kitchen["plate"])
    assert recipe_allergens(session, R, kitchen["plate"]) == ["gluten"]
    assert _menu_allergens(session, CHICKEN_ITEM) == ["gluten"]


def test_dish_waits_until_its_sub_recipes_are_finished(session: Session, kitchen):
    session.execute(update(MenuItem).where(MenuItem.id == CHICKEN_ITEM).values(allergens=["typed"]))
    _finish(session, kitchen["plate"])
    assert _menu_allergens(session, CHICKEN_ITEM) == ["typed"]
    _finish(session, kitchen["sauce"])
    assert _menu_allergens(session, CHICKEN_ITEM) == ["gluten"]


def test_editing_one_recipe_leaves_other_dishes_alone(session: Session, kitchen):
    hummus = _recipe(session, "Hummus recipe", "1", "piece", menu_item_id=HUMMUS_ITEM)
    tahini = _ingredient(session, "Tahini", "g", "0.015000", allergens=["sesame"])
    add_component(session, R, hummus, ingredient_id=tahini, quantity=Decimal(30), unit="g")
    _finish(session, hummus)
    session.execute(
        update(MenuItem).where(MenuItem.id == HUMMUS_ITEM).values(allergens=["sesame", "kept"])
    )
    _finish(session, kitchen["sauce"], kitchen["plate"])
    yolk = _ingredient(session, "Egg yolk", "g", "0.020000", allergens=["egg"])
    add_component(session, R, kitchen["plate"], ingredient_id=yolk, quantity=Decimal(5), unit="g")

    assert _menu_allergens(session, CHICKEN_ITEM) == ["egg", "gluten"]
    assert _menu_allergens(session, HUMMUS_ITEM) == ["sesame", "kept"]


def test_sub_recipe_allergens_reach_every_finished_dish_that_uses_it(session: Session, kitchen):
    hummus = _recipe(session, "Hummus recipe", "1", "piece", menu_item_id=HUMMUS_ITEM)
    add_component(
        session, R, hummus, sub_recipe_id=kitchen["sauce"], quantity=Decimal(20), unit="g"
    )
    _finish(session, kitchen["sauce"], kitchen["plate"], hummus)
    assert _menu_allergens(session, HUMMUS_ITEM) == []

    yolk = _ingredient(session, "Egg yolk", "g", "0.020000", allergens=["egg", "egg"])
    add_component(session, R, kitchen["sauce"], ingredient_id=yolk, quantity=Decimal(30), unit="g")

    assert recipe_allergens(session, R, kitchen["sauce"]) == ["egg"]
    assert _menu_allergens(session, CHICKEN_ITEM) == ["egg", "gluten"]
    assert _menu_allergens(session, HUMMUS_ITEM) == ["egg"]


def test_changed_ingredient_allergens_resync_dishes_but_not_past_orders(session: Session, kitchen):
    _finish(session, kitchen["sauce"], kitchen["plate"])
    session.execute(
        update(Ingredient)
        .where(Ingredient.id == kitchen["chicken"])
        .values(allergens=["sulphites"])
    )
    sync_dish_allergens(session, R)

    assert _menu_allergens(session, CHICKEN_ITEM) == ["gluten", "sulphites"]
    snapshots = session.scalars(
        select(OrderItem.allergens).where(OrderItem.menu_item_id == CHICKEN_ITEM)
    ).all()
    assert snapshots and all(labels == [] for labels in snapshots)


def test_menu_items_without_a_recipe_keep_their_entered_labels(session: Session, kitchen):
    sync_dish_allergens(session, R)
    assert _menu_allergens(session, HUMMUS_ITEM) == ["Sesame", "Wheat"]


def test_unknown_recipe_cannot_be_marked_complete(session: Session):
    with pytest.raises(RecipeNotFoundError):
        mark_recipe_complete(session, R, uuid.uuid4())
