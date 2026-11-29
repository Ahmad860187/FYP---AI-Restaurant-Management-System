"""Dishes losing the most margin (SCRUM-90) against migrated PostgreSQL. Synthetic data.

Uses the worked example of tests/test_recipes.py. Raising garlic from 0.01 to 0.02 per g
moves the garlic sauce from 0.00445 to 0.0057 per g, so:

    Chicken plate (40 g sauce)   3.478 -> 3.528   loses 0.05 per dish
    Hummus plate (100 g sauce)   0.445 -> 0.570   loses 0.125 per dish
    Fries                        0.400 -> 0.400   loses nothing
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.insights import margin_losers
from app.models import Ingredient, MenuItem, MenuItemPrice, Order, Recipe, StaffAudit
from app.recipes import add_component, change_ingredient_cost, mark_recipe_complete
from scripts.seed import RESTAURANT_ID as R
from scripts.seed import seed_id
from tests.test_insights import add_order
from tests.test_recipes import CHICKEN_ITEM, FRIES_ITEM, HUMMUS_ITEM
from tests.test_recipes import kitchen as kitchen
from tests.test_recipes import menu as menu
from tests.test_recipes import session as session
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api

URL = BASE + "/insights/margin-losers"


def _backdate_prices(session: Session) -> None:
    """Seeded prices start two days ago, before yesterday's business day."""
    session.execute(
        update(MenuItemPrice)
        .where(MenuItemPrice.restaurant_id == R)
        .values(valid_from=MenuItemPrice.valid_from - timedelta(days=2))
    )


def _sell(session: Session, *lines: tuple) -> None:
    items = {item.id: item for item in session.scalars(select(MenuItem))}
    add_order(
        session,
        R,
        datetime.now(UTC),
        [(items[item_id], quantity, "1.00") for item_id, quantity in lines],
    )


@pytest.fixture
def week(session: Session, menu):
    """The worked example with finished recipes, prices for two days and today's sales.

    The seed already sold 2 hummus and 1 chicken today, so 5 hummus, 3 chicken, 6 fries.
    """
    for recipe in ("sauce", "plate", "hummus", "fries"):
        mark_recipe_complete(session, R, menu[recipe])
    _backdate_prices(session)
    _sell(session, (CHICKEN_ITEM, 2), (HUMMUS_ITEM, 3), (FRIES_ITEM, 6))
    return menu


def _report(session: Session, ends_at: datetime | None = None) -> margin_losers.MarginReport:
    """Today's sales, comparing an hour ago with ``ends_at`` (default: a period not over)."""
    today = session.scalar(select(Order.business_date))
    now = datetime.now(UTC)
    return margin_losers.report(
        session, R, today, today, now - timedelta(hours=1), ends_at or now + timedelta(days=1)
    )


def test_dishes_are_ranked_by_margin_lost_times_dishes_sold(session, week):
    change = change_ingredient_cost(session, R, week["garlic"], Decimal("0.02")).change

    found = _report(session)

    ranked = {dish.menu_item_id: dish for dish in found.ranked}
    assert list(ranked) == [HUMMUS_ITEM, CHICKEN_ITEM]  # fries lost nothing
    hummus, chicken = ranked[HUMMUS_ITEM], ranked[CHICKEN_ITEM]
    assert (hummus.cost_start, hummus.cost_end) == (Decimal("0.445"), Decimal("0.57"))
    assert (hummus.margin_lost_per_dish, hummus.units_sold) == (Decimal("0.125"), 5)
    assert hummus.margin_lost == Decimal("0.625")
    assert (chicken.cost_start, chicken.cost_end) == (Decimal("3.478"), Decimal("3.528"))
    assert (chicken.price_start, chicken.margin_lost) == (Decimal("16.50"), Decimal("0.15"))
    assert hummus.changes == chicken.changes == [(change, "Garlic")]
    assert found.currency == "USD"


