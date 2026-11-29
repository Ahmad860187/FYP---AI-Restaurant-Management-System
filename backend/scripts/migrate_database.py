"""Upgrade as the database owner and grant the separate HTTP process its privileges."""

import os
from pathlib import Path

from alembic.config import Config
from psycopg import sql
from sqlalchemy import Connection, create_engine, text

from alembic import command
from app.db import get_database_url

BACKEND = Path(__file__).resolve().parents[1]
RUNTIME_ROLE = "restaurant_runtime"


def grant_runtime_access(connection: Connection, password: str) -> None:
    role = connection.execute(
        text("SELECT oid FROM pg_roles WHERE rolname = :name"), {"name": RUNTIME_ROLE}
    ).scalar_one_or_none()
    if role is not None and connection.scalar(
        text("SELECT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = :oid)"), {"oid": role}
    ):
        raise RuntimeError("The restaurant runtime login must have no inherited roles.")
    if connection.scalar(text("SELECT current_user")) == RUNTIME_ROLE:
        raise RuntimeError("Use the database owner login for migrations.")

    with connection.connection.driver_connection.cursor() as cursor:
        cursor.execute(
            sql.SQL(
                "{} ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                "NOREPLICATION NOBYPASSRLS PASSWORD {}"
            ).format(
                sql.SQL("CREATE" if role is None else "ALTER"),
                sql.Identifier(RUNTIME_ROLE),
                sql.Literal(password),
            )
        )
    connection.execute(text("GRANT USAGE ON SCHEMA public TO restaurant_runtime"))
    connection.execute(text("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO restaurant_runtime"))
    connection.execute(
        text("""
        GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public
        TO restaurant_runtime
    """)
    )
    connection.execute(
        text("""
        REVOKE ALL ON staff_sensitive_events, staff_access_events, alembic_version
        FROM PUBLIC, restaurant_runtime
    """)
    )
    connection.execute(text("GRANT SELECT ON staff_sensitive_events TO restaurant_runtime"))
    connection.execute(text("GRANT SELECT, INSERT ON staff_access_events TO restaurant_runtime"))


def main() -> None:
    engine = create_engine(get_database_url())
    try:
        password = os.environ.get("APP_DB_PASSWORD")
        if not password or password == engine.url.password:
            raise RuntimeError("Set APP_DB_PASSWORD to a separate runtime database password.")
        if engine.url.username == RUNTIME_ROLE:
            raise RuntimeError("Use the database owner login for migrations.")
        config = Config(str(BACKEND / "alembic.ini"))
        config.set_main_option("script_location", str(BACKEND / "alembic"))
        command.upgrade(config, "head")
        with engine.begin() as connection:
            grant_runtime_access(connection, password)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
