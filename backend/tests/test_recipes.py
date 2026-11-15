"""SCRUM-41: recipes of ingredients and sub-recipes, costed from their components.
SCRUM-43: a dish's allergens are derived from its recipe.
SCRUM-42: an ingredient price change recalculates every dish that uses it.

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
from sqlalchemy import Connection, Engine, delete, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models import (
    Ingredient,
    IngredientCostChange,
    MenuItem,
    MenuItemPrice,
    OrderItem,
    Recipe,
    RecipeComponent,
    Restaurant,
    StaffUser,
)
from app.recipes import (
    IncompatibleUnitError,
    IngredientCostUpdate,
    IngredientNotFoundError,
    RecipeCycleError,
    RecipeError,
    RecipeNotFoundError,
    add_component,
    change_ingredient_cost,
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


# --- price changes (SCRUM-42) -----------------------------------------------------------

FRIES_ITEM = seed_module.seed_id("menu:fries")


@pytest.fixture
def menu(session: Session, kitchen) -> dict[str, uuid.UUID]:
    """Adds two dishes to the worked example: one uses garlic only through the sauce."""

    potato = _ingredient(session, "Potato", "g", "0.002000")
    hummus = _recipe(session, "Hummus plate", "1", "piece", menu_item_id=HUMMUS_ITEM)
    fries = _recipe(session, "Fries", "1", "piece", menu_item_id=FRIES_ITEM)
    add_component(
        session, R, hummus, sub_recipe_id=kitchen["sauce"], quantity=Decimal(100), unit="g"
    )
    add_component(session, R, fries, ingredient_id=potato, quantity=Decimal(200), unit="g")
    return {**kitchen, "hummus": hummus, "fries": fries}


def _price(session: Session, item_id: uuid.UUID) -> Decimal:
    return session.scalar(
        select(MenuItemPrice.amount).where(
            MenuItemPrice.menu_item_id == item_id, MenuItemPrice.valid_to.is_(None)
        )
    )


def test_price_change_recalculates_every_dish_that_uses_the_ingredient(session: Session, menu):
    menu_price = _price(session, CHICKEN_ITEM)

    update_ = change_ingredient_cost(session, R, menu["garlic"], Decimal("0.02"))

    # Sauce batch 2.225 -> 2.85, so 0.00445 -> 0.0057 per g (see the worked example).
    moved = {
        dish.name: (dish.before.batch_cost, dish.before.unit_cost, dish.after.batch_cost,
                    dish.after.unit_cost)
        for dish in update_.dishes
    }  # fmt: skip
    assert list(moved) == ["Chicken plate", "Hummus plate"]  # Fries do not use garlic
    assert moved["Chicken plate"] == (
        Decimal("3.478"),
        Decimal("3.48"),
        Decimal("3.528"),
        Decimal("3.53"),
    )
    assert moved["Hummus plate"] == (
        Decimal("0.445"),
        Decimal("0.45"),
        Decimal("0.57"),
        Decimal("0.57"),
    )
    assert {dish.menu_item_id for dish in update_.dishes} == {CHICKEN_ITEM, HUMMUS_ITEM}
    assert all(dish.after.currency == "USD" for dish in update_.dishes)
    # Reading the cost afterwards gives the new figure; menu prices are never repriced.
    assert recipe_cost(session, R, menu["plate"]).unit_cost == Decimal("3.53")
    assert _price(session, CHICKEN_ITEM) == menu_price


def test_price_change_is_recorded_with_old_and_new_cost(session: Session, menu):
    chef = StaffUser(login="chef.test", password_hash="synthetic-hash")
    session.add(chef)
    session.flush()

    update_ = change_ingredient_cost(session, R, menu["bread"], Decimal("0.35"), changed_by=chef.id)

    history = session.scalars(
        select(IngredientCostChange).where(IngredientCostChange.ingredient_id == menu["bread"])
    ).all()
    assert history == [update_.change]
    row = history[0]
    assert (row.restaurant_id, row.old_unit_cost, row.new_unit_cost, row.changed_by) == (
        R, Decimal("0.300000"), Decimal("0.35"), chef.id
    )  # fmt: skip
    session.refresh(row)
    assert row.changed_at is not None
    assert session.get(Ingredient, menu["bread"]).unit_cost == Decimal("0.35")


def test_same_price_records_nothing(session: Session, menu):
    update_ = change_ingredient_cost(session, R, menu["garlic"], Decimal("0.010"))

    assert update_ == IngredientCostUpdate(change=None, dishes=[])
    assert session.scalar(select(func.count()).select_from(IngredientCostChange)) == 0


@pytest.mark.parametrize(
    "cost",
    [Decimal("-0.01"), Decimal("0.0000001"), Decimal("NaN"), 0.02, Decimal(100_000_000)],
)
def test_invalid_price_is_rejected_and_nothing_changes(session: Session, menu, cost):
    with pytest.raises(RecipeError):
        change_ingredient_cost(session, R, menu["garlic"], cost)

    assert session.get(Ingredient, menu["garlic"]).unit_cost == Decimal("0.010000")
    assert session.scalar(select(func.count()).select_from(IngredientCostChange)) == 0


def test_price_of_unknown_or_other_restaurants_ingredient_cannot_change(session: Session, menu):
    with pytest.raises(IngredientNotFoundError):
        change_ingredient_cost(session, R, uuid.uuid4(), Decimal(1))
    with pytest.raises(IngredientNotFoundError):
        change_ingredient_cost(session, uuid.uuid4(), menu["garlic"], Decimal(1))


def test_cost_history_constraints(session: Session, menu, connection):
    row = {"restaurant_id": R, "ingredient_id": menu["garlic"]}
    table = IngredientCostChange.__table__
    unchanged = insert(table).values(**row, old_unit_cost=1, new_unit_cost=1)
    negative = insert(table).values(**row, old_unit_cost=1, new_unit_cost=-1)
    foreign = insert(table).values(
        restaurant_id=uuid.uuid4(), ingredient_id=menu["garlic"], old_unit_cost=1, new_unit_cost=2
    )

    assert _rejected_by(connection, unchanged) == "ck_ingredient_cost_changes_cost_changes"
    assert _rejected_by(connection, negative) == (
        "ck_ingredient_cost_changes_new_unit_cost_not_negative"
    )
    assert _rejected_by(connection, foreign) == (
        "fk_ingredient_cost_changes_restaurant_id_ingredients"
    )


# --- a price committed by someone else meanwhile (two sessions, committed data) ----------


@pytest.fixture
def committed_menu(migrated_engine: Engine):
    """Garlic sauce and the Hummus plate committed, so two sessions can see them."""

    def clear() -> None:
        with migrated_engine.begin() as connection:
            connection.execute(
                text("TRUNCATE restaurants, staff_users, staff_login_limits CASCADE")
            )

    clear()
    with Session(migrated_engine) as session:
        seed_module.seed(session)
        garlic = _ingredient(session, "Garlic", "g", "0.010000")
        oil = _ingredient(session, "Sunflower oil", "ml", "0.004000")
        sauce = _recipe(session, "Garlic sauce", "500", "g")
        hummus = _recipe(session, "Hummus plate", "1", "piece", menu_item_id=HUMMUS_ITEM)
        add_component(session, R, sauce, ingredient_id=garlic, quantity=Decimal(50), unit="g",
                      yield_percent=Decimal(80))  # fmt: skip
        add_component(session, R, sauce, ingredient_id=oil, quantity=Decimal(400), unit="ml")
        add_component(session, R, hummus, sub_recipe_id=sauce, quantity=Decimal(100), unit="g")
        session.commit()
    try:
        yield garlic
    finally:
        clear()


def _set_cost_elsewhere(engine: Engine, ingredient_id: uuid.UUID, cost: str) -> None:
    with Session(engine) as other:
        other.get(Ingredient, ingredient_id).unit_cost = Decimal(cost)
        other.commit()


@pytest.mark.parametrize(
    ("requested", "after_batch"),
    [("0.03", Decimal("0.695")), ("0.01", Decimal("0.445"))],  # 0.01 was A's stale price
)
def test_price_change_sees_a_price_committed_since_the_session_loaded_it(
    migrated_engine: Engine, committed_menu, requested, after_batch
):
    garlic = committed_menu
    with Session(migrated_engine) as session_a:
        held = session_a.get(Ingredient, garlic)  # A keeps the instance at 0.01
        assert held.unit_cost == Decimal("0.010000")

        _set_cost_elsewhere(migrated_engine, garlic, "0.02")
        update_ = change_ingredient_cost(session_a, R, garlic, Decimal(requested))

        assert update_.change is not None  # never a no-op against a stale price
        assert (update_.change.old_unit_cost, update_.change.new_unit_cost) == (
            Decimal("0.020000"), Decimal(requested)
        )  # fmt: skip
        # Hummus plate = 100 g of sauce; sauce batch = 62.5 g garlic + 1.60 of oil per 500 g.
        [hummus] = update_.dishes
        assert hummus.before.batch_cost == Decimal("0.57")  # costed at 0.02, not 0.01
        assert hummus.after.batch_cost == after_batch
        session_a.commit()