def test_a_price_rise_recovers_margin_and_changes_the_rank(session, week):
    change_ingredient_cost(session, R, week["garlic"], Decimal("0.02"))
    now = datetime.now(UTC)
    current = session.scalar(
        select(MenuItemPrice).where(
            MenuItemPrice.menu_item_id == HUMMUS_ITEM, MenuItemPrice.valid_to.is_(None)
        )
    )
    current.valid_to = now
    session.flush()
    session.add(
        MenuItemPrice(
            restaurant_id=R,
            menu_item_id=HUMMUS_ITEM,
            currency="USD",
            amount=current.amount + Decimal("0.10"),
            valid_from=now,
        )
    )
    session.flush()

    ranked = _report(session).ranked

    # Hummus now loses 0.125 - 0.10 = 0.025 per dish, x 5 = 0.125 < chicken's 0.15.
    assert [dish.menu_item_id for dish in ranked] == [CHICKEN_ITEM, HUMMUS_ITEM]
    assert ranked[1].margin_lost == Decimal("0.125")


def test_cost_at_the_start_comes_from_the_cost_history(session, week):
    earlier = change_ingredient_cost(session, R, week["garlic"], Decimal("0.02")).change
    earlier.changed_at = datetime.now(UTC) - timedelta(hours=2)  # before the period
    session.flush()
    later = change_ingredient_cost(session, R, week["garlic"], Decimal("0.03")).change

    [hummus, chicken] = _report(session).ranked

    # Garlic cost 0.02 at the start: the sauce moves 0.0057 -> 0.00695 per g.
    assert (hummus.cost_start, hummus.cost_end) == (Decimal("0.57"), Decimal("0.695"))
    assert (chicken.cost_start, chicken.cost_end) == (Decimal("3.528"), Decimal("3.578"))
    assert chicken.changes == [(later, "Garlic")]


def test_a_change_after_a_past_period_is_not_counted(session, week):
    ended = datetime.now(UTC) - timedelta(minutes=30)
    change_ingredient_cost(session, R, week["garlic"], Decimal("0.02"))  # after it ended

    found = _report(session, ends_at=ended)

    assert found.ranked == []  # costs and prices are read at the period's end
    assert found.compared_to == ended


def test_a_price_starting_exactly_at_the_period_end_belongs_to_the_next_day(session, week):
    ended = datetime.now(UTC) - timedelta(minutes=30)
    current = session.scalar(
        select(MenuItemPrice).where(
            MenuItemPrice.menu_item_id == CHICKEN_ITEM, MenuItemPrice.valid_to.is_(None)
        )
    )
    current.valid_to = ended
    session.flush()
    session.add(
        MenuItemPrice(
            restaurant_id=R,
            menu_item_id=CHICKEN_ITEM,
            currency="USD",
            amount=Decimal("15.50"),  # a drop starting at the rollover
            valid_from=ended,
        )
    )
    session.flush()

    found = _report(session, ends_at=ended)

    assert found.ranked == []  # the period ran at 16.50 from start to end


def test_dishes_without_a_known_margin_are_listed_apart_never_ranked(session, week):
    change_ingredient_cost(session, R, week["garlic"], Decimal("0.02"))
    mark_recipe_complete(session, R, week["sauce"], complete=False)  # chicken and hummus
    session.execute(
        update(MenuItemPrice)
        .where(MenuItemPrice.menu_item_id == FRIES_ITEM)
        .values(valid_from=datetime.now(UTC))
    )

    found = _report(session)

    assert found.ranked == []
    unranked = {dish.menu_item_id: (dish.reason, dish.units_sold) for dish in found.unranked}
    assert unranked[FRIES_ITEM] == ("new_since_start", 6)  # priced only after the start
    assert unranked[HUMMUS_ITEM] == ("recipe_incomplete", 5)
    assert unranked[CHICKEN_ITEM] == ("recipe_incomplete", 3)
    assert unranked[seed_id("menu:lemonade")] == ("no_recipe", 2)  # sold by the seed
    assert found.unranked[0].menu_item_id == FRIES_ITEM  # most sold first


