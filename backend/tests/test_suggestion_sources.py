"""Daily action sources use recorded facts and stable suppression keys."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import menu_prices
from app.insights import daily_findings, metrics, prep_suggestions, suggestions
from app.models import (
    Ingredient,
    MenuItem,
    MenuItemPrice,
    PriceChangeApproval,
    Recipe,
    StaffSensitiveAudit,
    StaffUser,
    SuggestionDecision,
)
from app.recipes import add_component, change_ingredient_cost, mark_recipe_complete
from app.schemas.common import Currency
from scripts.seed import RESTAURANT_ID
from tests.test_insights import add_order
from tests.test_kitchen_live import station
from tests.test_margin_losers import week as week
from tests.test_recipes import HUMMUS_ITEM
from tests.test_recipes import kitchen as kitchen
from tests.test_recipes import menu as menu
from tests.test_recipes import session as session
from tests.test_service_alerts import alerts, backdate, place, serve, served_history
from tests.test_staff_access import BASE, login
from tests.test_staff_access import staff_api as staff_api

URL = BASE + "/insights/suggestions"


def test_sales_candidates_only_use_recorded_shortfalls_and_fingerprint_the_facts():
    day = date(2026, 11, 28)
    finding = daily_findings.SalesFinding(
        hour=18,
        observed=Decimal("80"),
        expected=Decimal("100"),
        difference=Decimal("-20"),
        lower=Decimal("85"),
        upper=Decimal("105"),
        history=[
            daily_findings.SalesSample(
                business_date=day - timedelta(days=7), net_sales=Decimal("100")
            )
        ],
    )
    report = daily_findings.DailyFindings(
        business_date=day,
        timezone="Asia/Beirut",
        currency=Currency.USD,
        status="unusual",
        missing_dates=[],
        findings=[
            finding,
            finding.model_copy(update={"hour": 17, "difference": Decimal("20")}),
            finding.model_copy(update={"hour": 19, "history": []}),
        ],
    )
    [candidate] = suggestions._sales(report)
    assert (candidate.effect_amount, candidate.effect_unit) == (Decimal("20"), "USD")
    assert candidate.evidence["source"]["path"] == (
        "/insights/brief/daily-sales-evidence?business_date=2026-11-28&hour=18"
    )
    assert suggestions._sales(report.model_copy(update={"status": "insufficient_history"})) == []

    next_day = report.model_copy(update={"business_date": day + timedelta(days=1)})
    [unchanged] = suggestions._sales(next_day)
    assert unchanged.fingerprint == candidate.fingerprint
    assert unchanged.evidence["source"]["business_date"] == "2026-11-29"
    changed = finding.model_copy(update={"observed": Decimal("75"), "difference": Decimal("-25")})
    [changed_candidate] = suggestions._sales(report.model_copy(update={"findings": [changed]}))
    assert changed_candidate.fingerprint != candidate.fingerprint


def test_prep_suggestion_uses_one_extra_portion_cost_and_an_upcoming_daypart():
    day = date(2026, 11, 29)
    basis = prep_suggestions.PrepBasis(
        dates=[day - timedelta(weeks=week) for week in (1, 2, 3)], sold_out_dates=[]
    )
    row = prep_suggestions.PrepSuggestion(
        item_id=UUID(int=1),
        item="Hummus",
        morning=3,
        lunch=5,
        evening=None,
        waste_per_extra_portion=Decimal("1.25"),
        sales_per_missing_portion=Decimal("3.50"),
        basis={"morning": basis, "lunch": basis, "evening": basis},
    )
    plan = prep_suggestions.PrepPlan(
        business_date=day,
        today=day,
        timezone="Asia/Beirut",
        currency="USD",
        sample_days=3,
        minimum_sample_days=3,
        rows=[row],
    )
    now = datetime(2026, 11, 29, 13, tzinfo=ZoneInfo(plan.timezone))
    [candidate] = suggestions._prep(plan, now)
    assert candidate.effect_amount == Decimal("1.25")
    assert candidate.title == "Plan 5 portions of Hummus for lunch"
    assert candidate.evidence["source"]["path"].endswith("&part=lunch&bookings=0")
    assert "each extra portion" in candidate.evidence["summary"]
    no_cost = row.model_copy(update={"waste_per_extra_portion": None})
    assert suggestions._prep(plan.model_copy(update={"rows": [no_cost]}), now) == []


def test_cost_candidate_matches_recorded_lost_margin_for_completed_days(session, week):
    tenant = RESTAURANT_ID
    context = metrics._restaurant(session, tenant)
    today = context.today
    start, end = today - timedelta(days=7), today - timedelta(days=1)
    start_at, end_at = metrics._window(session, start, end, context.timezone)
    session.execute(
        update(MenuItemPrice)
        .where(MenuItemPrice.restaurant_id == tenant)
        .values(valid_from=start_at - timedelta(days=1))
    )
    cost = change_ingredient_cost(session, tenant, week["garlic"], Decimal("0.02")).change
    cost.changed_at = end_at - timedelta(hours=3)
    dish = session.get(MenuItem, HUMMUS_ITEM)
    add_order(session, tenant, end_at - timedelta(hours=1), [(dish, 4, "6.50")])

    [candidate] = suggestions._costs(session, tenant, today, context.timezone)
    assert candidate.subject == str(HUMMUS_ITEM)
    assert (candidate.effect_amount, candidate.effect_unit) == (Decimal("0.52"), "USD")
    assert candidate.price_change.proposed_price == "6.63"
    assert "at the same volume" in candidate.evidence["summary"]
    assert candidate.evidence["source"]["path"] == (
        f"/insights/margin-losers?start_date={start}&end_date={end}&limit=50"
    )
    assert {"label": "Portions sold", "label_key": "portionsSold", "value": "4"} in (
        candidate.evidence["details"]
    )


def _menu_with_price_suggestion(client, engine):
    login(client)
    tenant = RESTAURANT_ID
    with Session(engine) as session:
        today = metrics._restaurant(session, tenant)
        start_at, end_at = metrics._window(
            session,
            today.today - timedelta(days=7),
            today.today - timedelta(days=1),
            today.timezone,
        )
        ingredient = Ingredient(
            restaurant_id=tenant,
            name="Price suggestion test ingredient",
            base_unit="g",
            unit_cost=Decimal("0.01"),
            currency="USD",
        )
        recipe = Recipe(
            restaurant_id=tenant,
            name="Hummus test recipe",
            yield_quantity=1,
            yield_unit="piece",
            menu_item_id=HUMMUS_ITEM,
        )
        session.add_all([ingredient, recipe])
        session.flush()
        add_component(
            session, tenant, recipe.id, ingredient_id=ingredient.id, quantity=Decimal(5), unit="g"
        )
        mark_recipe_complete(session, tenant, recipe.id)
        session.execute(
            update(MenuItemPrice)
            .where(MenuItemPrice.menu_item_id == HUMMUS_ITEM)
            .values(valid_from=start_at - timedelta(days=1))
        )
        change = change_ingredient_cost(session, tenant, ingredient.id, Decimal("0.013")).change
        change.changed_at = end_at - timedelta(hours=3)
        dish = session.get(MenuItem, HUMMUS_ITEM)
        add_order(session, tenant, end_at - timedelta(hours=1), [(dish, 4, "6.50")])
        session.commit()
    result = client.get(URL)
    assert result.status_code == 200, result.text
    [proposal] = [row for row in result.json()["suggestions"] if row["subject"] == str(HUMMUS_ITEM)]
    assert proposal["price_change"] == {
        "current_price": "6.50",
        "proposed_price": "6.52",
        "currency": "USD",
    }
    return proposal


def test_daily_price_confirmation_applies_once_and_links_audited_approval(staff_api):
    client, engine = staff_api
    proposal = _menu_with_price_suggestion(client, engine)
    decision_url = f"{URL}/{proposal['id']}/decision"
    assert client.post(decision_url, json={"decision": "approved"}).status_code == 422
    wrong = client.post(decision_url, json={"decision": "approved", "confirmed_price": "6.53"})
    assert wrong.status_code == 409
    with Session(engine) as session:
        assert menu_prices.current_price(session, RESTAURANT_ID, HUMMUS_ITEM) == Decimal("6.50")
        assert session.get(SuggestionDecision, (RESTAURANT_ID, proposal["id"])) is None

    confirmation = {"decision": "approved", "confirmed_price": "6.52"}
    result = client.post(decision_url, json=confirmation)
    assert result.status_code == 200, result.text
    applied = result.json()
    assert applied["execution_status"] == "applied"
    approval_id = UUID(applied["price_approval_id"])
    assert client.post(decision_url, json=confirmation).json() == applied
    assert client.post(decision_url, json={"decision": "declined"}).status_code == 409
    receipt = next(
        row for row in client.get(URL).json()["suggestions"] if row["id"] == proposal["id"]
    )
    assert receipt["price_approval_id"] == str(approval_id)
    effect = client.get(BASE + f"/insights/price-changes/{approval_id}/effect")
    assert effect.status_code == 200, effect.text
    with Session(engine) as session:
        assert menu_prices.current_price(session, RESTAURANT_ID, HUMMUS_ITEM) == Decimal("6.52")
        [approval] = session.scalars(select(PriceChangeApproval)).all()
        assert approval.id == approval_id
        [audit] = session.scalars(
            select(StaffSensitiveAudit).where(
                StaffSensitiveAudit.action == "suggestions.decide",
                StaffSensitiveAudit.target == proposal["id"],
            )
        ).all()
        assert audit.actor_id == approval.approved_by


def test_daily_price_confirmation_does_not_overwrite_a_newer_price(staff_api):
    client, engine = staff_api
    proposal = _menu_with_price_suggestion(client, engine)
    with Session(engine) as session:
        actor = session.scalar(select(StaffUser.id).where(StaffUser.login == "test.owner"))
        menu_prices.set_price(session, RESTAURANT_ID, HUMMUS_ITEM, Decimal("6.51"), actor_id=actor)
        session.commit()
    stale = client.post(
        f"{URL}/{proposal['id']}/decision", json={"decision": "approved", "confirmed_price": "6.52"}
    )
    assert stale.status_code == 409, stale.text
    with Session(engine) as session:
        assert menu_prices.current_price(session, RESTAURANT_ID, HUMMUS_ITEM) == Decimal("6.51")
        assert session.get(SuggestionDecision, (RESTAURANT_ID, proposal["id"])) is None
        assert session.scalar(select(PriceChangeApproval.id)) is None


@pytest.mark.parametrize("changed_fact", ["cost", "price"])
def test_declined_price_survives_day_and_volume_change(staff_api, monkeypatch, changed_fact):
    client, engine = staff_api
    tenant = RESTAURANT_ID
    restaurant_context = metrics.restaurant_context
    with Session(engine) as session:
        actual = restaurant_context(session, tenant)
    day = actual.today - timedelta(days=1)
    now = actual.now - timedelta(days=1)

    def clock(session, tenant):
        context = restaurant_context(session, tenant)
        values = dict(context._mapping)
        values.update(today=day, now=now)
        return SimpleNamespace(**values)

    monkeypatch.setattr(metrics, "restaurant_context", clock)
    monkeypatch.setattr(metrics, "_restaurant", clock)
    proposal = _menu_with_price_suggestion(client, engine)
    decline = client.post(f"{URL}/{proposal['id']}/decision", json={"decision": "declined"})
    assert decline.status_code == 200, decline.text

    with Session(engine) as session:
        _, rollover = metrics.business_window(session, day, day, actual.timezone)
        placed = rollover - timedelta(hours=1)
        dish = session.get(MenuItem, HUMMUS_ITEM)
        add_order(session, tenant, placed, [(dish, 1, "6.50")])
        session.commit()
    day, now = actual.today, actual.now
    with Session(engine) as session:
        [candidate] = suggestions._costs(session, tenant, day, actual.timezone)
        assert candidate.fingerprint == proposal["id"]
        assert candidate.effect_amount > Decimal(proposal["expected_effect"]["amount"])
    response = client.get(URL)
    assert response.status_code == 200, response.text
    assert all(row["subject"] != str(HUMMUS_ITEM) for row in response.json()["suggestions"])

    with Session(engine) as session:
        if changed_fact == "cost":
            ingredient = session.scalar(
                select(Ingredient).where(
                    Ingredient.restaurant_id == tenant,
                    Ingredient.name == "Price suggestion test ingredient",
                )
            )
            change = change_ingredient_cost(session, tenant, ingredient.id, Decimal("0.016"))
            change.change.changed_at = placed
        else:
            actor = session.scalar(select(StaffUser.id).where(StaffUser.login == "test.owner"))
            menu_prices.set_price(session, tenant, HUMMUS_ITEM, Decimal("6.51"), actor_id=actor)
        session.commit()
    response = client.get(URL)
    assert response.status_code == 200, response.text
    [new] = [row for row in response.json()["suggestions"] if row["subject"] == str(HUMMUS_ITEM)]
    assert new["id"] != proposal["id"]
    assert new["price_change"] != proposal["price_change"]


def test_service_candidate_needs_an_open_line_and_a_persisted_warning(staff_api):
    client, engine = staff_api
    login(client)
    served_history(engine, station(client, "Cold mezze"))
    order = place(client, "T12", 25)
    backdate(engine, order)
    with Session(engine) as session:
        today = metrics.catalog(session, RESTAURANT_ID).today
        assert suggestions._service(session, RESTAURANT_ID, today) == []
    [alert] = alerts(client)["alerts"]
    with Session(engine) as session:
        [candidate] = suggestions._service(session, RESTAURANT_ID, today)
    assert candidate.effect_amount == Decimal(10)
    assert candidate.effect_unit == "minutes"
    assert candidate.evidence["source"] == {
        "type": "service",
        "alert_id": alert["id"],
        "order_id": order[0]["id"],
        "order_line_id": order[0]["lines"][0]["id"],
    }
    serve(client, order)
    with Session(engine) as session:
        assert suggestions._service(session, RESTAURANT_ID, today) == []
