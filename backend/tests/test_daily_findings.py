"""Published sales findings, source amounts and synthetic detection quality."""

import asyncio
from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select, text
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


@pytest.mark.parametrize("failure", ["invalid_json", "database_error"])
def test_failed_findings_leave_brief_and_session_usable(staff_api, monkeypatch, failure):
    client, engine = staff_api
    with Session(engine) as session, session.begin():
        target = metrics.catalog(session, R).today - timedelta(days=1)
        if failure == "invalid_json":
            session.add(
                db.PublishedDailyFindings(restaurant_id=R, business_date=target, report={"x": 1})
            )
    if failure == "database_error":

        def failing_report(session, *_args):
            session.execute(text("SELECT 1 / 0"))

        monkeypatch.setattr(daily_findings, "_report", failing_report)

    login(client)
    brief = client.get(BASE + "/insights/brief")
    assert brief.status_code == 200, brief.text
    findings = brief.json()["daily_findings"]
    assert findings == {
        "business_date": str(target),
        "timezone": "Asia/Beirut",
        "currency": "USD",
        "status": "unavailable",
        "missing_dates": [],
        "findings": [],
    }
    assert "sales" in brief.json()
    standalone = client.get(BASE + "/insights/daily-findings")
    assert standalone.status_code == 200 and standalone.json() == findings


def test_closed_day_is_saved_and_reused(staff_api, monkeypatch):
    client, engine = staff_api
    daily_findings.publish_due(engine)
    with Session(engine) as session:
        target = metrics.catalog(session, R).today - timedelta(days=1)
        saved = session.get(db.PublishedDailyFindings, (R, target))
        assert saved.report["status"] == "unavailable"

    def unexpected_report(*_args):
        pytest.fail("Published days should be read without recomputing a report")

    monkeypatch.setattr(daily_findings, "_report", unexpected_report)
    daily_findings.publish_due(engine)
    login(client)
    response = client.get(BASE + "/insights/daily-findings")
    assert response.status_code == 200
    assert response.json()["status"] == "unavailable"
    assert client.get(BASE + "/insights/brief").json()["daily_findings"] == response.json()


def test_missing_history_is_retried_only_after_backoff(staff_api, monkeypatch):
    _, engine = staff_api
    zone = ZoneInfo("Asia/Beirut")
    with Session(engine) as session, session.begin():
        target = metrics.catalog(session, R).today - timedelta(days=1)
        dish = session.get(db.MenuItem, seed_id("menu:chicken"))
        add_order(session, R, datetime.combine(target, time(14), zone), [(dish, 1, "20.00")])

    clock = 100.0
    monkeypatch.setattr(daily_findings, "monotonic", lambda: clock)
    retry_after = {}
    daily_findings.publish_due(engine, retry_after=retry_after)
    deadline = clock + daily_findings.HISTORY_RETRY_SECONDS
    assert retry_after[R] == (target, deadline)
    with Session(engine) as session, session.begin():
        assert session.get(db.PublishedDailyFindings, (R, target)) is None
        dish = session.get(db.MenuItem, seed_id("menu:chicken"))
        for week in range(1, BASELINE_WEEKS + 1):
            day = target - timedelta(weeks=week)
            add_order(session, R, datetime.combine(day, time(14), zone), [(dish, 1, "20.00")])

    clock = deadline - 1
    daily_findings.publish_due(engine, retry_after=retry_after)
    with Session(engine) as session:
        assert session.get(db.PublishedDailyFindings, (R, target)) is None
    clock = deadline
    daily_findings.publish_due(engine, retry_after=retry_after)
    with Session(engine) as session:
        assert session.get(db.PublishedDailyFindings, (R, target)).report["status"] == "normal"
    assert R not in retry_after


def test_publisher_skips_restaurant_when_another_worker_holds_its_lock(staff_api):
    _, engine = staff_api
    with Session(engine) as worker, worker.begin():
        target = metrics.catalog(worker, R).today - timedelta(days=1)
        assert worker.scalar(
            select(
                func.pg_try_advisory_xact_lock(
                    daily_findings.PUBLISH_LOCK_NAMESPACE, func.hashtext(str(R))
                )
            )
        )
        daily_findings.publish_due(engine)
        assert worker.get(db.PublishedDailyFindings, (R, target)) is None
    daily_findings.publish_due(engine)
    with Session(engine) as session:
        assert session.get(db.PublishedDailyFindings, (R, target)) is not None


def test_scheduler_retries_after_an_unexpected_error(monkeypatch, caplog):
    async def exercise():
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        calls = []

        def publish(_engine, *, retry_after):
            calls.append(retry_after)
            if len(calls) == 1:
                raise RuntimeError("unexpected publisher failure")
            loop.call_soon_threadsafe(stop.set)

        monkeypatch.setattr(daily_findings, "publish_due", publish)
        monkeypatch.setattr(daily_findings, "CHECK_INTERVAL_SECONDS", 0)
        await asyncio.wait_for(daily_findings.run_scheduler(object(), stop), timeout=5)
        assert len(calls) == 2 and calls[0] is calls[1]

    asyncio.run(exercise())
    assert "Daily findings scheduler failed" in caplog.text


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
