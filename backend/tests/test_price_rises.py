"""Ingredient price-rise findings (SCRUM-88) against migrated PostgreSQL. Synthetic data.

Uses the worked example of tests/test_recipes.py: garlic reaches the chicken plate and
the hummus plate only through the garlic sauce; fries use neither.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.insights import price_rises
from app.models import Ingredient, IngredientCostChange, Recipe, Restaurant, StaffAudit
from app.recipes import add_component, change_ingredient_cost
from scripts.seed import RESTAURANT_ID as R
from scripts.seed import seed_id
from tests.test_recipes import CHICKEN_ITEM, HUMMUS_ITEM
from tests.test_recipes import kitchen as kitchen
from tests.test_recipes import menu as menu
from tests.test_recipes import session as session
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api

URL = BASE + "/insights/price-rises"
OTHER_ID = seed_id("restaurant:price-rises-other")


def _find(session: Session, restaurant_id=R) -> list[price_rises.PriceRise]:
    now = datetime.now(UTC)
    return price_rises.find(session, restaurant_id, now - timedelta(hours=1), now + timedelta(1))


def test_rise_above_tolerance_names_the_ingredient_the_rise_and_the_dishes(session, menu):
    change = change_ingredient_cost(session, R, menu["garlic"], Decimal("0.02")).change

    [rise] = _find(session)

    assert rise.change == change
    assert (rise.ingredient.name, rise.rise_percent) == ("Garlic", Decimal("100.00"))
    assert [dish.name for dish in rise.dishes] == ["Chicken plate", "Hummus plate"]
    assert {dish.menu_item_id for dish in rise.dishes} == {CHICKEN_ITEM, HUMMUS_ITEM}


@pytest.mark.parametrize(
    ("new_cost", "reported"),
    [
        ("0.315001", ["5.01"]),  # just above 5%: reported, rounded up so it never shows 5.00
        ("0.315000", []),  # exactly the tolerance is not above it
        ("0.310000", []),  # a small rise
        ("0.200000", []),  # a fall
    ],
)
def test_only_rises_above_the_tolerance_are_reported(session, menu, new_cost, reported):
    change_ingredient_cost(session, R, menu["bread"], Decimal(new_cost))

    assert [format(rise.rise_percent, "f") for rise in _find(session)] == reported


def test_tolerance_is_the_restaurants_own(session, menu):
    change_ingredient_cost(session, R, menu["bread"], Decimal("0.33"))  # +10%
    assert len(_find(session)) == 1

    session.execute(
        update(Restaurant).where(Restaurant.id == R).values(price_rise_tolerance_percent=10)
    )
    assert _find(session) == []
    session.execute(
        update(Restaurant).where(Restaurant.id == R).values(price_rise_tolerance_percent=0)
    )
    assert len(_find(session)) == 1


def test_rise_from_zero_is_reported_without_a_percentage(session, menu):
    change_ingredient_cost(session, R, menu["bread"], Decimal(0))
    change_ingredient_cost(session, R, menu["bread"], Decimal("0.10"))

    [rise] = _find(session)

    assert (rise.change.old_unit_cost, rise.rise_percent) == (Decimal(0), None)


def test_findings_are_newest_first_inside_the_window_and_the_restaurant(session, menu):
    session.add(Restaurant(id=OTHER_ID, name="Other Restaurant (synthetic)", menu_currency="USD"))
    session.flush()
    theirs = Ingredient(
        restaurant_id=OTHER_ID, name="Garlic", base_unit="g", unit_cost=Decimal(1), currency="USD"
    )
    session.add(theirs)
    session.flush()
    change_ingredient_cost(session, OTHER_ID, theirs.id, Decimal(2))
    first = change_ingredient_cost(session, R, menu["garlic"], Decimal("0.02")).change
    second = change_ingredient_cost(session, R, menu["chicken"], Decimal("0.02")).change
    old = change_ingredient_cost(session, R, menu["oil"], Decimal("0.008")).change
    old.changed_at = datetime.now(UTC) - timedelta(days=2)
    first.changed_at = datetime.now(UTC) - timedelta(minutes=5)
    session.flush()

    assert [rise.change.id for rise in _find(session)] == [second.id, first.id]
    assert [rise.ingredient.id for rise in _find(session, OTHER_ID)] == [theirs.id]
    assert _find(session, OTHER_ID)[0].dishes == []


@pytest.fixture
def recipe_api(staff_api):
    """Rows this test commits are removed, so the rolled-back tests start from the seed."""
    yield staff_api
    with staff_api[1].begin() as connection:
        connection.execute(text("TRUNCATE recipes, ingredients CASCADE"))


def test_owner_reads_price_rises_with_evidence_and_staff_without_reports_cannot(recipe_api):
    client, engine = recipe_api
    assert client.get(URL).status_code == 401
    with Session(engine) as session:
        garlic = Ingredient(
            restaurant_id=R,
            name="Garlic",
            base_unit="g",
            unit_cost=Decimal("0.010000"),
            currency="USD",
        )
        plate = Recipe(
            restaurant_id=R,
            name="Chicken plate",
            yield_quantity=1,
            yield_unit="piece",
            menu_item_id=CHICKEN_ITEM,
        )
        session.add_all([garlic, plate])
        session.flush()
        add_component(session, R, plate.id, ingredient_id=garlic.id, quantity=Decimal(5), unit="g")
        change_ingredient_cost(session, R, garlic.id, Decimal("0.0125"))
        session.commit()
        source_id = session.scalar(select(IngredientCostChange.id))
        garlic_id = str(garlic.id)
    login(client)

    response = client.get(URL, params={"preset": "today"})

    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert (body["tolerance_percent"], body["defaults_applied"]) == ("5.00", [])
    [finding] = body["findings"]
    changed_at = finding.pop("changed_at")
    assert body["period"]["starts_at"] <= changed_at < body["period"]["ends_at"]
    assert finding == {
        "kind": "ingredient_price_rise",
        "source_id": source_id,
        "ingredient_id": garlic_id,
        "ingredient_name": "Garlic",
        "supplier": None,
        "old_unit_cost": "0.010000",
        "new_unit_cost": "0.012500",
        "currency": "USD",
        "base_unit": "g",
        "rise_percent": "25.00",
        "dishes": [{"menu_item_id": str(CHICKEN_ITEM), "name": "Chicken plate"}],
    }
    with Session(engine) as session:
        audit = session.scalar(select(StaffAudit).where(StaffAudit.target == "price_rises"))
        assert (audit.action, audit.outcome) == ("reports.read", "allowed")

    # With no period, the last 7 complete business days are used: today's rise is outside.
    default = client.get(URL).json()
    assert (default["findings"], len(default["defaults_applied"])) == ([], 1)
    invalid = client.get(URL, params={"preset": "today", "start_date": "2026-11-13"})
    assert invalid.status_code == 422
    assert client.get(URL, params={"restaurant_id": str(OTHER_ID)}).status_code == 422

    enroll(client, "Waiter")
    login(client, "test.waiter")
    denied = client.get(URL)
    assert (denied.status_code, denied.json()["code"]) == (403, "permission_denied")
