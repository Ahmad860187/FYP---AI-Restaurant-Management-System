"""AI question limits and the server budget (SCRUM-65 part 2, ADR-0004 Rule 2).

Synthetic restaurants only, against migrated PostgreSQL; nothing here calls a model.
Restaurant A keeps UTC and B keeps UTC+14 (Pacific/Kiritimati, no DST), so their
business dates can be checked without a Python timezone database.
"""

import threading
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, insert, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.ai import usage
from app.ai.config import AiSettings
from app.ai.model import Usage
from app.models import AiQuestion, Restaurant

ZONES = {"UTC": timedelta(0), "Pacific/Kiritimati": timedelta(hours=14)}
# A session waiting for an AI question lock (two-key form: objsubid 2) in this database.
_WAITING_FOR_LOCK = text(
    "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
    " AND classid = CAST(:namespace AS oid) AND objsubid = 2"
    " AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
)


def settings(daily: int = 50, budget: str = "15.00") -> AiSettings:
    return AiSettings(
        enabled=True,
        api_key="test-key-not-real",
        server_budget_usd=Decimal(budget),
        daily_questions=daily,
    )


def business_dates(zone: str) -> set[date]:
    """Today's business date (04:00 rollover) now and a moment later, for boundary safety."""
    local = datetime.now(UTC) + ZONES[zone] - timedelta(hours=4)
    return {local.date(), (local + timedelta(seconds=5)).date()}


@pytest.fixture
def restaurants(migrated_engine):
    """Restaurants A (UTC) and B (UTC+14) with an empty question log; removed afterwards."""
    ids = (uuid4(), uuid4())
    with migrated_engine.begin() as connection:
        connection.execute(delete(AiQuestion))
        for restaurant_id, zone in zip(ids, ZONES, strict=True):
            connection.execute(
                insert(Restaurant).values(
                    id=restaurant_id, name=f"AI usage {zone} (synthetic)", timezone=zone
                )
            )
    yield ids
    with migrated_engine.begin() as connection:
        connection.execute(delete(AiQuestion).where(AiQuestion.restaurant_id.in_(ids)))
        connection.execute(delete(Restaurant).where(Restaurant.id.in_(ids)))


@pytest.fixture
def session(migrated_engine, restaurants):
    with Session(migrated_engine) as session:
        yield session


def add_question(session, restaurant_id, business_date, cost="0", asked_at=None):
    values = {"restaurant_id": restaurant_id, "business_date": business_date}
    values |= {"outcome": "answered", "cost_usd": Decimal(cost)}
    if asked_at is not None:
        values["asked_at"] = asked_at
    session.execute(insert(AiQuestion).values(values))
    session.commit()


def asked_on(session, restaurant_id, business_date) -> int:
    return session.scalar(
        select(func.count())
        .select_from(AiQuestion)
        .where(AiQuestion.restaurant_id == restaurant_id)
        .where(AiQuestion.business_date == business_date)
    )


@pytest.mark.parametrize(
    ("tokens", "expected"),
    [
        ((0, 0), "0.000000"),
        ((7600, 1100), "0.001310"),  # ADR-0004's estimate for one question
        ((4, 0), "0.000000"),  # 0.0000004 rounds down
        ((5, 0), "0.000001"),  # 0.0000005 rounds half up
        ((1, 1), "0.000001"),  # 0.0000001 + 0.0000005
        ((1_000_000, 1_000_000), "0.600000"),
    ],
)
def test_cost_is_exact_to_the_micro_dollar(tokens, expected):
    value = usage.cost(Usage(*tokens))
    assert isinstance(value, Decimal) and str(value) == expected


def test_reserve_records_a_pending_question_on_each_restaurants_business_day(session, restaurants):
    for restaurant_id, zone in zip(restaurants, ZONES, strict=True):
        question_id = usage.reserve(session, restaurant_id, settings())
        assert isinstance(question_id, int) and not session.in_transaction()
        row = session.get(AiQuestion, question_id)
        assert row.restaurant_id == restaurant_id
        assert row.business_date in business_dates(zone)
        assert (row.outcome, row.metric, row.model_calls) == ("pending", None, 0)
        assert (row.input_tokens, row.output_tokens, row.cost_usd) == (0, 0, Decimal("0"))
    with pytest.raises(LookupError):
        usage.reserve(session, uuid4(), settings())
    assert not session.in_transaction()


