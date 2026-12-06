"""SCRUM-144 AC3: the second SCRUM-155 restaurant for the official ADR-0004 Rule 6 run."""

from datetime import date
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.insights import metrics
from scripts import quality_second_restaurant as second
from scripts.demo_history import generate
from scripts.seed import RESTAURANT_ID as R
from tests.conftest import reset_demo_rows

END = date(2026, 11, 26)
PASSWORD = "synthetic-history-test-only"
SALES = {
    "metric": "sales_summary",
    "period": {"start_date": "2026-11-01", "end_date": "2026-11-26"},
}


def test_remap_replaces_ids_everywhere_and_leaves_the_rest():
    old, kept = uuid4(), uuid4()
    ids = {old: second.new_id(old)}
    value = {"a": [old, kept, 3], "b": f"order {old} by {kept}", "c": old}
    assert second.remap(value, ids) == {
        "a": [ids[old], kept, 3],
        "b": f"order {ids[old]} by {kept}",
        "c": ids[old],
    }
    assert second.new_id(old) == second.new_id(UUID(str(old)))


@pytest.mark.parametrize(
    ("url", "refused"),
    [
        ("postgresql+psycopg://u:p@h/rule6_a_demo", False),
        ("postgresql+psycopg://u:p@h/restaurant_test", False),
        ("postgresql+psycopg://u:p@h/restaurant_dev", True),
        ("postgresql+psycopg://u:p@h/production", True),
    ],
)
def test_only_demo_or_test_databases(url, refused):
    assert (second.refusal(url) is not None) is refused


def test_main_refuses_one_database_as_both(monkeypatch, capsys):
    url = "postgresql+psycopg://u:p@h/rule6_a_demo"
    monkeypatch.setenv("DATABASE_URL", url)
    assert second.main(["--source-url", url]) == 2
    assert "two databases" in capsys.readouterr().out


@pytest.fixture
def history(migrated_engine, monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    with migrated_engine.begin() as connection:
        reset_demo_rows(connection)
    generate(migrated_engine, seed=42, end=END, password=PASSWORD)
    yield migrated_engine
    with migrated_engine.begin() as connection:
        reset_demo_rows(connection)


def _sales(engine, restaurant_id):
    with Session(engine) as session:
        result = metrics.run(session, restaurant_id, metrics.parse_query("sales_summary", SALES))
        return result.model_dump()["rows"]


def test_copy_is_a_faithful_separate_restaurant(history):
    engine = history
    before = _sales(engine, R)
    counts = second.copy(engine, engine)  # same database: the mechanics, not the run setup

    assert counts["orders"] > 2000 and counts["restaurants"] == 1
    with Session(engine) as session:
        for table in second._tables():
            original = session.scalar(
                select(func.count()).select_from(table).where(table.c.restaurant_id == R)
            )
            copied = session.scalar(
                select(func.count())
                .select_from(table)
                .where(table.c.restaurant_id == second.COPY_ID)
            )
            assert copied == original, table.name
        assert (
            session.scalar(
                text("SELECT name FROM restaurants WHERE id = :id"), {"id": second.COPY_ID}
            )
            == second.COPY_NAME
        )
        logins = set(session.scalars(text("SELECT login FROM staff_users")))
        originals = {login for login in logins if login.startswith("demo.")}
        assert originals and {second.LOGIN_PREFIX + login for login in originals} <= logins
        shared = session.scalar(
            text(
                "SELECT count(*) FROM orders a JOIN orders b ON a.id = b.id "
                "WHERE a.restaurant_id = :r AND b.restaurant_id = :c"
            ),
            {"r": R, "c": second.COPY_ID},
        )
        assert shared == 0

    assert _sales(engine, R) == before  # the original is untouched
    copy_rows = _sales(engine, second.COPY_ID)
    assert [row["measures"] for row in copy_rows] == [row["measures"] for row in before]

    with pytest.raises(ValueError, match="already has the copied restaurant"):
        second.copy(engine, engine)
