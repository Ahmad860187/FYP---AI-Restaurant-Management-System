"""Shared fixtures for tests that need a real PostgreSQL database.

Set TEST_DATABASE_URL to a database whose name ends in ``_test``; these tests
drop and recreate the whole schema. Without it they are skipped locally and
fail in CI (where ``CI`` is set), so a missing database is never a silent pass.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.engine import make_url

from alembic import command

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def disable_daily_findings_scheduler(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep TestClient lifespans away from the configured application database."""
    monkeypatch.setenv("DAILY_FINDINGS_SCHEDULER", "off")


def _test_database_url() -> str:
    url = os.getenv("TEST_DATABASE_URL", "").strip()
    if not url:
        message = "TEST_DATABASE_URL is not set; see README 'Database' section."
        if os.getenv("CI"):
            pytest.fail(message)
        pytest.skip(message)
    database = make_url(url).database or ""
    if not database.endswith("_test"):
        pytest.fail(f"Refusing to reset '{database}': test database names must end in _test.")
    return url


def _ensure_database_exists(url: str) -> None:
    parsed = make_url(url)
    admin = create_engine(parsed.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            exists = connection.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": parsed.database},
            )
            if not exists:
                connection.execute(text(f'CREATE DATABASE "{parsed.database}"'))
    finally:
        admin.dispose()


def alembic_config(url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.attributes["database_url"] = url
    config.attributes["configure_logger"] = False
    return config


def reset_test_schema(engine: Engine) -> None:
    """Start from an empty synthetic database, including after an irreversible migration."""
    assert (engine.url.database or "").endswith("_test")
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))


@pytest.fixture(scope="session")
def database_url() -> str:
    url = _test_database_url()
    _ensure_database_exists(url)
    return url


@pytest.fixture(scope="session")
def migrated_engine(database_url: str) -> Iterator[Engine]:
    """Engine on a schema built from an empty database by the migrations."""

    config = alembic_config(database_url)
    engine = create_engine(database_url)
    try:
        reset_test_schema(engine)
        command.upgrade(config, "head")
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def connection(migrated_engine: Engine) -> Iterator:
    """Connection inside a transaction that is rolled back after each test."""

    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        yield connection
        transaction.rollback()


def reset_demo_rows(connection: Connection) -> None:
    """Reset only the synthetic test database with the migration protection restored."""
    connection.execute(text("ALTER TABLE staff_sensitive_events DISABLE TRIGGER USER"))
    connection.execute(
        text(
            "TRUNCATE restaurants, staff_users, staff_login_limits, staff_sensitive_events CASCADE"
        )
    )
    connection.execute(text("ALTER TABLE staff_sensitive_events ENABLE TRIGGER USER"))
