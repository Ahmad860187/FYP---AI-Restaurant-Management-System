"""SCRUM-39 AC2: modifiers saved on order lines, allergens recomputed from the recipe.

Synthetic kitchen, as in test_modifiers.py: Lemon herb chicken (seed ``menu:chicken``)
is a recipe of chicken, flatbread (gluten) and a tahini sauce sub-recipe (sesame).
Halloumi brings milk.
"""

import uuid
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app import models as db
from app.db import get_engine, get_session
from app.main import app
from app.modifiers import add_modifier_effect
from app.recipes import add_component, mark_recipe_complete
from app.staff_auth import require
from app.stock import stock_on_hand
from scripts.seed import RESTAURANT_ID, run, seed_id

R = RESTAURANT_ID
BASE = f"/api/v1/restaurants/{R}"
CHICKEN = seed_id("menu:chicken")
HUMMUS = seed_id("menu:hummus")
GRILL = seed_id("station:grill")


@pytest.fixture
def api(migrated_engine):
    # The shared fixture checks the database name ends in _test before resetting.
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE restaurants RESTART IDENTITY CASCADE"))
    run(migrated_engine)

    def sessions():
        with Session(migrated_engine, expire_on_commit=False) as session:
            yield session

    access = [require("kitchen.read")]
    for dependency in access:
        app.dependency_overrides[dependency] = lambda: None
    app.dependency_overrides[get_session] = sessions
    # The receipt guard audits through its own engine: point it at the test database.
    app.dependency_overrides[get_engine] = lambda: migrated_engine
    try:
        with TestClient(app) as client:
            yield client, migrated_engine
    finally:
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(get_engine, None)
        for dependency in access:
            app.dependency_overrides.pop(dependency, None)


def build_kitchen(engine, *, finished: bool) -> dict[str, uuid.UUID]:
    with Session(engine) as session, session.begin():

        def ingredient(name, unit, cost, allergens=()):
            row = db.Ingredient(
                restaurant_id=R, name=name, base_unit=unit, unit_cost=Decimal(cost),
                currency="USD", allergens=list(allergens),
            )  # fmt: skip
            session.add(row)
            session.flush()
            return row.id

        def recipe(name, quantity, unit, **extra):
            row = db.Recipe(
                restaurant_id=R, name=name, yield_quantity=Decimal(quantity), yield_unit=unit,
                **extra,
            )  # fmt: skip
            session.add(row)
            session.flush()
            return row.id

        def modifier(name, dish=CHICKEN):
            row = db.Modifier(restaurant_id=R, menu_item_id=dish, name=name)
            session.add(row)
            session.flush()
            return row.id

        ids = {
            "chicken": ingredient("Chicken breast", "g", "0.012000"),
            "bread": ingredient("Flatbread", "piece", "0.300000", ["gluten"]),
            "tahini": ingredient("Tahini", "g", "0.015000", ["sesame"]),
            "halloumi": ingredient("Halloumi", "g", "0.020000", ["milk"]),
            "sauce": recipe("Tahini sauce", "500", "g"),
            "plate": recipe("Chicken plate", "1", "piece", menu_item_id=CHICKEN),
        }
        add = add_component
        add(session, R, ids["sauce"], ingredient_id=ids["tahini"], quantity=Decimal(100), unit="g")
        add(session, R, ids["plate"], ingredient_id=ids["chicken"], quantity=Decimal(250), unit="g")
        add(session, R, ids["plate"], ingredient_id=ids["bread"], quantity=Decimal(1), unit="piece")
        add(session, R, ids["plate"], sub_recipe_id=ids["sauce"], quantity=Decimal(40), unit="g")
        if finished:
            mark_recipe_complete(session, R, ids["sauce"])
            mark_recipe_complete(session, R, ids["plate"])

        ids["no_sauce"] = modifier("No sauce")
        add_modifier_effect(
            session, R, ids["no_sauce"], action="remove", sub_recipe_id=ids["sauce"]
        )
        ids["no_bread"] = modifier("No bread")
        add_modifier_effect(
            session, R, ids["no_bread"], action="remove", ingredient_id=ids["bread"]
        )
        ids["extra_halloumi"] = modifier("Extra halloumi")
        add_modifier_effect(
            session, R, ids["extra_halloumi"], action="add", ingredient_id=ids["halloumi"],
            quantity=Decimal(50), unit="g",
        )  # fmt: skip
        ids["extra_pita"] = modifier("Extra pita", dish=HUMMUS)
    return ids


def order(*modifier_ids, requirements=()):
    line = {"menu_item_id": str(CHICKEN), "quantity": 1}
    if modifier_ids:
        line["modifier_ids"] = [str(m) for m in modifier_ids]
    if requirements:
        line["allergen_requirements"] = list(requirements)
    return {"channel": "takeaway", "lines": [line]}


def post(client, payload, key=None):
    return client.post(
        f"{BASE}/orders", json=payload, headers={"Idempotency-Key": str(key or uuid4())}
    )


