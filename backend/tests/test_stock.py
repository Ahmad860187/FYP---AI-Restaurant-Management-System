"""SCRUM-44 (US-011d): recipe components come off stock as each dish sells.

Uses the SCRUM-41 worked example (tests/test_recipes.py). One Chicken plate uses:

    chicken       0.25 kg                     = 250 g
    garlic sauce  40 g of a 500 g batch       = 0.08 batch
        garlic    50 g at 80 % -> 62.5 g x 0.08 = 5 g
        oil       0.4 l = 400 ml x 0.08         = 32 ml
    bread         1 piece

The seeded sample order (table T12) has 2 hummus, 1 chicken plate and 2 lemonades.
"""

import logging
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import Connection, delete, func, insert, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import stock
from app.models import (
    Ingredient,
    Modifier,
    OrderItem,
    Recipe,
    RecipeComponent,
    StockMovement,
    StockProcessedOrderLine,
)
from app.modifiers import add_modifier_effect
from app.recipes import RecipeError, add_component
from app.stock import deplete_stock_for_order, record_sale, record_stock_change, stock_on_hand
from scripts import seed as seed_module
from tests import test_ordering_api as ordering_api
from tests import test_recipes as recipes

R = seed_module.RESTAURANT_ID
ORDER = seed_module.SAMPLE_ORDER_ID
CHICKEN_ITEM = seed_module.seed_id("menu:chicken")
LEMONADE_ITEM = seed_module.seed_id("menu:lemonade")
HUMMUS_ITEM = seed_module.seed_id("menu:hummus")
CHICKEN_LINE = seed_module.seed_id("order:sample-1:item:chicken")
LEMONADE_LINE = seed_module.seed_id("order:sample-1:item:lemonade")

# Shared fixtures: seeded savepoint session and the worked-example kitchen.
session = recipes.session
kitchen = recipes.kitchen
api = ordering_api.api


def _sales(session: Session, line_id: uuid.UUID) -> dict[uuid.UUID, Decimal]:
    return {
        movement.ingredient_id: movement.quantity
        for movement in session.scalars(
            select(StockMovement).where(StockMovement.order_item_id == line_id)
        )
    }


def _modifier(session: Session, name: str, **effect) -> uuid.UUID:
    modifier = Modifier(restaurant_id=R, menu_item_id=CHICKEN_ITEM, name=name)
    session.add(modifier)
    session.flush()
    add_modifier_effect(session, R, modifier.id, **effect)
    return modifier.id


# --- deduction ---------------------------------------------------------------------------


def test_sold_dish_deducts_its_components_through_sub_recipes(session: Session, kitchen):
    record_stock_change(session, R, kitchen["chicken"], Decimal(1000), kind="delivery")

    used = deplete_stock_for_order(session, R, ORDER)

    expected = {
        kitchen["chicken"]: Decimal(-250),
        kitchen["garlic"]: Decimal(-5),
        kitchen["oil"]: Decimal(-32),
        kitchen["bread"]: Decimal(-1),
    }
    assert _sales(session, CHICKEN_LINE) == expected
    assert used == {CHICKEN_LINE: {k: -v for k, v in expected.items()}}  # no recipe, no rows
    assert stock_on_hand(session, R, [kitchen["chicken"]]) == {kitchen["chicken"]: Decimal(750)}
    # Stock may go negative: nothing was delivered, the sale still counts.
    assert stock_on_hand(session, R)[kitchen["bread"]] == Decimal(-1)


def test_modifiers_change_what_is_deducted(session: Session, kitchen):
    no_bread = _modifier(session, "No bread", action="remove", ingredient_id=kitchen["bread"])
    extra_sauce = _modifier(
        session,
        "Extra garlic sauce",
        action="add",
        sub_recipe_id=kitchen["sauce"],
        quantity=Decimal(20),
        unit="g",
    )

    deplete_stock_for_order(session, R, ORDER, {CHICKEN_LINE: [no_bread, extra_sauce]})

    # 20 g more sauce is 0.04 batch: garlic +2.5 g, oil +16 ml; bread is left off.
    assert _sales(session, CHICKEN_LINE) == {
        kitchen["chicken"]: Decimal(-250),
        kitchen["garlic"]: Decimal("-7.5"),
        kitchen["oil"]: Decimal(-48),
    }


