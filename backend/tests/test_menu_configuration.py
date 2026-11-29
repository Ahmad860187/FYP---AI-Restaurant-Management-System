"""Exercise the staff editors and their ordering effects through the HTTP contract."""

import json
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Ingredient, Recipe, Restaurant, StaffAudit, StaffUser, StockMovement
from scripts.seed import RESTAURANT_ID, seed_id
from tests.conftest import reset_demo_rows
from tests.test_staff_access import BASE, PASSWORD, login
from tests.test_staff_access import staff_api as staff_api

PATH = BASE + "/menu/configuration"
DISH = str(seed_id("menu:chicken"))


@pytest.fixture
def editor_api(staff_api):
    _, engine = staff_api
    try:
        yield staff_api
    finally:
        with engine.begin() as connection:
            reset_demo_rows(connection)


def ingredient(engine, name, unit, cost, allergen, tenant=RESTAURANT_ID):
    with Session(engine) as session, session.begin():
        row = Ingredient(
            restaurant_id=tenant, name=name, base_unit=unit, unit_cost=Decimal(cost),
            currency="USD", allergens=[allergen],
        )  # fmt: skip
        session.add(row)
        session.flush()
        return str(row.id)


def component(source, quantity, unit, *, nested=False, usable="100"):
    key = "sub_recipe_id" if nested else "ingredient_id"
    return {key: source, "quantity": quantity, "unit": unit, "yield_percent": usable}


def recipe(name, components, *, dish=None, quantity="1", unit="piece", version=0, complete=True):
    return {
        "version": version, "name": name, "menu_item_id": dish, "yield_quantity": quantity,
        "yield_unit": unit, "components": components, "is_complete": complete,
    }  # fmt: skip


def row(snapshot, field, row_id):
    return next(item for item in snapshot[field] if item["id"] == str(row_id))


def public_dish(client):
    return row(client.get(BASE + "/menu").json(), "items", DISH)


def save(client, path, body):
    response = client.put(path, json=body)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    ("role", "expected"), [("Manager", 200), ("Head Chef", 200), ("Kitchen", 403), ("Waiter", 403)]
)
def test_editor_uses_staff_scope_and_csrf(editor_api, role, expected):
    client, _ = editor_api
    assert client.get(PATH).status_code == 401
    login(client)
    roles = client.get(BASE + "/staff/roles").json()
    role_id = next(item["id"] for item in roles if item["name"] == role)
    assert (
        client.post(
            BASE + "/staff/memberships",
            json={"login": "test.editor", "password": PASSWORD, "role_id": role_id},
        ).status_code
        == 201
    )
    login(client, "test.editor")
    assert client.get(PATH).status_code == expected
    target = PATH + f"/recipes/{uuid4()}"
    assert (
        client.put(
            target, json=recipe("Draft", [], complete=False), headers={"X-CSRF-Token": ""}
        ).json()["code"]
        == "csrf_failed"
    )
    assert client.put(target, json=recipe("Draft", [], complete=False)).status_code == expected
    assert client.get(PATH.replace(str(RESTAURANT_ID), str(uuid4()))).status_code == 404


def test_nested_recipe_edits_recost_dishes_and_guard_invalid_graphs(editor_api):
    client, engine = editor_api
    login(client)
    flour = ingredient(engine, "Flour", "g", "0.01", "gluten")
    seeds = ingredient(engine, "Sesame seeds", "g", "0.02", "sesame")
    sauce_id, dish_id = uuid4(), uuid4()
    sauce_path, dish_path = (PATH + f"/recipes/{entry}" for entry in (sauce_id, dish_id))
    sauce = recipe("Sauce", [component(flour, "25", "g", usable="50")], quantity="200", unit="g")
    save(client, sauce_path, sauce)
    dish = recipe("Chicken plate", [component(str(sauce_id), "100", "g", nested=True)], dish=DISH)
    fresh = row(save(client, dish_path, dish), "recipes", dish_id)
    assert fresh["unit_cost"] == "0.25"
    assert fresh["allergens_complete"]
    assert public_dish(client)["allergens"] == ["gluten"]

    sauce.update(version=1, components=[component(seeds, "100", "g")], is_complete=False)
    fresh = row(save(client, sauce_path, sauce), "recipes", dish_id)
    assert fresh["unit_cost"] == "1.00"
    assert not fresh["allergens_complete"]
    assert public_dish(client)["allergens"] == ["gluten", "sesame"]

    sauce.update(version=2, is_complete=True)
    assert row(save(client, sauce_path, sauce), "recipes", dish_id)["allergens_complete"]
    assert public_dish(client)["allergens"] == ["sesame"]
    assert client.put(sauce_path, json=sauce).json()["code"] == "configuration_changed"
    sauce.update(version=3, yield_unit="ml")
    assert client.put(sauce_path, json=sauce).status_code == 422
    sauce.update(yield_unit="g", components=[component(str(dish_id), "1", "piece", nested=True)])
    assert client.put(sauce_path, json=sauce).status_code == 422
    saved = row(client.get(PATH).json(), "recipes", sauce_id)
    assert saved["version"] == 3
    assert saved["components"][0]["ingredient_id"] == seeds

    with Session(engine) as session, session.begin():
        other = Restaurant(name="Other kitchen", menu_currency="USD")
        session.add(other)
        session.flush()
        other_id = other.id
        foreign_recipe = uuid4()
        session.add(
            Recipe(
                id=foreign_recipe,
                restaurant_id=other_id,
                name="Foreign recipe",
                yield_quantity=1,
                yield_unit="piece",
            )
        )
    external = ingredient(engine, "Milk", "ml", "0.01", "milk", tenant=other_id)
    assert (
        client.put(
            sauce_path, json={**sauce, "components": [component(external, "10", "ml")]}
        ).status_code
        == 422
    )
    response = client.put(
        PATH + f"/recipes/{foreign_recipe}", json=recipe("Draft", [], complete=False)
    )
    assert response.status_code == 404 and response.json()["code"] == "configuration_not_found"
    with Session(engine) as session:
        actor = session.scalar(select(StaffUser.id).where(StaffUser.login == "test.owner"))
        audit = session.scalars(
            select(StaffAudit)
            .where(StaffAudit.action == "menu.recipes.manage", StaffAudit.target == str(sauce_id))
            .order_by(StaffAudit.created_at)
        ).all()
        assert len(audit) == 3
        assert all(
            event.actor_id == actor
            and event.restaurant_id == RESTAURANT_ID
            and event.outcome == "allowed"
            for event in audit
        )
        assert json.loads(audit[-1].detail) == {
            "entry": "recipe",
            "old_version": 2,
            "new_version": 3,
            "allergen_changes": {DISH: {"before": ["gluten", "sesame"], "after": ["sesame"]}},
        }


