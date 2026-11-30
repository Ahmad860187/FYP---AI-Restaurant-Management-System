"""SCRUM-149 approval-month totals and source records against migrated PostgreSQL."""

from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.insights import metrics
from app.models import MenuItem, SuggestionDecision
from scripts.seed import RESTAURANT_ID
from tests.test_insights import add_order
from tests.test_price_changes import EFFECT, _approve_in_the_past, _noon, _two_weeks_each_side
from tests.test_recipes import CHICKEN_ITEM, HUMMUS_ITEM
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api

URL = BASE + "/insights/suggestions/outcomes"


def _snapshot(number, kind, unit):
    return {
        "id": f"{number:064x}",
        "kind": kind,
        "subject": str(HUMMUS_ITEM),
        "title": f"Action {number}",
        "expected_effect": {"amount": "45.00", "unit": unit},
        "evidence": {"summary": "Synthetic prior estimate", "details": []},
    }


@pytest.mark.parametrize(
    ("cost_per_dish", "expected", "observed", "difference"),
    [
        (Decimal("0.445"), "847.70", "734.16", "-113.54"),
        (Decimal("0.445123"), "847.68", "734.15", "-113.53"),
    ],
    ids=["exact_cents", "fractional_cents"],
)
def test_monthly_report_keeps_losses_excludes_estimates_and_opens_records(
    staff_api, cost_per_dish, expected, observed, difference
):
    client, engine = staff_api
    login(client)
    with Session(engine) as session:
        approval = _approve_in_the_past(session, days_ago=20, cost_per_dish=cost_per_dish)
        _two_weeks_each_side(session, session.get(MenuItem, HUMMUS_ITEM))
        day = approval.approved_at.date()
        approval_id = approval.id
        for number, decision, status, kind, unit, linked in (
            (1, "approved", "applied", "cost", "USD", approval_id),
            (2, "approved", "manual", "service", "minutes", None),
            (3, "declined", "not_requested", "prep", "USD", None),
        ):
            proposal = _snapshot(number, kind, unit)
            session.add(
                SuggestionDecision(
                    restaurant_id=RESTAURANT_ID,
                    fingerprint=proposal["id"],
                    business_date=day,
                    decision=decision,
                    execution_status=status,
                    price_approval_id=linked,
                    proposal=proposal,
                )
            )
        session.commit()

    response = client.get(URL, params={"month": day.isoformat()[:7]})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    report = response.json()
    assert report["totals"] == [
        {"currency": "USD", "margin_difference": difference, "action_count": 1}
    ]
    measured, manual = sorted(report["actions"], key=lambda row: row["suggestion"]["id"])
    assert measured["status"] == "measured"
    assert measured["margin_difference"] == difference
    assert measured["suggestion"]["price_approval_id"] == str(approval_id)
    assert manual["reason"] == "manual_followup"
    assert manual["margin_difference"] is None
    assert manual["suggestion"]["expected_effect"] == {"amount": "45.00", "unit": "minutes"}

    effect_url = EFFECT.format(approval_id)
    effect = client.get(effect_url)
    assert effect.status_code == 200, effect.text
    assert effect.json()["outcome"] == {
        "status": "measured",
        "reason": None,
        "expected_margin": expected,
        "observed_margin": observed,
        "margin_difference": difference,
    }
    assert Decimal(observed) - Decimal(expected) == Decimal(difference)

    url = effect_url + "/orders"
    before = client.get(url, params={"window": "before"}).json()
    assert sum(row["dishes_sold"] for row in before["rows"]) == before["dishes_sold"] == 140
    first = client.get(url, params={"window": "after", "limit": 8})
    assert first.status_code == 200, first.text
    assert first.headers["cache-control"] == "no-store"
    first_page = first.json()
    last = client.get(url, params={"window": "after", "offset": first_page["next_offset"]}).json()
    assert first_page["next_offset"] == 8
    assert last["next_offset"] is None
    rows = first_page["rows"] + last["rows"]
    assert len({row["order_id"] for row in rows}) == 14
    assert sum(row["dishes_sold"] for row in rows) == first_page["dishes_sold"] == 112


