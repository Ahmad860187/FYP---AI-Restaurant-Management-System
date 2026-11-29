"""The daily findings scheduler is isolated from ordinary TestClient tests."""

import asyncio
from unittest.mock import Mock, sentinel

import pytest
from fastapi.testclient import TestClient

from app import main


def test_disabled_scheduler_never_opens_the_configured_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "scheduler-test-configured-database")
    get_engine = Mock(side_effect=AssertionError("The scheduler is disabled"))
    monkeypatch.setattr(main, "get_engine", get_engine)

    with TestClient(main.app) as client:
        assert client.get("/health").status_code == 200

    get_engine.assert_not_called()


def test_scheduler_starts_by_default_and_stops_with_lifespan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DAILY_FINDINGS_SCHEDULER")
    events = []

    async def run_scheduler(engine: object, stop: asyncio.Event) -> None:
        assert engine is sentinel.engine
        events.append("started")
        await stop.wait()
        events.append("stopped")

    monkeypatch.setattr(main, "get_engine", Mock(return_value=sentinel.engine))
    monkeypatch.setattr(main, "run_scheduler", run_scheduler)

    with TestClient(main.app) as client:
        assert client.get("/health").status_code == 200
        assert events == ["started"]

    assert events == ["started", "stopped"]
