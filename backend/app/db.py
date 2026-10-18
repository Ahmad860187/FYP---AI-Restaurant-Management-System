"""Database configuration shared by the application, Alembic and the seed script."""

import os
from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker


class DatabaseNotConfiguredError(RuntimeError):
    """Raised when DATABASE_URL is missing, so failures name the real cause."""


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise DatabaseNotConfiguredError(
            "DATABASE_URL is not set. Copy .env.example to .env or export it, e.g. "
            "postgresql+psycopg://restaurant_app:CHANGE_ME@127.0.0.1:5432/restaurant_dev"
        )
    return url


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    return create_engine(get_database_url(), pool_pre_ping=True)


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed."""

    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def check_connection(engine: Engine | None = None) -> str:
    """Open a connection and return the server version; raises if unreachable."""

    with (engine or get_engine()).connect() as connection:
        return connection.execute(text("SHOW server_version")).scalar_one()