def test_declining_dish_uptake_with_steady_traffic_counts_as_a_monthly_loss(staff_api):
    client, engine = staff_api
    login(client)
    with Session(engine) as session:
        approval = _approve_in_the_past(session, days_ago=20)
        hummus = session.get(MenuItem, HUMMUS_ITEM)
        chicken = session.get(MenuItem, CHICKEN_ITEM)
        for start, uptake, price in ((34, 10, "6.50"), (19, 6, "7.00")):
            for step in range(14):
                for order in range(12):
                    lines = [(chicken, 1, "10.00")]
                    if order < uptake:
                        lines.append((hummus, 1, price))
                    add_order(session, RESTAURANT_ID, _noon(start - step), lines)
        day = approval.approved_at.date()
        approval_id = approval.id
        proposal = _snapshot(1, "cost", "USD")
        session.add(
            SuggestionDecision(
                restaurant_id=RESTAURANT_ID,
                fingerprint=proposal["id"],
                business_date=day,
                decision="approved",
                execution_status="applied",
                price_approval_id=approval_id,
                proposal=proposal,
            )
        )
        session.commit()

    response = client.get(EFFECT.format(approval_id))
    assert response.status_code == 200, response.text
    effect = response.json()
    assert effect["verdict"] == "loss"
    assert effect["outcome"]["margin_difference"] == "-297.08"

    response = client.get(URL, params={"month": day.isoformat()[:7]})
    assert response.status_code == 200, response.text
    report = response.json()
    (action,) = report["actions"]
    assert action["status"] == "measured"
    assert action["margin_difference"] == "-297.08"
    assert report["totals"] == [
        {"currency": "USD", "margin_difference": "-297.08", "action_count": 1}
    ]


@pytest.mark.parametrize("busy_days", [1, 14])
def test_shared_sales_bump_stays_out_of_monthly_total(staff_api, busy_days):
    client, engine = staff_api
    login(client)
    with Session(engine) as session:
        approval = _approve_in_the_past(session, days_ago=20)
        hummus = session.get(MenuItem, HUMMUS_ITEM)
        chicken = session.get(MenuItem, CHICKEN_ITEM)
        for step in range(14):
            extra = 6 if step < busy_days else 0
            # Both dishes share one order per day. Only the hummus price changes.
            add_order(
                session,
                RESTAURANT_ID,
                _noon(34 - step),
                [(hummus, 10, "6.50"), (chicken, 3, "10.00")],
            )
            add_order(
                session,
                RESTAURANT_ID,
                _noon(19 - step),
                [(hummus, 10 + extra, "7.00"), (chicken, 3 + extra, "10.00")],
            )
        day = approval.approved_at.date()
        proposal = _snapshot(1, "cost", "USD")
        session.add(
            SuggestionDecision(
                restaurant_id=RESTAURANT_ID,
                fingerprint=proposal["id"],
                business_date=day,
                decision="approved",
                execution_status="applied",
                price_approval_id=approval.id,
                proposal=proposal,
            )
        )
        session.commit()

    response = client.get(URL, params={"month": day.isoformat()[:7]})
    assert response.status_code == 200, response.text
    report = response.json()
    (action,) = report["actions"]
    assert action["status"] == "uncertain"
    assert action["reason"] == "other_order_volume_changed"
    assert action["margin_difference"] is None
    assert report["totals"] == []


def test_month_and_permissions_for_approved_action_report(staff_api):
    client, engine = staff_api
    assert client.get(URL).status_code == 401
    login(client)
    with Session(engine) as session:
        month = metrics.restaurant_context(session, RESTAURANT_ID).today.isoformat()[:7]
    assert client.get(URL).json() == {"month": month, "totals": [], "actions": []}
    assert client.get(URL, params={"month": "2026-13"}).status_code == 422
    assert client.get(URL, params={"month": "0000-01"}).status_code == 422
    enroll(client, "Waiter")
    login(client, "test.waiter")
    assert client.get(URL).status_code == 403