def test_line_quantity_and_recipe_yield_scale_the_deduction(session: Session):
    lemon = recipes._ingredient(session, "Lemon juice", "ml", "0.010000")
    jug = recipes._recipe(session, "Lemonade jug", "3", "piece", menu_item_id=LEMONADE_ITEM)
    add_component(session, R, jug, ingredient_id=lemon, quantity=Decimal(100), unit="ml")

    deplete_stock_for_order(session, R, ORDER)

    # 100 ml makes 3 glasses; 2 glasses sold = 66.666… ml, rounded half up to 0.001 ml.
    assert _sales(session, LEMONADE_LINE) == {lemon: Decimal("-66.667")}


def test_an_order_is_deducted_only_once(session: Session, kitchen):
    deplete_stock_for_order(session, R, ORDER)

    assert deplete_stock_for_order(session, R, ORDER) == {}
    assert len(_sales(session, CHICKEN_LINE)) == 4


def _processed(session: Session) -> set[uuid.UUID]:
    return set(session.scalars(select(StockProcessedOrderLine.order_item_id)))


def test_every_line_is_marked_even_when_it_used_nothing(session: Session, kitchen):
    used = deplete_stock_for_order(session, R, ORDER)

    # Hummus and lemonade have no recipe: no sale rows, but still marked as processed.
    assert set(used) == {CHICKEN_LINE}
    assert LEMONADE_LINE in _processed(session)
    assert len(_processed(session)) == 3


@pytest.mark.parametrize("outcome", ["no recipe", "empty recipe", "rounds to zero"])
def test_a_line_that_used_nothing_is_not_deducted_after_its_recipe_changes(
    session: Session, outcome
):
    lemon = recipes._ingredient(session, "Lemon juice", "ml", "0.010000")
    if outcome != "no recipe":
        jug = recipes._recipe(session, "Lemonade jug", "10", "piece", menu_item_id=LEMONADE_ITEM)
        if outcome == "rounds to zero":  # 0.001 ml / 10 glasses x 2 sold = 0.0002 -> 0.000
            add_component(session, R, jug, ingredient_id=lemon, quantity=Decimal("0.001"),
                          unit="ml")  # fmt: skip
    deplete_stock_for_order(session, R, ORDER)
    assert _sales(session, LEMONADE_LINE) == {}
    assert LEMONADE_LINE in _processed(session)

    # The recipe changes after the sale; a retry must not deduct the old sale with it.
    session.execute(delete(RecipeComponent).where(RecipeComponent.ingredient_id == lemon))
    session.execute(delete(Recipe).where(Recipe.menu_item_id == LEMONADE_ITEM))
    jug = recipes._recipe(session, "New jug", "1", "piece", menu_item_id=LEMONADE_ITEM)
    add_component(session, R, jug, ingredient_id=lemon, quantity=Decimal(100), unit="ml")
    session.expire_all()

    assert deplete_stock_for_order(session, R, ORDER) == {}
    assert _sales(session, LEMONADE_LINE) == {}


@pytest.mark.parametrize("problem", ["other dish", "not in recipe", "unknown"])
def test_wrong_modifiers_are_refused_and_nothing_is_deducted(session: Session, kitchen, problem):
    if problem == "other dish":
        modifier = Modifier(restaurant_id=R, menu_item_id=HUMMUS_ITEM, name="No tahini")
        session.add(modifier)
        session.flush()
        chosen = modifier.id
    elif problem == "not in recipe":  # the recipe changed after the modifier was defined
        chosen = _modifier(session, "No bread", action="remove", ingredient_id=kitchen["bread"])
        session.execute(
            delete(RecipeComponent).where(RecipeComponent.ingredient_id == kitchen["bread"])
        )
        session.expire_all()
    else:
        chosen = uuid.uuid4()

    with pytest.raises(RecipeError):
        deplete_stock_for_order(session, R, ORDER, {CHICKEN_LINE: [chosen]})
    assert _sales(session, CHICKEN_LINE) == {}


