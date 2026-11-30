"""Approving a price and measuring its effect (SCRUM-92) against migrated PostgreSQL.

Synthetic data on the worked example of tests/test_recipes.py: the hummus plate cost
0.445 when the change was approved, and that cost is frozen for both windows.
Hummus went 6.50 -> 7.00 twenty days ago, measured over 14 days each side:

    before  9 and 11 a day in turn (10 a day) x (6.50 - 0.445) = 60.55 a day
    after   7 and 9 a day in turn  (8 a day)  x (7.00 - 0.445) = 52.44 a day
    change                                                     = -8.11 a day
    95% range: -8.11 +/- 4.85, all below zero, so a loss.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app import menu_prices
from app.insights import metrics, price_effect
from app.models import (
    Ingredient,
    MenuItem,
    MenuItemPrice,
    PriceChangeApproval,
    Recipe,
    StaffAudit,
    StaffUser,
)
from app.recipes import add_component, change_ingredient_cost, mark_recipe_complete
from app.routers import price_changes
from app.schemas.insights import Period
from scripts.seed import RESTAURANT_ID as R
from tests.test_insights import add_order
from tests.test_margin_losers import _backdate_prices
from tests.test_recipes import CHICKEN_ITEM, HUMMUS_ITEM
from tests.test_recipes import kitchen as kitchen
from tests.test_recipes import menu as menu
from tests.test_recipes import session as session
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api

SUGGESTION = BASE + "/insights/margin-losers/{}/suggestion"
APPROVE = SUGGESTION + "/approve"
EFFECT = BASE + "/insights/price-changes/{}/effect"
TODAY = {"preset": "today"}


def _noon(days_ago: int) -> datetime:
    return (datetime.now(UTC) - timedelta(days=days_ago)).replace(
        hour=12, minute=0, second=0, microsecond=0
    )


def _approve_in_the_past(
    session: Session,
    days_ago: int,
    measure_days: int = 14,
    *,
    cost_per_dish: Decimal = Decimal("0.445"),
):
    """Hummus 6.50 -> 7.00 approved ``days_ago`` days ago, with its price history."""
    owner = StaffUser(login="owner.price-effect", password_hash="synthetic-hash")
    session.add(owner)
    old = session.scalar(select(MenuItemPrice).where(MenuItemPrice.menu_item_id == HUMMUS_ITEM))
    approved_at = _noon(days_ago)
    old.amount, old.valid_from, old.valid_to = Decimal("6.50"), _noon(90), approved_at
    session.flush()
    new = MenuItemPrice(
        restaurant_id=R,
        menu_item_id=HUMMUS_ITEM,
        currency="USD",
        amount=Decimal("7.00"),
        valid_from=approved_at,
    )
    session.add(new)
    session.flush()
    approval = PriceChangeApproval(
        restaurant_id=R,
        menu_item_id=HUMMUS_ITEM,
        price_id=new.id,
        currency="USD",
        old_price=Decimal("6.50"),
        new_price=Decimal("7.00"),
        suggested_price=Decimal("7.00"),
        cost_per_dish=cost_per_dish,
        period_start=approved_at.date() - timedelta(days=7),
        period_end=approved_at.date() - timedelta(days=1),
        measure_days=measure_days,
        approved_by=owner.id,
        approved_at=approved_at,
    )
    session.add(approval)
    session.flush()
    return approval


@pytest.fixture
def hummus(session: Session, menu):
    # Only this test's sales count: other tests may leave committed orders behind. The
    # truncate is part of this test's transaction, which is rolled back afterwards.
    session.execute(text("TRUNCATE orders CASCADE"))
    for recipe in ("sauce", "hummus"):
        mark_recipe_complete(session, R, menu[recipe])
    return session.get(MenuItem, HUMMUS_ITEM)


def _measure(session: Session, approval) -> price_effect.PriceEffect:
    restaurant, _, _ = metrics.resolve_scope(session, R, SimpleNamespace(period=Period()))
    return price_effect.measure(session, approval, restaurant.timezone, restaurant.today)


def test_an_approved_change_is_measured_against_the_days_before_it(session, hummus):
    approval = _approve_in_the_past(session, days_ago=20)
    _two_weeks_each_side(session, hummus)

    effect = _measure(session, approval)

    assert effect.status == "measured"
    assert (effect.before.open_days, effect.after.open_days) == (14, 14)
    assert (effect.before.dishes_per_day, effect.after.dishes_per_day) == (10, 8)
    assert effect.cost_per_dish == Decimal("0.445")
    assert effect.before.margin_per_day == Decimal("60.550")
    assert effect.after.margin_per_day == Decimal("52.440")
    assert effect.margin_change_per_day == Decimal("-8.110")
    assert effect.margin_change_low < effect.margin_change_per_day < effect.margin_change_high < 0
    assert effect.verdict == "loss"
    outcome = effect.outcome()
    assert outcome.status == "measured"
    assert outcome.expected_margin == Decimal("847.70")
    assert outcome.observed_margin == Decimal("734.16")
    assert outcome.margin_difference == Decimal("-113.54")
    assert sum(effect.after.sales_by_day.values()) == 112
    assert list(effect.after.sales_by_day) == sorted(effect.after.sales_by_day)


def _two_weeks_each_side(session: Session, hummus) -> None:
    for step in range(14):
        add_order(session, R, _noon(34 - step), [(hummus, 9 + 2 * (step % 2), "6.50")])
        add_order(session, R, _noon(19 - step), [(hummus, 7 + 2 * (step % 2), "7.00")])


def test_an_inconclusive_comparison_keeps_sale_records_and_withholds_totals(session, hummus):
    approval = _approve_in_the_past(session, days_ago=20)
    for step in range(14):
        units = 3 + 14 * (step % 2)
        add_order(session, R, _noon(34 - step), [(hummus, units, "6.50")])
        add_order(session, R, _noon(19 - step), [(hummus, units, "7.00")])

    effect = _measure(session, approval)
    assert effect.before.open_days == effect.after.open_days == 14
    assert (
        sum(effect.before.sales_by_day.values()) == sum(effect.after.sales_by_day.values()) == 140
    )
    assert effect.outcome() == price_effect.Outcome("uncertain", "interval_overlaps_zero")


def test_a_shift_in_total_order_traffic_withholds_the_price_result(session, hummus):
    approval = _approve_in_the_past(session, days_ago=20)
    _two_weeks_each_side(session, hummus)
    chicken = session.get(MenuItem, CHICKEN_ITEM)
    for step in range(14):
        # The chicken quantity is unchanged, but it is split across more orders.
        add_order(session, R, _noon(34 - step), [(chicken, 2, "10.00")])
        for _ in range(2):
            add_order(session, R, _noon(19 - step), [(chicken, 1, "10.00")])

    effect = _measure(session, approval)
    assert effect.outcome() == price_effect.Outcome("uncertain", "other_order_volume_changed")
    assert effect.margin_change_per_day is None
    assert effect.after.dishes_sold == 112


def test_a_later_ingredient_change_leaves_a_finished_result_unchanged(session, hummus, menu):
    approval = _approve_in_the_past(session, days_ago=20)
    _two_weeks_each_side(session, hummus)
    first = _measure(session, approval)

    change_ingredient_cost(session, R, menu["garlic"], Decimal("0.05"))  # sauce costs 5x

    again = _measure(session, approval)
    assert (again.margin_change_per_day, again.verdict) == (first.margin_change_per_day, "loss")
    assert again.cost_per_dish == Decimal("0.445")


def test_a_manual_price_edit_inside_a_window_gives_no_result(session, hummus):
    approval = _approve_in_the_past(session, days_ago=20)
    _two_weeks_each_side(session, hummus)
    approved = session.get(MenuItemPrice, approval.price_id)
    approved.valid_to = _noon(18)  # 7.00 for two days, then 5.00
    session.flush()
    session.add(
        MenuItemPrice(
            restaurant_id=R,
            menu_item_id=HUMMUS_ITEM,
            currency="USD",
            amount=Decimal("5.00"),
            valid_from=_noon(18),
        )
    )
    session.flush()

    effect = _measure(session, approval)

    assert (effect.status, effect.margin_change_per_day, effect.verdict) == (
        "price_changed",
        None,
        None,
    )
    assert effect.outcome() == price_effect.Outcome("unavailable", "price_changed")


def test_a_second_approval_while_measuring_shows_at_once(session, hummus):
    approval = _approve_in_the_past(session, days_ago=3)
    assert _measure(session, approval).status == "measuring"

    menu_prices.set_price(session, R, HUMMUS_ITEM, Decimal("7.50"), actor_id=approval.approved_by)

    assert _measure(session, approval).status == "price_changed"


def test_a_change_is_measuring_until_its_window_is_complete(session, hummus):
    approval = _approve_in_the_past(session, days_ago=3)

    effect = _measure(session, approval)

    assert effect.status == "measuring"
    assert (effect.margin_change_per_day, effect.verdict) == (None, None)


def test_too_few_open_days_are_not_a_result(session, hummus):
    approval = _approve_in_the_past(session, days_ago=20)
    add_order(session, R, _noon(25), [(hummus, 10, "6.50")])
    add_order(session, R, _noon(15), [(hummus, 8, "7.00")])

    effect = _measure(session, approval)

    assert (effect.status, effect.verdict) == ("not_enough_days", None)
    assert effect.outcome() == price_effect.Outcome("unavailable", "not_enough_days")


@pytest.fixture
def recipe_api(staff_api):
    yield staff_api
    with staff_api[1].begin() as connection:
        connection.execute(
            text("TRUNCATE price_change_approvals, recipes, ingredients, orders CASCADE")
        )


def _losing_chicken(engine) -> None:
    """Chicken loses 0.0125 a dish today, so 16.50 is suggested as 16.52."""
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
        # 16.50 held long before the approval, so its before window can be measured.
        session.execute(
            update(MenuItemPrice)
            .where(MenuItemPrice.menu_item_id == CHICKEN_ITEM)
            .values(valid_from=_noon(60))
        )
        session.commit()
        chicken = session.get(MenuItem, CHICKEN_ITEM)
        add_order(session, R, datetime.now(UTC), [(chicken, 4, "16.50")])
        change_ingredient_cost(session, R, garlic.id, Decimal("0.0125"))
        session.commit()


def _current_price(engine) -> Decimal:
    with Session(engine) as session:
        return session.scalar(
            select(MenuItemPrice.amount).where(
                MenuItemPrice.menu_item_id == CHICKEN_ITEM, MenuItemPrice.valid_to.is_(None)
            )
        )


def test_a_price_changes_only_when_the_owner_approves_it(recipe_api):
    client, engine = recipe_api
    _losing_chicken(engine)
    login(client)
    suggestion = client.get(SUGGESTION.format(CHICKEN_ITEM), params=TODAY).json()
    assert suggestion["suggested_price"] == "16.52"
    assert _current_price(engine) == Decimal("16.50")  # opening a suggestion changes nothing

    body = {"period": TODAY, "seen_price": "16.50", "price": "16.50"}
    unchanged = client.post(APPROVE.format(CHICKEN_ITEM), json=body)
    assert (unchanged.status_code, unchanged.json()["code"]) == (422, "price_unchanged")

    # The owner may approve another price than the one suggested.
    approved = client.post(APPROVE.format(CHICKEN_ITEM), json={**body, "price": "16.75"})

    assert approved.status_code == 201, approved.text
    record = approved.json()
    assert {key: record[key] for key in ("old_price", "new_price", "suggested_price")} == {
        "old_price": "16.50",
        "new_price": "16.75",
        "suggested_price": "16.52",
    }
    assert record["measure_days"] == 14
    assert _current_price(engine) == Decimal("16.75")
    with Session(engine) as session:
        audit = session.scalar(select(StaffAudit).where(StaffAudit.action == "menu.prices.update"))
        assert (audit.target, audit.detail) == (
            str(CHICKEN_ITEM),
            '{"before": "16.50", "after": "16.75"}',
        )

    # A second approval of what the owner saw before is refused: the price moved.
    again = client.post(APPROVE.format(CHICKEN_ITEM), json={**body, "price": "16.52"})
    assert (again.status_code, again.json()["code"]) == (409, "price_changed")

    effect = client.get(EFFECT.format(record["approval_id"]))
    assert effect.status_code == 200, effect.text
    assert effect.headers["Cache-Control"] == "no-store"
    assert (effect.json()["status"], effect.json()["verdict"]) == ("measuring", None)
    assert effect.json()["outcome"] == {
        "status": "measuring",
        "reason": "window_open",
        "expected_margin": None,
        "observed_margin": None,
        "margin_difference": None,
    }
    assert effect.json()["cost_per_dish"] == "0.062500"  # frozen: 5 g x 0.0125

    enroll(client, "Waiter")
    login(client, "test.waiter")
    denied = client.post(APPROVE.format(CHICKEN_ITEM), json={**body, "seen_price": "16.75"})
    assert denied.status_code == 403


def test_after_a_manual_price_edit_the_effect_withholds_its_margins(recipe_api):
    client, engine = recipe_api
    _losing_chicken(engine)
    login(client)
    body = {"period": TODAY, "seen_price": "16.50", "price": "16.75"}
    approval = client.post(APPROVE.format(CHICKEN_ITEM), json=body).json()
    # A manager then sets another price by hand, the usual way.
    manual = client.put(BASE + f"/menu-items/{CHICKEN_ITEM}/price", json={"amount": "15.00"})
    assert manual.status_code == 200, manual.text

    effect = client.get(EFFECT.format(approval["approval_id"])).json()

    assert effect["status"] == "price_changed"
    for window in (effect["before"], effect["after"]):
        assert window["margin_per_day"] is None  # would value sales at the wrong price
        assert isinstance(window["dishes_sold"], int)  # the facts stay
    assert (effect["margin_change_per_day"], effect["verdict"]) == (None, None)


def test_saving_the_same_price_again_is_not_a_price_change(session, hummus):
    approval = _approve_in_the_past(session, days_ago=20)
    _two_weeks_each_side(session, hummus)
    approved = session.get(MenuItemPrice, approval.price_id)
    approved.valid_to = _noon(15)  # a manager saves 7.00 again mid-window
    session.flush()
    session.add(
        MenuItemPrice(
            restaurant_id=R,
            menu_item_id=HUMMUS_ITEM,
            currency="USD",
            amount=Decimal("7.00"),
            valid_from=_noon(15),
        )
    )
    session.flush()

    effect = _measure(session, approval)

    assert (effect.status, effect.verdict) == ("measured", "loss")
    assert effect.margin_change_per_day == Decimal("-8.110")


def test_a_price_changed_during_the_recompute_is_never_overwritten(recipe_api, monkeypatch):
    client, engine = recipe_api
    _losing_chicken(engine)
    login(client)
    original = price_changes.resolve_suggestion

    def someone_edits_first(session, tenant, item_id, period):
        # Another manager saves 15.00 after the owner's screen showed 16.50.
        with Session(engine) as other:
            owner = other.scalar(select(StaffUser.id).where(StaffUser.login == "test.owner"))
            menu_prices.set_price(other, R, CHICKEN_ITEM, Decimal("15.00"), actor_id=owner)
            other.commit()
        return original(session, tenant, item_id, period)

    monkeypatch.setattr(price_changes, "resolve_suggestion", someone_edits_first)

    stale = client.post(
        APPROVE.format(CHICKEN_ITEM),
        json={"period": TODAY, "seen_price": "16.50", "price": "16.52"},
    )

    assert (stale.status_code, stale.json()["code"]) == (409, "price_changed")
    assert _current_price(engine) == Decimal("15.00")  # the newer price stands
    with Session(engine) as session:
        assert session.scalar(select(PriceChangeApproval)) is None
