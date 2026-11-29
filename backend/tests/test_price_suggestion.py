"""Suggested price for a dish losing margin (SCRUM-91) against migrated PostgreSQL.

Synthetic data on the worked example of tests/test_recipes.py. Garlic 0.01 -> 0.02 per g
today makes the hummus plate cost 0.445 -> 0.57, a loss of 0.125 per dish.

Hummus history: 6.50 until 20 days ago, then 7.00. On the 14 open days before the
change it sold 9 and 11 in turn (10 a day); on the 14 after, 7 and 9 (8 a day):

    arc change in dishes  (8 - 10) / 9          = -0.2222...
    arc change in price   (7.00 - 6.50) / 6.75  =  0.0740...
    elasticity                                   = -3.00
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from app.insights import margin_losers, price_suggestion
from app.models import Ingredient, MenuItem, MenuItemPrice, Order, Recipe, Restaurant, StaffAudit
from app.recipes import add_component, change_ingredient_cost, mark_recipe_complete
from scripts.seed import RESTAURANT_ID as R
from tests.test_insights import add_order
from tests.test_margin_losers import _backdate_prices
from tests.test_recipes import CHICKEN_ITEM, FRIES_ITEM, HUMMUS_ITEM
from tests.test_recipes import kitchen as kitchen
from tests.test_recipes import menu as menu
from tests.test_recipes import session as session
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api

URL = BASE + "/insights/margin-losers/{}/suggestion"


def _noon(days_ago: int) -> datetime:
    return (datetime.now(UTC) - timedelta(days=days_ago)).replace(
        hour=12, minute=0, second=0, microsecond=0
    )


@pytest.fixture
def history(session: Session, menu):
    for recipe in ("sauce", "plate", "hummus", "fries"):
        mark_recipe_complete(session, R, menu[recipe])
    _backdate_prices(session)
    price = session.scalar(select(MenuItemPrice).where(MenuItemPrice.menu_item_id == HUMMUS_ITEM))
    changed = _noon(20)
    price.amount, price.valid_from, price.valid_to = Decimal("6.50"), _noon(60), changed
    session.flush()
    session.add(
        MenuItemPrice(
            restaurant_id=R,
            menu_item_id=HUMMUS_ITEM,
            currency="USD",
            amount=Decimal("7.00"),
            valid_from=changed,
        )
    )
    hummus = session.get(MenuItem, HUMMUS_ITEM)
    for step in range(14):
        add_order(session, R, _noon(34 - step), [(hummus, 9 + 2 * (step % 2), "6.50")])
        add_order(session, R, _noon(19 - step), [(hummus, 7 + 2 * (step % 2), "7.00")])
    change_ingredient_cost(session, R, menu["garlic"], Decimal("0.02"))
    return menu


def _suggest(session: Session, item_id) -> price_suggestion.PriceSuggestion:
    today = session.scalar(select(Order.business_date).order_by(Order.business_date.desc()))
    now = datetime.now(UTC)
    found = margin_losers.report(
        session,
        R,
        today,
        today,
        now - timedelta(hours=1),
        now - timedelta(minutes=1),
        compare_now=True,
    )
    [dish] = [item for item in found.ranked if item.menu_item_id == item_id]
    restaurant = session.get(Restaurant, R)
    return price_suggestion.suggest(session, R, dish, "USD", restaurant.timezone, today)


def test_suggested_price_restores_the_margin_with_a_break_even(session, history):
    advice = _suggest(session, HUMMUS_ITEM)

    assert (advice.dish.price_end, advice.dish.margin_lost_per_dish) == (
        Decimal("7.00"),
        Decimal("0.125"),
    )
    assert advice.suggested_price == Decimal("7.13")  # 7.125 rounded up to the cent
    assert advice.margin_restored_per_dish == Decimal("0.13")
    assert advice.margin_now_per_dish == Decimal("6.43")  # 7.00 - 0.57
    # 0.13 / (7.13 - 0.57) of the dishes can be lost before total margin falls.
    assert advice.break_even_drop_percent == Decimal("2.0")


def test_demand_effect_is_estimated_from_the_dishs_own_price_change(session, history):
    demand = _suggest(session, HUMMUS_ITEM).demand

    assert demand.status == "estimated"
    [change] = demand.basis
    assert (change.old_price, change.new_price) == (Decimal("6.50"), Decimal("7.00"))
    assert (change.days_before, change.days_after) == (14, 14)
    assert (change.daily_before, change.daily_after) == (Decimal(10), Decimal(8))
    assert change.elasticity == Decimal(-3)
    assert change.elasticity_low < change.elasticity < change.elasticity_high
    assert demand.elasticity == Decimal("-3.00")
    # 7.00 -> 7.13 is an arc rise of 0.0184; x -3 = -0.0552 -> 5.4% fewer dishes.
    assert demand.change_percent == Decimal("-5.4")
    assert demand.change_percent_low < demand.change_percent < demand.change_percent_high


def test_a_dish_without_price_history_gets_no_demand_guess(session, history):
    advice = _suggest(session, CHICKEN_ITEM)

    assert advice.demand.status == "not_enough_history"
    assert advice.demand.change_percent is None and advice.demand.basis == []
    assert advice.break_even_drop_percent is not None  # needs no estimate


def test_too_few_open_days_after_a_change_are_not_measured(session, history):
    # Move the change to 5 days ago: only 4 complete open days after it remain.
    current = session.scalar(
        select(MenuItemPrice).where(
            MenuItemPrice.menu_item_id == HUMMUS_ITEM, MenuItemPrice.valid_to.is_(None)
        )
    )
    session.execute(
        update(MenuItemPrice)
        .where(MenuItemPrice.menu_item_id == HUMMUS_ITEM, MenuItemPrice.valid_to.is_not(None))
        .values(valid_to=_noon(5))
    )
    current.valid_from = _noon(5)
    session.flush()

    assert _suggest(session, HUMMUS_ITEM).demand.status == "not_enough_history"


@pytest.fixture
def recipe_api(staff_api):
    yield staff_api
    with staff_api[1].begin() as connection:
        connection.execute(text("TRUNCATE recipes, ingredients, orders CASCADE"))


def test_owner_opens_a_suggestion_and_a_dish_off_the_list_is_refused(recipe_api):
    client, engine = recipe_api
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
        chicken = session.get(MenuItem, CHICKEN_ITEM)
        add_order(session, R, datetime.now(UTC), [(chicken, 4, "16.50")])
        source_id = change_ingredient_cost(session, R, garlic.id, Decimal("0.0125")).change.id
        session.commit()
    login(client)

    response = client.get(URL.format(CHICKEN_ITEM), params={"preset": "today"})

    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    # Loses 0.0125 per dish: 16.50 + 0.0125 rounds up to 16.52.
    assert {key: body[key] for key in ("current_price", "suggested_price", "units_sold")} == {
        "current_price": "16.50",
        "suggested_price": "16.52",
        "units_sold": 5,  # 4 + 1 sold by the seed
    }
    assert (body["margin_restored_per_dish"], body["margin_restored_for_period"]) == (
        "0.02",
        "0.10",
    )
    assert body["demand"]["status"] == "not_enough_history"
    assert [change["source_id"] for change in body["cost_changes"]] == [source_id]
    with Session(engine) as session:
        audit = session.scalar(
            select(StaffAudit).where(StaffAudit.target == "margin_losers:suggestion")
        )
        assert (audit.action, audit.outcome) == ("reports.read", "allowed")

    refused = client.get(URL.format(FRIES_ITEM), params={"preset": "today"})
    assert (refused.status_code, refused.json()["code"]) == (404, "dish_not_on_list")

    enroll(client, "Waiter")
    login(client, "test.waiter")
    assert client.get(URL.format(CHICKEN_ITEM)).status_code == 403


def _change(elasticity: str) -> price_suggestion.PastPriceChange:
    value = Decimal(elasticity)
    return price_suggestion.PastPriceChange(
        changed_at=_noon(30),
        old_price=Decimal(9),
        new_price=Decimal(11),
        days_before=14,
        days_after=14,
        daily_before=Decimal(2),
        daily_after=Decimal(6),
        elasticity=value,
        elasticity_low=value,
        elasticity_high=value,
    )


@pytest.mark.parametrize("suggested", ["16.50", "17.00"])
def test_a_projection_at_or_beyond_the_arc_limit_is_out_of_range(suggested):
    # 9 -> 11 with sales 2 -> 6 a day is elasticity +5. 11 -> 16.50 is an arc rise of 0.4,
    # so 5 x 0.4 = 2: the limit, with no finite answer; 17.00 is beyond it.
    assert price_suggestion._demand_change(Decimal(5), Decimal(suggested), Decimal(11)) is None
    demand = price_suggestion._demand([_change("5")], Decimal(suggested), Decimal(11))

    assert (demand.status, demand.change_percent, demand.elasticity) == (
        "out_of_range",
        None,
        Decimal("5.00"),
    )
    assert demand.basis  # the evidence is still shown


def test_a_fall_to_zero_is_the_lower_limit_and_still_projected():
    # -10 x the arc rise 0.2 of 9 -> 11 is exactly -2: every dish lost.
    assert price_suggestion._demand_change(Decimal(-10), Decimal(11), Decimal(9)) == -100


def test_a_dish_on_the_period_list_whose_margin_recovered_since_says_so(recipe_api):
    client, engine = recipe_api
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
        garlic_id = garlic.id
    login(client)
    today = client.get(BASE + "/insights/margin-losers", params={"preset": "today"}).json()
    yesterday = str(date.fromisoformat(today["period"]["start_date"]) - timedelta(days=1))
    window = client.get(BASE + "/insights/margin-losers", params={"start_date": yesterday})
    starts_at = datetime.fromisoformat(window.json()["period"]["starts_at"])
    with Session(engine) as session:
        chicken = session.get(MenuItem, CHICKEN_ITEM)
        add_order(session, R, starts_at + timedelta(hours=8), [(chicken, 3, "16.50")])
        rose = change_ingredient_cost(session, R, garlic_id, Decimal("0.02")).change
        rose.changed_at = starts_at + timedelta(hours=2)  # during yesterday
        session.commit()
        change_ingredient_cost(session, R, garlic_id, Decimal("0.01"))  # back today
        session.commit()

    listed = client.get(BASE + "/insights/margin-losers", params={"start_date": yesterday})
    assert [dish["menu_item_id"] for dish in listed.json()["ranked"]] == [str(CHICKEN_ITEM)]
    opened = client.get(URL.format(CHICKEN_ITEM), params={"start_date": yesterday})

    assert opened.status_code == 200, opened.text
    body = opened.json()
    assert (body["status"], body["suggested_price"], body["demand"]) == (
        "margin_recovered",
        None,
        None,
    )
    assert body["margin_lost_per_dish"] == "0.000000"


@pytest.fixture
def chicken_prices(recipe_api):
    """Puts back the chicken's committed price rows this test rewrites, so later tests see
    the seeded 16.50 again."""
    with Session(recipe_api[1]) as session:
        saved = [
            {column: getattr(row, column) for column in ("id", "restaurant_id", "menu_item_id",
             "currency", "amount", "valid_from", "valid_to", "created_at")}
            for row in session.scalars(
                select(MenuItemPrice).where(MenuItemPrice.menu_item_id == CHICKEN_ITEM)
            )
        ]  # fmt: skip
    yield recipe_api
    with Session(recipe_api[1]) as session:
        session.execute(delete(MenuItemPrice).where(MenuItemPrice.menu_item_id == CHICKEN_ITEM))
        session.add_all(MenuItemPrice(**row) for row in saved)
        session.commit()


def test_a_projection_exactly_at_the_limit_after_rounding_is_out_of_range(chicken_prices):
    """Theana's case: 8 -> 9 with sales 2 -> 6 a day, then cost 1.00 -> 3.40 today.

    Elasticity 8.5; 9 -> 11.40 is an arc rise of 2.4 / 10.2; 8.5 x that is exactly 2, which
    Decimal division used to round to 1.999...9 and then crash."""
    client, engine = chicken_prices
    with Session(engine) as session:
        meat = Ingredient(
            restaurant_id=R, name="Chicken", base_unit="piece", unit_cost=Decimal(1), currency="USD"
        )
        plate = Recipe(
            restaurant_id=R,
            name="Chicken plate",
            yield_quantity=1,
            yield_unit="piece",
            menu_item_id=CHICKEN_ITEM,
        )
        session.add_all([meat, plate])
        session.flush()
        add_component(
            session, R, plate.id, ingredient_id=meat.id, quantity=Decimal(1), unit="piece"
        )
        mark_recipe_complete(session, R, plate.id)
        price = session.scalar(
            select(MenuItemPrice).where(MenuItemPrice.menu_item_id == CHICKEN_ITEM)
        )
        price.amount, price.valid_from, price.valid_to = Decimal(8), _noon(60), _noon(20)
        session.flush()
        session.add(
            MenuItemPrice(
                restaurant_id=R,
                menu_item_id=CHICKEN_ITEM,
                currency="USD",
                amount=Decimal(9),
                valid_from=_noon(20),
            )
        )
        chicken = session.get(MenuItem, CHICKEN_ITEM)
        for step in range(14):
            add_order(session, R, _noon(34 - step), [(chicken, 2, "8.00")])
            add_order(session, R, _noon(19 - step), [(chicken, 6, "9.00")])
        session.commit()
        add_order(session, R, datetime.now(UTC), [(chicken, 1, "9.00")])
        change_ingredient_cost(session, R, meat.id, Decimal("3.40"))
        session.commit()
    login(client)

    response = client.get(URL.format(CHICKEN_ITEM), params={"preset": "today"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["suggested_price"], body["break_even_drop_percent"]) == ("11.40", "30.0")
    demand = body["demand"]
    assert (demand["status"], demand["elasticity"]) == ("out_of_range", "8.50")
    assert (
        demand["expected_change_percent"],
        demand["change_percent_low"],
        demand["change_percent_high"],
    ) == (None, None, None)