def test_modifier_replacement_updates_new_orders_and_retirement_preserves_history(editor_api):
    client, engine = editor_api
    login(client)
    bread = ingredient(engine, "Flatbread", "piece", "0.30", "gluten")
    cheese = ingredient(engine, "Halloumi", "g", "0.02", "milk")
    recipe_id, modifier_id = uuid4(), uuid4()
    recipe_path, modifier_path = PATH + f"/recipes/{recipe_id}", PATH + f"/modifiers/{modifier_id}"
    plate = recipe("Chicken plate", [component(bread, "1", "piece")], dish=DISH)
    save(client, recipe_path, plate)
    modifier = {
        "name": "Swap bread for halloumi",
        "menu_item_id": DISH,
        "version": 0,
        "is_active": True,
        "effects": [
            {"action": "remove", "ingredient_id": bread},
            {"action": "add", "ingredient_id": cheese, "quantity": "25", "unit": "g"},
        ],
    }
    changed = row(save(client, modifier_path, modifier), "modifiers", modifier_id)
    assert changed["impact"] == {
        "cost_delta": "0.20",
        "allergens_added": ["milk"],
        "allergens_removed": ["gluten"],
    }
    persisted = row(client.get(PATH).json(), "modifiers", modifier_id)
    assert [effect["action"] for effect in persisted["effects"]] == ["remove", "add"]
    assert public_dish(client)["modifiers"] == [{"id": str(modifier_id), "name": modifier["name"]}]
    order = {
        "channel": "takeaway",
        "lines": [{"menu_item_id": DISH, "quantity": 1, "modifier_ids": [str(modifier_id)]}],
    }
    key = str(uuid4())
    placed = client.post(BASE + "/orders", json=order, headers={"Idempotency-Key": key})
    assert placed.status_code == 201, placed.text
    queue = client.get(BASE + f"/stations/{seed_id('station:grill')}/queue").json()["tickets"]
    ticket = next(ticket for ticket in queue if ticket["order_id"] == placed.json()["id"])
    assert ticket["lines"][0]["allergens"] == ["milk"]

    edited = {**plate, "version": 1, "components": [component(cheese, "10", "g")]}
    blocked = client.put(recipe_path, json=edited)
    assert blocked.status_code == 422
    assert modifier["name"] in blocked.json()["message"]
    assert public_dish(client)["allergens"] == ["gluten"]

    save(client, modifier_path, {**modifier, "version": 1, "is_active": False})
    save(client, recipe_path, edited)
    assert public_dish(client)["modifiers"] == []
    assert public_dish(client)["allergens"] == ["milk"]
    replay = client.post(BASE + "/orders", json=order, headers={"Idempotency-Key": key})
    assert replay.status_code == 200
    assert replay.json() == placed.json()
    with Session(engine) as session:
        movement = session.scalar(
            select(StockMovement).where(StockMovement.ingredient_id == cheese)
        )
        assert movement.quantity == Decimal("-25")
        entries = session.scalars(
            select(StaffAudit)
            .where(
                StaffAudit.action == "menu.recipes.manage", StaffAudit.target == str(modifier_id)
            )
            .order_by(StaffAudit.created_at)
        ).all()
        created, retired = [json.loads(entry.detail) for entry in entries]
        assert created["old_version"] is None and created["new_version"] == 1
        assert created["allergen_changes"] == {DISH: {"before": None, "after": ["milk"]}}
        assert retired["allergen_changes"] == {DISH: {"before": ["milk"], "after": None}}
    rejection = client.post(BASE + "/orders", json=order, headers={"Idempotency-Key": str(uuid4())})
    assert rejection.status_code == 422
    assert rejection.json()["code"] == "modifier_not_found"
    assert client.put(modifier_path, json={**modifier, "version": 2}).status_code == 422