def test_failed_deduction_never_fails_the_sale(session: Session, kitchen, monkeypatch, caplog):
    def broken(*args, **kwargs):
        raise RecipeError("broken recipe")

    monkeypatch.setattr(stock, "dish_usage", broken)
    with caplog.at_level(logging.WARNING, logger="app.stock"):
        record_sale(session, R, ORDER)

    assert _sales(session, CHICKEN_LINE) == {}
    assert _processed(session) == set()  # a retry may still deduct it
    assert "Stock was not deducted" in caplog.text
    # The surrounding transaction is still usable.
    assert session.get(Recipe, kitchen["plate"]) is not None


@pytest.mark.parametrize(
    ("kind", "quantity"), [("sale", Decimal(1)), ("waste", Decimal(1)), ("delivery", 1)]
)
def test_manual_stock_changes_are_validated(session: Session, kitchen, kind, quantity):
    with pytest.raises(ValueError):
        record_stock_change(session, R, kitchen["oil"], quantity, kind=kind)


# --- database rules -----------------------------------------------------------------------


def _rejected_by(connection: Connection, statement) -> str | None:
    savepoint = connection.begin_nested()
    with pytest.raises(DBAPIError) as caught:
        connection.execute(statement)
    savepoint.rollback()
    return caught.value.orig.diag.constraint_name


SALE_RULE = "ck_stock_movements_sale_matches_order_item"
TENANT_FK = "fk_stock_movements_restaurant_id_ingredients"


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"kind": "sale", "quantity": -1}, SALE_RULE),
        ({"kind": "sale", "quantity": 1, "order_item_id": CHICKEN_LINE}, SALE_RULE),
        ({"kind": "delivery", "quantity": -1}, "ck_stock_movements_delivery_adds_stock"),
        ({"kind": "adjustment", "quantity": 0}, "ck_stock_movements_quantity_not_zero"),
        ({"kind": "waste", "quantity": 1}, "ck_stock_movements_kind_known"),
        ({"kind": "delivery", "quantity": 1, "restaurant_id": uuid.uuid4()}, TENANT_FK),
    ],
)  # fmt: skip
def test_stock_movement_constraints(session: Session, kitchen, connection, values, expected):
    row = {"restaurant_id": R, "ingredient_id": kitchen["oil"], **values}
    statement = insert(StockMovement.__table__).values(**row)
    assert _rejected_by(connection, statement) == expected


def test_a_line_cannot_be_deducted_twice_for_one_ingredient(session: Session, kitchen, connection):
    deplete_stock_for_order(session, R, ORDER)
    again = insert(StockMovement.__table__).values(
        restaurant_id=R,
        ingredient_id=kitchen["oil"],
        kind="sale",
        quantity=-1,
        order_item_id=CHICKEN_LINE,
    )
    assert _rejected_by(connection, again) == "uq_stock_movements_sale"


# --- real orders through the HTTP API (sale recorded -> stock deducted) ------------------


@pytest.fixture
def hummus_recipe(api):
    _, engine = api
    with Session(engine) as session, session.begin():
        chickpeas = Ingredient(
            restaurant_id=R, name="Chickpeas", base_unit="g", unit_cost=Decimal("0.004"),
            currency="USD",
        )  # fmt: skip
        session.add(chickpeas)
        session.flush()
        plate = Recipe(
            restaurant_id=R, name="Hummus", yield_quantity=Decimal(1), yield_unit="piece",
            menu_item_id=HUMMUS_ITEM,
        )  # fmt: skip
        session.add(plate)
        session.flush()
        add_component(session, R, plate.id, ingredient_id=chickpeas.id, quantity=Decimal(150),
                      unit="g")  # fmt: skip
        ids = chickpeas.id, plate.id
    yield ids
    with Session(engine) as session, session.begin():  # leave no committed rows behind
        session.execute(delete(StockMovement).where(StockMovement.ingredient_id == ids[0]))
        session.execute(delete(RecipeComponent).where(RecipeComponent.recipe_id == ids[1]))
        session.execute(delete(Recipe).where(Recipe.id == ids[1]))
        session.execute(delete(Ingredient).where(Ingredient.id == ids[0]))