def test_menu_lists_each_dishs_modifiers(api):
    client, engine = api
    ids = build_kitchen(engine, finished=True)
    items = {item["id"]: item for item in client.get(f"{BASE}/menu").json()["items"]}
    assert items[str(CHICKEN)]["modifiers"] == [
        {"id": str(ids["extra_halloumi"]), "name": "Extra halloumi"},
        {"id": str(ids["no_bread"]), "name": "No bread"},
        {"id": str(ids["no_sauce"]), "name": "No sauce"},
    ]
    assert items[str(HUMMUS)]["modifiers"] == [{"id": str(ids["extra_pita"]), "name": "Extra pita"}]
    assert items[str(seed_id("menu:fries"))]["modifiers"] == []


def test_modifiers_are_saved_and_the_kitchen_sees_the_recomputed_allergens(api):
    client, engine = api
    ids = build_kitchen(engine, finished=True)
    key = uuid4()
    response = post(
        client, order(ids["no_sauce"], ids["extra_halloumi"], requirements=["Peanuts"]), key
    )
    assert response.status_code == 201
    line = response.json()["lines"][0]
    chosen = [
        {"id": str(ids["no_sauce"]), "name": "No sauce"},
        {"id": str(ids["extra_halloumi"]), "name": "Extra halloumi"},
    ]
    assert line["modifiers"] == chosen  # in the order chosen
    assert line["unit_price"] == {"amount": "16.50", "currency": "USD"}  # price unchanged
    with Session(engine) as session:
        saved = session.get(db.OrderItem, uuid.UUID(line["id"]))
        # Sesame left with the sauce, milk came with the halloumi.
        assert saved.allergens == ["gluten", "milk"]
        # The guest's stated allergy stays separate from what the dish contains.
        assert saved.allergen_requirements == ["Peanuts"]
    # Read back the way the till does: with the order's own receipt key.
    read_back = client.get(
        f"{BASE}/orders/{response.json()['id']}", headers={"Order-Receipt-Key": str(key)}
    )
    assert read_back.status_code == 200
    assert read_back.json()["lines"][0] == line

    # The seeded sample order also has a chicken on the grill; find this order's ticket.
    queue = client.get(f"{BASE}/stations/{GRILL}/queue").json()["tickets"]
    ticket = next(t for t in queue if t["order_id"] == response.json()["id"])
    assert ticket["lines"][0]["modifiers"] == chosen
    assert ticket["lines"][0]["allergens"] == ["gluten", "milk"]
    assert ticket["lines"][0]["allergen_requirements"] == ["Peanuts"]


def test_an_unfinished_recipe_never_loses_an_allergen(api):
    client, engine = api
    ids = build_kitchen(engine, finished=False)
    with Session(engine) as session, session.begin():
        session.execute(
            update(db.MenuItem)
            .where(db.MenuItem.id == CHICKEN)
            .values(allergens=["gluten", "sesame"])
        )
    line = post(client, order(ids["no_bread"], ids["extra_halloumi"])).json()["lines"][0]
    with Session(engine) as session:
        # The typed labels are the baseline: removing the bread drops nothing yet.
        assert session.get(db.OrderItem, uuid.UUID(line["id"])).allergens == [
            "gluten",
            "milk",
            "sesame",
        ]


def test_a_line_without_modifiers_keeps_the_dishs_labels(api):
    client, engine = api
    build_kitchen(engine, finished=True)
    line = post(client, order()).json()["lines"][0]
    assert line["modifiers"] == []
    with Session(engine) as session:
        assert session.get(db.OrderItem, uuid.UUID(line["id"])).allergens == ["gluten", "sesame"]


@pytest.mark.parametrize("which", ["other_dish", "unknown"])
def test_a_modifier_not_set_up_for_the_dish_is_refused(api, which):
    client, engine = api
    ids = build_kitchen(engine, finished=True)
    chosen = ids["extra_pita"] if which == "other_dish" else uuid4()
    key = uuid4()
    response = post(client, order(ids["no_sauce"], chosen), key)
    assert response.status_code == 422
    assert response.json()["code"] == "modifier_not_found"
    assert [detail["location"] for detail in response.json()["details"]] == [
        ["body", "lines", 0, "modifier_ids", 1]
    ]
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(db.Order)) == 1  # seed only
    assert post(client, order(ids["no_sauce"]), key).status_code == 201  # key not consumed


def test_a_retry_replays_and_other_modifiers_under_the_same_key_conflict(api):
    client, engine = api
    ids = build_kitchen(engine, finished=True)
    key = uuid4()
    first = post(client, order(ids["no_sauce"]), key)
    assert first.status_code == 201
    replay = post(client, order(ids["no_sauce"], ids["no_sauce"]), key)  # repeats dropped
    assert (replay.status_code, replay.json()) == (200, first.json())
    conflict = post(client, order(ids["no_bread"]), key)
    assert (conflict.status_code, conflict.json()["code"]) == (409, "idempotency_key_reused")


def test_stock_deduction_uses_the_saved_modifiers(api):
    client, engine = api
    ids = build_kitchen(engine, finished=True)
    assert post(client, order(ids["no_bread"], ids["extra_halloumi"])).status_code == 201
    with Session(engine) as session:
        on_hand = stock_on_hand(session, R)
    assert on_hand[ids["chicken"]] == Decimal(-250)
    assert on_hand[ids["halloumi"]] == Decimal(-50)
    assert on_hand.get(ids["bread"], Decimal(0)) == Decimal(0)
