"""Published sales findings, source amounts and synthetic detection quality."""

from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models as db
from app.insights import daily_findings, metrics
from app.insights.sales_baseline import BASELINE_WEEKS
from scripts.demo_history import generate
from scripts.seed import RESTAURANT_ID as R
from scripts.seed import seed_id
from tests.test_demo_history import END, PASSWORD
from tests.test_demo_history import empty_history as empty_history
from tests.test_insights import add_order
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api


def test_published_hour_explains_the_same_hour_and_reconciles_source_orders(staff_api):
    client, engine = staff_api
    daily_findings.publish_due(engine)
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(db.PublishedDailyFindings)) == 0

    zone = ZoneInfo("Asia/Beirut")
    with Session(engine) as session, session.begin():
        target = metrics.catalog(session, R).today - timedelta(days=1)
        dish = session.get(db.MenuItem, seed_id("menu:chicken"))
        owner = session.scalar(select(db.StaffUser.id).where(db.StaffUser.login == "test.owner"))
        for week in range(BASELINE_WEEKS + 1):
            day = target - timedelta(weeks=week)
            placed = datetime.combine(day + timedelta(days=1), time(1, 30), zone)
            for _ in range(6):
                add_order(
                    session,
                    R,
                    placed,
                    [(dish, 1, "20.00")],
                    discount="15.00" if week == 0 else None,
                    by=owner,
                )
        # A different hour makes the entire day's sales rise. Its orders must
        # never be used to explain the discount-driven 01:00 fall.
        for hour, amount in [(18, "800.00"), (19, "10.00"), (20, "15.00")]:
            add_order(session, R, datetime.combine(target, time(hour), zone), [(dish, 1, amount)])

    path = BASE + "/insights/daily-findings"
    assert client.get(path).status_code == 401
    login(client)
    daily_findings.publish_due(engine)
    response = client.get(path)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    report = response.json()
    assert (report["status"], report["business_date"]) == ("unusual", str(target))
    assert len(report["findings"]) == daily_findings.DEFAULT_LIMIT
    finding = next(item for item in report["findings"] if item["hour"] == 1)
    assert finding["difference"] == "-90.00"
    assert finding["cause"] == {
        "comparison_date": str(target - timedelta(weeks=1)),
        "label": "Discounts",
        "contributor_key": "discounts:USD",
        "change": "-90.00",
    }
    assert next(item for item in report["findings"] if item["hour"] == 18)["cause"] is None
    assert client.get(BASE + "/insights/brief").json()["daily_findings"] == report
    daily_findings.publish_due(engine)
    assert client.get(path).json() == report
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(db.PublishedDailyFindings)) == 1

    page = client.get(
        BASE + "/insights/brief/daily-sales-evidence",
        params={"business_date": str(target), "hour": 1, "limit": 100},
    ).json()
    assert page["finding"] == finding
    assert page["record_count"] == 54
    contributors = [order for order in page["records"] if order["cause_amount"] is not None]
    assert len(contributors) == 6
    assert {order["business_date"] for order in contributors} == {str(target)}
    assert sum(Decimal(order["cause_amount"]) for order in contributors) == Decimal("-90.00")

    enroll(client)
    client.cookies.clear()
    login(client, "test.waiter")
    assert client.get(path).status_code == 403


@pytest.mark.parametrize("seed", [42, 73])
def test_synthetic_discount_detection_precision_and_recall(empty_history, seed):
    receipt = generate(empty_history, seed=seed, end=END, password=PASSWORD)
    event = receipt["planted_events"]["giveaway_week"]
    starts, ends = date.fromisoformat(event["from"]), date.fromisoformat(event["through"])
    first = date.fromisoformat(receipt["start"]) + timedelta(weeks=BASELINE_WEEKS)
    counts = Counter()
    with Session(empty_history) as session:
        for offset in range((END - first).days + 1):
            day = first + timedelta(days=offset)
            result = daily_findings.for_brief(session, R, day)
            assert result.status in ("normal", "unusual")
            assert len(result.findings) <= daily_findings.DEFAULT_LIMIT
            flagged = any(finding.difference < 0 for finding in result.findings)
            if starts <= day <= ends:
                counts["caught" if flagged else "missed"] += 1
            else:
                counts["false_alert" if flagged else "clear"] += 1
                counts["quiet"] += result.status == "normal"
    assert counts == {"caught": 7, "false_alert": 3, "clear": 24, "quiet": 19}
    print(f"Synthetic seed {seed}: precision 7/10, recall 7/7. Counts {dict(counts)}")