@pytest.fixture
def recipe_api(staff_api):
    """Rows this test commits are removed, so the rolled-back tests start from the seed."""
    yield staff_api
    with staff_api[1].begin() as connection:
        connection.execute(text("TRUNCATE recipes, ingredients, orders CASCADE"))


def test_owner_reads_margin_losers_with_evidence_and_waiter_cannot(recipe_api):
    client, engine = recipe_api
    assert client.get(URL).status_code == 401
    with Session(engine) as session:
        garlic = Ingredient(
            restaurant_id=R, name="Garlic", base_unit="g", unit_cost=Decimal("0.01"), currency="USD"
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
        mark_recipe_complete(session, R, plate.id)
        _backdate_prices(session)
        session.commit()
        _sell(session, (CHICKEN_ITEM, 4))
        change = change_ingredient_cost(session, R, garlic.id, Decimal("0.0125")).change
        session.commit()
        source_id, garlic_id = change.id, str(garlic.id)
    login(client)

    response = client.get(URL, params={"preset": "today", "limit": 1})

    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    [dish] = body["ranked"]
    [evidence] = dish.pop("cost_changes")
    assert body["period"]["starts_at"] <= evidence.pop("changed_at") < body["period"]["ends_at"]
    assert evidence == {
        "source_id": source_id,
        "ingredient_id": garlic_id,
        "ingredient_name": "Garlic",
        "old_unit_cost": "0.010000",
        "new_unit_cost": "0.012500",
    }
    # 5 g x 0.0025 more = 0.0125 per dish, x 5 sold (4 + 1 by the seed) = 0.0625.
    assert dish == {
        "menu_item_id": str(CHICKEN_ITEM),
        "name": "Lemon herb chicken",
        "units_sold": 5,
        "price_at_start": "16.50",
        "price_at_end": "16.50",
        "cost_at_start": "0.050000",
        "cost_at_end": "0.062500",
        "margin_lost_per_dish": "0.012500",
        "margin_lost": "0.062500",
    }
    # A sub-cent loss still reproduces its total from the reported figures.
    assert Decimal(dish["margin_lost_per_dish"]) * dish["units_sold"] == Decimal(
        dish["margin_lost"]
    )
    assert (body["currency"], body["ranked_count"]) == ("USD", 1)
    assert {dish["reason"] for dish in body["unranked"]} == {"no_recipe"}
    with Session(engine) as session:
        audit = session.scalar(select(StaffAudit).where(StaffAudit.target == "margin_losers"))
        assert (audit.action, audit.outcome) == ("reports.read", "allowed")
    assert client.get(URL, params={"limit": 0}).status_code == 422
    # Without dates, with or without a limit, the default period is used and said so.
    for params in ({}, {"limit": 2}):
        default = client.get(URL, params=params).json()
        assert default["defaults_applied"] == [
            "No period was given, so the last 7 complete business days were used."
        ]
        assert default["period"]["description"].startswith("last 7 days = ")

    # Today's rise is not blamed on yesterday: a past period is compared at its own end.
    today = body["period"]["start_date"]
    yesterday = str(date.fromisoformat(today) - timedelta(days=1))
    window = client.get(URL, params={"start_date": yesterday}).json()["period"]
    with Session(engine) as session:
        chicken = session.get(MenuItem, CHICKEN_ITEM)
        placed = datetime.fromisoformat(window["starts_at"]) + timedelta(hours=6)
        add_order(session, R, placed, [(chicken, 1, "16.50")])
        session.commit()
    past = client.get(URL, params={"start_date": yesterday}).json()
    assert (past["compared_from"], past["compared_to"]) == (
        past["period"]["starts_at"],
        past["period"]["ends_at"],
    )
    assert past["ranked"] == []
    assert str(CHICKEN_ITEM) not in {dish["menu_item_id"] for dish in past["unranked"]}
    assert body["compared_to"] < body["period"]["ends_at"]  # today: compared now

    enroll(client, "Waiter")
    login(client, "test.waiter")
    assert client.get(URL).status_code == 403
