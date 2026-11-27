"""SCRUM-155 acceptance checks against real migrated PostgreSQL, with no model calls."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app import bills
from app import models as db
from app.db import get_engine, get_session
from app.insights import metrics
from app.insights.sales_baseline import detect_hourly_sales
from app.main import app
from app.recipes import change_ingredient_cost, recipe_cost
from app.schemas.common import Currency
from app.schemas.insights import Period, SalesBreakdownQuery, SalesSummaryQuery, SoldOutTimeQuery
from scripts import demo_history
from scripts.demo_history import generate
from scripts.demo_setup import demo_id, setup
from scripts.history_plan import DAYS, STATION_TIMES, History, checksum, history_id
from scripts.quality_test import fingerprint as database_fingerprint
from scripts.seed import RESTAURANT_ID as R
from scripts.seed import seed, seed_id

END = date(2026, 11, 26)
PASSWORD = "synthetic-history-test-only"
SPEC = History(42, END)


@pytest.fixture
def empty_history(migrated_engine, monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE restaurants, staff_users, staff_login_limits CASCADE"))
    yield migrated_engine
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE restaurants, staff_users, staff_login_limits CASCADE"))


@pytest.fixture
def history(empty_history):
    report = generate(empty_history, seed=42, end=END, password=PASSWORD)
    return empty_history, report


def snapshot(engine):
    with Session(engine) as session:
        return database_fingerprint(session)


def test_plan_is_reproducible_and_changes_with_seed():
    first = list(SPEC.orders())
    assert first == list(History(42, END).orders())
    assert checksum(first) != checksum(list(History(73, END).orders()))
    assert len({row["day"] for row in first}) == 90
    assert SPEC.start == END - timedelta(days=89)
    assert SPEC.id("order:first") != History(73, END).id("order:first")


@pytest.mark.parametrize("seed", [-1, 2**31, True, 1.5])
def test_invalid_seed(seed):
    with pytest.raises(ValueError, match="seed"):
        History(seed, END)


@pytest.mark.parametrize("environment", ["prod", "production", " PRODUCTION "])
def test_production_is_refused_before_connecting(monkeypatch, environment):
    monkeypatch.setenv("APP_ENV", environment)
    engine = create_engine("postgresql+psycopg://invalid-host/fixture_demo")
    with pytest.raises(ValueError, match="production"):
        generate(engine, end=END)


def test_non_demo_database_is_refused_before_connecting(monkeypatch):
    monkeypatch.setenv("APP_ENV", "restaurant")
    for name in ("restaurant", "restaurant_dev", "prod"):
        with pytest.raises(ValueError, match="dedicated"):
            generate(create_engine(f"postgresql+psycopg://invalid-host/{name}"), end=END)


def test_ninety_days_weekends_rollover_and_all_stations(history):
    engine, report = history
    assert report["synthetic"] is True and report["counts"]["days"] == DAYS == 90
    with Session(engine) as session:
        daily = session.execute(
            select(db.Order.business_date, func.count())
            .where(db.Order.restaurant_id == R, db.Order.business_date.between(SPEC.start, END))
            .group_by(db.Order.business_date)
        ).all()
        assert len(daily) == 90 and min(day for day, _ in daily) == SPEC.start
        weekend = [n for day, n in daily if day.weekday() >= 5]
        weekday = [n for day, n in daily if day.weekday() < 5]
        assert Decimal(sum(weekend)) / len(weekend) > Decimal(sum(weekday)) / len(weekday)
        wrong = session.scalar(
            text("""
            SELECT count(*) FROM orders WHERE business_date BETWEEN :start AND :end
            AND business_date <>
                ((created_at AT TIME ZONE 'Asia/Beirut') - interval '4 hours')::date
        """),
            {"start": SPEC.start, "end": END},
        )
        assert wrong == 0
        stations = set(
            session.scalars(select(db.OrderItem.station_id).where(db.OrderItem.status == "served"))
        )
        assert stations == {
            seed_id("station:" + key) for key in ("cold", "grill", "fryer", "bar", "pastry")
        }
        assert (
            session.scalar(
                select(func.count())
                .select_from(db.OrderItem)
                .where(db.OrderItem.status == "served")
            )
            == report["counts"]["lines"]
        )


def test_every_bill_reconciles_and_payment_rates_are_historical(history):
    engine, report = history
    with Session(engine) as session:
        orders = list(
            session.scalars(select(db.Order).where(db.Order.business_date.between(SPEC.start, END)))
        )
        gross = dict(
            session.execute(
                select(
                    db.OrderItem.order_id, func.sum(db.OrderItem.unit_price * db.OrderItem.quantity)
                ).group_by(db.OrderItem.order_id)
            ).all()
        )
        discounts = {row.order_id: row for row in session.scalars(select(db.OrderDiscount))}
        payments = {row.order_id: row for row in session.scalars(select(db.Payment))}
        assert len(payments) == report["counts"]["orders"] == len(orders)
        assert {row.currency for row in payments.values()} == {"USD", "LBP"}
        assert {row.method for row in payments.values()} == {"cash", "card"}
        for order in orders:
            off = discounts.get(order.id)
            amount = Decimal(0)
            if off:
                assert off.applied_by == demo_history.OWNER and off.restaurant_id == R
                amount = (gross[order.id] * off.percent / 100).quantize(
                    Decimal("0.01"), ROUND_HALF_UP
                )
                assert off.amount == amount
                assert off.reason_label in {"Manager goodwill", "Regular guest"}
            if order.business_date >= SPEC.giveaway_start:
                assert (
                    off is not None and off.percent == 60 and off.reason_label == "Manager goodwill"
                )
            pay = payments[order.id]
            assert pay.restaurant_id == R and pay.recorded_by == demo_history.OWNER
            assert gross[order.id] - amount == pay.applied
            assert pay.created_at >= order.created_at and pay.tip == pay.change_given == 0
            if pay.currency == "LBP":
                assert pay.method == "cash" and pay.exchange_rate == Decimal("89500")
                assert bills.convert(pay.tendered, "LBP", "USD", pay.exchange_rate) == pay.applied
            else:
                assert pay.exchange_rate is None and pay.tendered == pay.applied
        # Exercise the actual bill service too, not just independent SQL sums.
        for order in orders[:: max(1, len(orders) // 8)]:
            bill = bills.get_bill(session, R, order.id)
            assert bill.status == "closed" and bill.balance.amount == 0


def test_kitchen_history_is_monotonic_with_a_real_station_slowdown(history):
    engine, _ = history
    with Session(engine) as session:
        rows = session.execute(
            text("""
            SELECT i.id, i.status, i.status_changed_at, i.station_id, o.business_date,
                   extract(hour from o.created_at AT TIME ZONE 'Asia/Beirut') AS hour,
                   array_agg(e.to_status ORDER BY e.changed_at) AS states,
                   array_agg(e.changed_at ORDER BY e.changed_at) AS times
            FROM order_items i JOIN orders o
                ON o.id = i.order_id AND o.restaurant_id = i.restaurant_id
            JOIN order_item_status_events e
                ON e.order_item_id = i.id AND e.restaurant_id = i.restaurant_id
            WHERE o.business_date BETWEEN :start AND :end
            GROUP BY i.id, o.business_date, o.created_at
        """),
            {"start": SPEC.start, "end": END},
        ).all()
        slow_count = normal_count = 0
        waits = set()
        durations = {}
        for row in rows:
            assert row.status == "served" and row.states == [
                "queued",
                "preparing",
                "ready",
                "served",
            ]
            assert all(a < b for a, b in zip(row.times, row.times[1:], strict=False))
            assert row.status_changed_at == row.times[-1]
            minutes = (row.times[2] - row.times[1]).total_seconds() / 60
            waits.add((row.times[1] - row.times[0]).total_seconds() / 60)
            slow = (
                row.station_id == seed_id("station:grill")
                and row.business_date >= SPEC.price_day
                and row.business_date.weekday() >= 5
                and row.hour in (20, 21)
            )
            if slow:
                assert 35 <= minutes <= 45
                slow_count += 1
            else:
                station = next(
                    key for key in STATION_TIMES if row.station_id == seed_id("station:" + key)
                )
                lo, hi = STATION_TIMES[station][0]
                assert lo <= minutes <= hi
                durations.setdefault(station, set()).add(minutes)
                normal_count += 1
        assert slow_count > 0 and normal_count > slow_count
        assert len(waits) >= 4 and len(durations) == 5
        assert all(len(values) > 1 for values in durations.values())
        assert max(durations["bar"]) < min(durations["grill"])


def test_price_rise_and_peak_sellout_match_real_records_and_catalog(history):
    engine, report = history
    with Session(engine) as session:
        cost = recipe_cost(session, R, history_id("recipe")).batch_cost
        change = session.scalar(
            select(db.IngredientCostChange).where(
                db.IngredientCostChange.ingredient_id == history_id("chicken")
            )
        )
        assert change.old_unit_cost == Decimal("0.020000")
        assert change.new_unit_cost == Decimal("0.028000")
        assert cost == Decimal("7.20")
        assert (20 - cost) / 20 * 100 == 64 < 70 < 74
        off = session.get(db.MenuItemUnavailability, history_id("sold-out"))
        assert off.ended_at - off.started_at == timedelta(hours=2)
        during = session.scalar(
            select(func.count())
            .select_from(db.OrderItem)
            .join(db.Order, db.Order.id == db.OrderItem.order_id)
            .where(
                db.OrderItem.menu_item_id == history_id("bowl"),
                db.Order.created_at >= off.started_at,
                db.Order.created_at < off.ended_at,
            )
        )
        assert during == 0
        result = metrics.run(
            session,
            R,
            SoldOutTimeQuery(metric="sold_out_time", period=Period(start_date=SPEC.sold_out_day)),
        )
        row = next(row for row in result.rows if row.key == str(history_id("bowl")))
        assert any(
            measure.name == "hours_sold_out" and Decimal(measure.value) == 2
            for measure in row.measures
        )
        assert report["planted_events"]["ingredient_price_rise"]["margin_after_percent"] == "64"


def test_rerun_and_existing_seed_setup_preserve_rehearsal(history):
    engine, first = history
    before = snapshot(engine)
    second = generate(engine, seed=42, end=END)
    assert not second["created"] and second["sha256"] == first["sha256"]
    assert snapshot(engine) == before
    setup(engine, "another-synthetic-password")
    with Session(engine) as session, session.begin():
        seed(session)
    assert snapshot(engine) == before


def test_same_seed_on_fresh_data_has_same_fingerprint_despite_sequence_ids(history):
    engine, first = history
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE restaurants, staff_users, staff_login_limits CASCADE"))
    second = generate(engine, seed=42, end=END, password=PASSWORD)
    assert first["sha256"] == second["sha256"]
    assert first["counts"] == second["counts"]


def test_different_seed_retains_scenarios_with_different_facts(history):
    engine, first = history
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE restaurants, staff_users, staff_login_limits CASCADE"))
    second = generate(engine, seed=73, end=END, password=PASSWORD)
    assert second["sha256"] != first["sha256"]
    assert second["planted_events"] == first["planted_events"]
    assert second["counts"]["days"] == 90


def test_changed_parameters_or_history_are_refused_without_writes(history):
    engine, _ = history
    before = snapshot(engine)
    for args in [{"seed": 73, "end": END}, {"seed": 42, "end": END - timedelta(days=1)}]:
        with pytest.raises(ValueError, match="parameters differ"):
            generate(engine, **args)
        assert snapshot(engine) == before
    with Session(engine) as session, session.begin():
        pay = session.scalar(select(db.Payment).limit(1))
        pay.tendered += 1
    altered = snapshot(engine)
    with pytest.raises(ValueError, match="history changed"):
        generate(engine, seed=42, end=END)
    assert snapshot(engine) == altered


def test_unrelated_tenant_refused_before_cli_migration(history, monkeypatch):
    engine, _ = history
    with Session(engine) as session, session.begin():
        session.add(db.Restaurant(id=history_id("unrelated"), name="Unrelated synthetic tenant"))
    before = snapshot(engine)
    monkeypatch.setattr(demo_history, "get_engine", lambda: engine)
    monkeypatch.setattr(
        demo_history.command, "upgrade", lambda *_: pytest.fail("Must refuse before migration")
    )
    assert demo_history.main(["--migrate"]) == 2
    assert snapshot(engine) == before


def test_failed_history_transaction_rolls_back_all_new_history(empty_history, monkeypatch):
    setup(empty_history, PASSWORD)
    before = snapshot(empty_history)

    def broken(*_):
        raise RuntimeError("deliberate failure")

    monkeypatch.setattr(demo_history, "_facts", broken)
    with pytest.raises(RuntimeError, match="deliberate"):
        generate(empty_history, end=END)
    assert snapshot(empty_history) == before


def test_history_can_follow_the_original_seed_without_overwriting_it(empty_history):
    with Session(empty_history) as session, session.begin():
        seed(session)
    with Session(empty_history) as session:
        sample = session.get(db.Order, seed_id("order:sample-1"))
        original = (sample.id, sample.created_at, sample.display_number)
    report = generate(empty_history, seed=42, end=END, password=PASSWORD)
    assert report["counts"]["days"] == 90
    with Session(empty_history) as session:
        sample = session.get(db.Order, seed_id("order:sample-1"))
        assert (sample.id, sample.created_at, sample.display_number) == original
    assert not setup(empty_history, "another-synthetic-password")["created"]


def test_userless_seed_with_operational_records_is_refused(empty_history):
    with Session(empty_history) as session, session.begin():
        seed(session)
        session.add(db.StaffAudit(restaurant_id=R, action="unrecognized", outcome="allowed"))
    before = snapshot(empty_history)
    with pytest.raises(ValueError, match="recognized"):
        generate(empty_history, end=END, password=PASSWORD)
    assert snapshot(empty_history) == before


def test_future_cli_date_is_refused_before_migration_or_password(empty_history, monkeypatch):
    before = snapshot(empty_history)
    monkeypatch.setattr(demo_history, "get_engine", lambda: empty_history)
    monkeypatch.setattr(demo_history.command, "upgrade", lambda *_: pytest.fail("No migration"))
    monkeypatch.setattr(demo_history.getpass, "getpass", lambda *_: pytest.fail("No prompt"))
    assert demo_history.main(["--migrate", "--end-date", "9999-12-31"]) == 2
    assert snapshot(empty_history) == before


def test_authenticated_evidence_pages_reproduce_the_seeded_sales(history, monkeypatch):
    engine, _ = history
    monkeypatch.setenv("STAFF_ALLOWED_ORIGINS", "http://testserver")

    def sessions():
        with Session(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_session] = sessions
    app.dependency_overrides[get_engine] = lambda: engine
    body = {
        "metric": "sales_summary",
        "period": {"start_date": str(SPEC.giveaway_start), "end_date": str(END)},
    }
    base = f"/api/v1/restaurants/{R}/insights"
    try:
        with TestClient(app, headers={"Origin": "http://testserver"}) as client:
            assert client.post(base + "/evidence", json=body).status_code == 401
            login = client.post(
                "/api/v1/staff/session", json={"login": "demo.owner", "password": PASSWORD}
            )
            assert login.status_code == 200, login.text
            client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
            result = client.post(base + "/metrics/query", json=body)
            assert result.status_code == 200, result.text
            net = Decimal(
                next(
                    m["value"]
                    for row in result.json()["rows"]
                    for m in row["measures"]
                    if m["name"] == "net_sales"
                )
            )
            records, offset = [], 0
            while True:
                response = client.post(base + f"/evidence?limit=100&offset={offset}", json=body)
                assert response.status_code == 200, response.text
                page = response.json()
                records.extend(page["records"])
                if page["next_offset"] is None:
                    break
                offset = page["next_offset"]
            assert len(records) == len({r["id"] for r in records}) == page["record_count"] > 100
            assert sum(Decimal(r["values"]["net_sales"]) for r in records) == net
            foreign = f"/api/v1/restaurants/{history_id('unrelated')}/insights/evidence"
            assert client.post(foreign, json=body).status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_concurrent_loads_do_not_duplicate_history(empty_history):
    setup(empty_history, PASSWORD)
    with ThreadPoolExecutor(max_workers=2) as executor:
        reports = list(executor.map(lambda _: generate(empty_history, seed=42, end=END), range(2)))
    assert sorted(report["created"] for report in reports) == [False, True]
    assert reports[0]["sha256"] == reports[1]["sha256"]


def test_catalog_and_baseline_consume_the_history(history):
    engine, _ = history
    with Session(engine) as session:
        target = END - timedelta(days=6)  # first planted giveaway day; training days are unplanted

        def read(day):
            return metrics.run(
                session,
                R,
                SalesBreakdownQuery(
                    metric="sales_breakdown", by="hour", period=Period(start_date=day)
                ),
            )

        check = detect_hourly_sales(
            read(target),
            [read(target - timedelta(weeks=n)) for n in range(8, 0, -1)],
            today=END + timedelta(days=1),
            currency=Currency.USD,
            limit=24,
        )
        assert check.complete and check.candidates
        assert any(candidate.difference < 0 for candidate in check.candidates)
        result = metrics.run(
            session, R, SalesSummaryQuery(metric="sales_summary", period=Period(start_date=target))
        )
        measures = {
            m.name: Decimal(m.value) for row in result.rows for m in row.measures if m.unit == "USD"
        }
        assert measures["gross_sales"] - measures["discounts"] == measures["net_sales"]
        # Report is clearly labelled synthetic and is not an official model evaluation.
        manifest = session.get(db.StaffAudit, demo_history.MANIFEST)
        assert json.loads(manifest.detail)["synthetic"] is True


def test_fresh_setup_cost_rises_are_outside_archive_and_receipt_accounts_for_all(history):
    engine, report = history
    assert {row["rise_percent"] for row in report["setup_price_rises"]} == {"20", "2"}
    assert all(not row["in_period"] for row in report["setup_price_rises"])
    with Session(engine) as session:
        changes = list(
            session.scalars(
                select(db.IngredientCostChange).where(
                    db.IngredientCostChange.changed_at
                    >= demo_history.local(session, SPEC.start, 4),
                    db.IngredientCostChange.changed_at
                    < demo_history.local(session, END + timedelta(days=1), 4),
                )
            )
        )
        assert len(changes) == 1 and changes[0].ingredient_id == history_id("chicken")


def test_existing_setup_rises_inside_archive_are_explicit_ground_truth(empty_history):
    setup(empty_history, PASSWORD)
    with Session(empty_history) as session, session.begin():
        for change in session.scalars(select(db.IngredientCostChange)):
            change.changed_at = demo_history.local(session, END, 12)
    report = generate(empty_history, end=END)
    assert len(report["setup_price_rises"]) == 2
    assert all(row["in_period"] for row in report["setup_price_rises"])
    assert not generate(empty_history, end=END)["created"]


def test_overlapping_cost_changes_are_refused_without_writes(empty_history):
    setup(empty_history, PASSWORD)
    with Session(empty_history) as session, session.begin():
        changed = change_ingredient_cost(session, R, demo_id("chicken"), Decimal("0.019"))
        changed.change.changed_at = demo_history.local(session, END, 13)
    before = snapshot(empty_history)
    with pytest.raises(ValueError, match="overlaps existing ingredient cost"):
        generate(empty_history, end=END)
    assert snapshot(empty_history) == before


def test_earlier_plain_seed_overlap_is_refused_before_setup_and_preserves_entire_database(
    empty_history,
):
    with Session(empty_history) as session, session.begin():
        seed(session)
        order = session.get(db.Order, seed_id("order:sample-1"))
        order.business_date = END - timedelta(days=1)
        order.created_at = demo_history.local(session, order.business_date, 12)
    before = snapshot(empty_history)
    with pytest.raises(ValueError, match="overlaps existing records"):
        generate(empty_history, end=END, password=PASSWORD)
    assert snapshot(empty_history) == before
    with Session(empty_history) as session:
        assert session.scalar(select(func.count()).select_from(db.StaffUser)) == 0


def test_failure_rolls_back_initial_setup_too(empty_history, monkeypatch):
    before = snapshot(empty_history)

    def broken(*_):
        raise RuntimeError("deliberate initial failure")

    monkeypatch.setattr(demo_history, "_facts", broken)
    with pytest.raises(RuntimeError, match="deliberate initial"):
        generate(empty_history, end=END, password=PASSWORD)
    assert snapshot(empty_history) == before


def test_live_catalog_edits_do_not_invalidate_archived_history(history):
    engine, first = history
    with Session(engine) as session, session.begin():
        at = demo_history.local(session, END + timedelta(days=1), 12)
        bowl = session.get(db.MenuItem, history_id("bowl"))
        bowl.is_available = False
        bowl.updated_at = at
        original = session.get(db.MenuItemPrice, history_id("bowl-price"))
        original.valid_to = at
        session.add(
            db.MenuItemPrice(
                restaurant_id=R,
                menu_item_id=bowl.id,
                amount=Decimal("22"),
                currency="USD",
                valid_from=at,
                created_at=at,
            )
        )
        changed = change_ingredient_cost(session, R, history_id("chicken"), Decimal("0.03"))
        changed.change.changed_at = at
    before = snapshot(engine)
    rerun = generate(engine, end=END)
    assert not rerun["created"] and rerun["sha256"] == first["sha256"]
    assert snapshot(engine) == before


def test_older_seed_rate_is_split_without_ambiguous_lookups(empty_history):
    with Session(empty_history) as session, session.begin():
        seed(session)
        sample = session.get(db.Order, seed_id("order:sample-1"))
        sample.business_date = SPEC.start - timedelta(days=10)
        sample.created_at = demo_history.local(session, sample.business_date, 12)
        rate = session.get(db.ExchangeRate, seed_id("exchange-rate:initial"))
        rate.valid_from = demo_history.local(session, sample.business_date, 4)
        original_rate = rate.lbp_per_usd
    report = generate(empty_history, end=END, password=PASSWORD)
    with Session(empty_history) as session:
        rates = list(session.scalars(select(db.ExchangeRate)))
        for day in [SPEC.start - timedelta(days=1), SPEC.start, END, END + timedelta(days=1)]:
            at = demo_history.local(session, day, 12)
            matches = [
                r for r in rates if r.valid_from <= at and (r.valid_to is None or r.valid_to > at)
            ]
            assert len(matches) == 1
            assert matches[0].lbp_per_usd == (
                demo_history.RATE if SPEC.start <= day <= END else original_rate
            )
        assert next(r for r in rates if r.valid_to is None).lbp_per_usd == original_rate
        assert all(
            p.exchange_rate == demo_history.RATE
            for p in session.scalars(select(db.Payment).where(db.Payment.currency == "LBP"))
        )
    assert generate(empty_history, end=END)["sha256"] == report["sha256"]


def test_discount_half_cent_uses_the_app_half_up_rule(empty_history, monkeypatch):
    fact = next(SPEC.orders())
    fact.update(lines=[("hummus", 1)], discount_percent=10, currency="USD")
    monkeypatch.setattr(History, "orders", lambda self: iter([fact]))
    monkeypatch.setitem(
        demo_history.MENU, "hummus", replace(demo_history.MENU["hummus"], price="0.05")
    )
    generate(empty_history, end=END, password=PASSWORD)
    with Session(empty_history) as session:
        discount = session.scalar(select(db.OrderDiscount))
        payment = session.scalar(select(db.Payment))
        assert discount.amount == Decimal("0.01")
        assert payment.applied == Decimal("0.04")
        assert bills.get_bill(session, R, payment.order_id).balance.amount == 0