def _chickpeas_used(engine, chickpeas: uuid.UUID) -> Decimal | None:
    with Session(engine) as session:
        return stock_on_hand(session, R, [chickpeas]).get(chickpeas)


def test_placing_an_order_deducts_stock(api, hummus_recipe):
    client, engine = api
    chickpeas, _ = hummus_recipe
    payload = ordering_api.body("hummus", "hummus", channel="dine_in")

    assert ordering_api.post(client, payload).status_code == 201

    assert _chickpeas_used(engine, chickpeas) == Decimal(-300)  # two lines of 150 g


def test_order_is_saved_even_when_stock_cannot_be_deducted(api, hummus_recipe, monkeypatch):
    client, engine = api
    chickpeas, _ = hummus_recipe

    def broken(*args, **kwargs):
        raise RecipeError("broken recipe")

    monkeypatch.setattr(stock, "dish_usage", broken)

    assert ordering_api.post(client).status_code == 201
    assert _chickpeas_used(engine, chickpeas) is None


@pytest.fixture
def overflowing_recipe(api):
    """A dish whose stock usage is ~1e87 g: too large to round, so the deduction fails."""
    _, engine = api
    huge, tiny = Decimal("999999999.999"), Decimal("0.001")
    with Session(engine) as session, session.begin():
        chickpeas = Ingredient(
            restaurant_id=R, name="Chickpeas", base_unit="g", unit_cost=Decimal("0.004"),
            currency="USD",
        )  # fmt: skip
        session.add(chickpeas)
        session.flush()
        recipe_ids = []
        part = {"ingredient_id": chickpeas.id}
        for level in range(8):  # seven sub-recipe edges below the dish
            dish = level == 7
            recipe = Recipe(
                restaurant_id=R, name="Hummus" if dish else f"Base {level}",
                yield_quantity=Decimal(1) if dish else tiny, yield_unit="piece" if dish else "g",
                menu_item_id=HUMMUS_ITEM if dish else None,
            )  # fmt: skip
            session.add(recipe)
            session.flush()
            add_component(session, R, recipe.id, quantity=huge, unit="g", **part)
            recipe_ids.append(recipe.id)
            part = {"sub_recipe_id": recipe.id}
        chickpeas_id = chickpeas.id
    yield chickpeas_id
    with Session(engine) as session, session.begin():  # leave no committed rows behind
        for recipe_id in reversed(recipe_ids):
            session.execute(delete(RecipeComponent).where(RecipeComponent.recipe_id == recipe_id))
            session.execute(delete(Recipe).where(Recipe.id == recipe_id))
        session.execute(delete(Ingredient).where(Ingredient.id == chickpeas_id))


def test_order_is_saved_even_when_usage_is_too_large_to_round(api, overflowing_recipe, caplog):
    client, engine = api

    with caplog.at_level(logging.WARNING, logger="app.stock"):
        response = ordering_api.post(client)

    assert response.status_code == 201
    assert "Stock was not deducted" in caplog.text
    with Session(engine) as session:
        order_id = uuid.UUID(response.json()["id"])
        line_ids = list(session.scalars(select(OrderItem.id).where(OrderItem.order_id == order_id)))
        assert line_ids  # the order and its lines were committed
        for model in (StockMovement, StockProcessedOrderLine):
            rows = select(func.count()).select_from(model).where(model.order_item_id.in_(line_ids))
            assert session.scalar(rows) == 0
