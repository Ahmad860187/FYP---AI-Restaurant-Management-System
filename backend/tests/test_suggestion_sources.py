"""Daily action sources use recorded facts and stable suppression keys."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.insights import daily_findings, metrics, prep_suggestions, suggestions
from app.models import MenuItem, MenuItemPrice
from app.recipes import change_ingredient_cost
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
from tests.test_staff_access import login
from tests.test_staff_access import staff_api as staff_api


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
    assert (candidate.effect_amount, candidate.effect_unit) == (Decimal("0.50"), "USD")
    assert "at the same volume" in candidate.evidence["summary"]
    assert candidate.evidence["source"]["path"] == (
        f"/insights/margin-losers?start_date={start}&end_date={end}&limit=50"
    )
    assert {"label": "Portions sold", "value": "4"} in candidate.evidence["details"]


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