def test_daily_limit_counts_every_outcome_per_restaurant_and_business_day(session, restaurants):
    a, b = restaurants
    limit = settings(daily=2)
    first = usage.reserve(session, a, limit)
    today = session.get(AiQuestion, first).business_date
    # Yesterday's questions do not count against today.
    add_question(session, a, today - timedelta(days=1))
    add_question(session, a, today - timedelta(days=1))
    # A question that ended unavailable still used a slot.
    usage.finish(session, first, "unavailable", None, 0, Usage())
    assert isinstance(usage.reserve(session, a, limit), int)

    assert usage.reserve(session, a, limit) == "daily_limit"
    assert not session.in_transaction()
    assert asked_on(session, a, today) == 2
    # A's questions on B's business day still do not count against B: only the restaurant
    # filter keeps them out, whatever the time of day.
    b_today = session.scalar(
        text("SELECT ((now() AT TIME ZONE 'Pacific/Kiritimati') - interval '4 hours')::date")
    )
    add_question(session, a, b_today)
    add_question(session, a, b_today)
    assert isinstance(usage.reserve(session, b, limit), int)


def test_budget_is_the_deployments_cost_this_utc_month(session, restaurants):
    a, b = restaurants
    month_start = session.scalar(
        text("SELECT date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'")
    )
    budget = settings(budget="0.010000")
    # Last month's spend is ignored; this month's counts whichever restaurant spent it.
    add_question(session, a, date(2000, 1, 1), "100", month_start - timedelta(microseconds=1))
    add_question(session, a, date(2000, 1, 1), "0.004000")
    add_question(session, b, date(2000, 1, 1), "0.005999")
    question = usage.reserve(session, a, budget)
    assert isinstance(question, int)

    usage.finish(session, question, "answered", "sales_summary", 2, Usage(10, 0))  # 0.000001
    assert usage.reserve(session, a, budget) == "budget"
    assert usage.reserve(session, b, budget) == "budget"
    assert not session.in_transaction()
    assert session.scalar(select(func.count()).select_from(AiQuestion)) == 4


def test_finish_records_outcome_calls_tokens_and_cost_once(session, restaurants):
    question = usage.reserve(session, restaurants[0], settings())
    usage.finish(session, question, "answered", "sales_summary", 2, Usage(7600, 1100))
    assert not session.in_transaction()

    row = session.get(AiQuestion, question)
    assert (row.outcome, row.metric, row.model_calls) == ("answered", "sales_summary", 2)
    assert (row.input_tokens, row.output_tokens, row.cost_usd) == (7600, 1100, Decimal("0.00131"))
    with pytest.raises(LookupError):
        usage.finish(session, question, "unavailable", None, 0, Usage())
    with pytest.raises(LookupError):
        usage.finish(session, -1, "unavailable", None, 0, Usage())
    assert not session.in_transaction()


def test_concurrent_asks_cannot_both_take_the_last_slot(migrated_engine, restaurants):
    a = restaurants[0]
    results = []

    def ask_concurrently():
        with Session(migrated_engine) as other:
            results.append(usage.reserve(other, a, settings(daily=1)))

    with Session(migrated_engine) as holder:
        # Another ask holds the restaurant's lock and is about to take the only slot.
        holder.execute(usage._LOCK, {"restaurant_id": a})
        waiting = threading.Thread(target=ask_concurrently, daemon=True)
        waiting.start()
        # Proof that the other ask is blocked on this restaurant's lock, not merely slow.
        deadline = time.monotonic() + 10
        while not holder.scalar(_WAITING_FOR_LOCK, {"namespace": usage._LOCK_NAMESPACE}):
            assert waiting.is_alive() and time.monotonic() < deadline, (
                "reserve did not wait for the restaurant's lock"
            )
            time.sleep(0.05)
        today = holder.scalar(
            text("SELECT ((now() AT TIME ZONE 'UTC') - interval '4 hours')::date")
        )
        holder.execute(
            insert(AiQuestion).values(restaurant_id=a, business_date=today, outcome="pending")
        )
        holder.commit()
    waiting.join(timeout=10)
    assert results == ["daily_limit"]


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"outcome": "maybe"}, "ck_ai_questions_outcome_known"),
        ({"model_calls": 4}, "ck_ai_questions_model_calls_range"),
        ({"input_tokens": -1}, "ck_ai_questions_input_tokens_not_negative"),
        ({"output_tokens": -1}, "ck_ai_questions_output_tokens_not_negative"),
        ({"cost_usd": Decimal("-0.000001")}, "ck_ai_questions_cost_not_negative"),
        ({"restaurant_id": uuid4()}, "fk_ai_questions_restaurant_id_restaurants"),
    ],
)
def test_question_log_constraints(connection, overrides, constraint):
    restaurant_id = uuid4()
    connection.execute(insert(Restaurant).values(id=restaurant_id, name="Checks (synthetic)"))
    row = {"restaurant_id": restaurant_id, "business_date": date(2030, 1, 1), "outcome": "pending"}
    savepoint = connection.begin_nested()
    with pytest.raises(DBAPIError) as caught:
        connection.execute(insert(AiQuestion).values(row | overrides))
    savepoint.rollback()
    assert caught.value.orig.diag.constraint_name == constraint
