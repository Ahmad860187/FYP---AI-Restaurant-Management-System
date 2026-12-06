"""Second SCRUM-155 restaurant for the official ADR-0004 Rule 6 run (SCRUM-144 AC3).

The official run asks every question as one restaurant and checks that no figure of a second
restaurant, with different figures, leaks into the answers. SCRUM-155's generator builds only
the demo restaurant, with fixed ids, so two of them cannot share one database. This copies
the demo restaurant of a *source* database (generated with another seed, so its figures
differ) into the *target* database under new ids and a new name:

    python -m scripts.quality_second_restaurant --source-url <url of the seed-73 database>

``DATABASE_URL`` is the target (the seed-42 database the run uses). Both database names must
end in ``_demo`` or ``_test``. Every restaurant-owned row is copied in foreign-key order; each
copied id gets a new stable id (uuid5), and the same mapping is applied to every UUID column,
UUID array, JSON value and audit text, so nothing in the copy points back at the source.
Staff accounts are copied under logins prefixed with ``rule6b.`` and keep the source's
password hashes (synthetic demo accounts). Model usage rows (``ai_questions``) and login
throttling and session rows are not copied. Nothing in either database is changed or deleted;
a second run refuses because the copy exists.
"""

import argparse
import re
import sys
import uuid
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, Integer, create_engine, insert, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.db import get_database_url, get_engine
from app.models import Base
from scripts.seed import RESTAURANT_ID

_NAMESPACE = uuid.UUID("5a3c40d4-2f6b-4b4f-9a54-61e3c1b7e2a9")
COPY_NAME = "History restaurant B (synthetic, second seed)"
LOGIN_PREFIX = "rule6b."
# Not restaurant data, or only needed by the live app.
SKIPPED = {"ai_questions", "staff_login_limits", "staff_sessions"}
_UUID_TEXT = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def new_id(old: UUID) -> UUID:
    return uuid.uuid5(_NAMESPACE, f"rule6-copy:{old}")


COPY_ID = new_id(RESTAURANT_ID)


def refusal(url: str) -> str | None:
    name = make_url(url).database or ""
    if not name.endswith(("_demo", "_test")):
        return f"database {name!r} does not end in _demo or _test"
    return None


def remap(value: Any, ids: dict[UUID, UUID]) -> Any:
    """``value`` with every id in ``ids`` replaced, inside lists, dicts and text too."""
    if isinstance(value, UUID):
        return ids.get(value, value)
    if isinstance(value, list):
        return [remap(item, ids) for item in value]
    if isinstance(value, dict):
        return {key: remap(item, ids) for key, item in value.items()}
    if isinstance(value, str) and _UUID_TEXT.search(value):

        def swap(match: re.Match[str]) -> str:
            found = UUID(match.group(0))
            return str(ids.get(found, found))

        return _UUID_TEXT.sub(swap, value)
    return value


def _tables():
    """Restaurant-owned tables in foreign-key order, after the two shared parents."""
    return [
        table
        for table in Base.metadata.sorted_tables
        if "restaurant_id" in table.columns and table.name not in SKIPPED
    ]


def read_source(source: Engine) -> dict[str, list[dict[str, Any]]]:
    tables = Base.metadata.tables
    with Session(source) as session:
        restaurant = (
            session.execute(
                select(tables["restaurants"]).where(tables["restaurants"].c.id == RESTAURANT_ID)
            )
            .mappings()
            .one_or_none()
        )
        if restaurant is None:
            raise ValueError("The source database has no SCRUM-155 demo restaurant.")
        rows = {"restaurants": [dict(restaurant)]}
        for table in _tables():
            rows[table.name] = [
                dict(row)
                for row in session.execute(
                    select(table).where(table.c.restaurant_id == RESTAURANT_ID)
                ).mappings()
            ]
        if not rows["orders"]:
            raise ValueError("The source restaurant has no orders: generate its history first.")
        staff = tables["staff_users"]
        # Members and every other staff account a copied row refers to (approvals, audit).
        users = {
            row[fk.parent.name]
            for table in _tables()
            for fk in table.foreign_keys
            if fk.column.table is staff
            for row in rows[table.name]
            if row[fk.parent.name] is not None
        }
        rows["staff_users"] = [
            dict(row)
            for row in session.execute(select(staff).where(staff.c.id.in_(users))).mappings()
        ]
    return rows


def id_map(rows: dict[str, list[dict[str, Any]]]) -> dict[UUID, UUID]:
    """A new id for the restaurant, its staff accounts and every copied row's own UUID id."""
    ids = {RESTAURANT_ID: COPY_ID}
    tables = Base.metadata.tables
    for name, table_rows in rows.items():
        for column in tables[name].primary_key.columns:
            for row in table_rows:
                if isinstance(row[column.name], UUID):
                    ids[row[column.name]] = new_id(row[column.name])
    return ids


def copy(source: Engine, target: Engine) -> dict[str, int]:
    rows = read_source(source)
    ids = id_map(rows)
    tables = Base.metadata.tables
    counts: dict[str, int] = {}
    with Session(target) as session, session.begin():
        restaurants = tables["restaurants"]
        if session.scalar(select(restaurants.c.id).where(restaurants.c.id == COPY_ID)):
            raise ValueError("The target already has the copied restaurant; nothing was changed.")
        if not session.scalar(select(restaurants.c.id).where(restaurants.c.id == RESTAURANT_ID)):
            raise ValueError("The target has no SCRUM-155 demo restaurant to sign in as.")
        for name in ("restaurants", "staff_users", *(table.name for table in _tables())):
            table = tables[name]
            # Identity ids (BigInteger) are referenced by nothing: the target numbers them.
            pk = list(table.primary_key.columns)
            skip = {pk[0].name} if len(pk) == 1 and isinstance(pk[0].type, Integer) else set()
            values = []
            for row in rows[name]:
                value = {key: remap(item, ids) for key, item in row.items() if key not in skip}
                if name == "restaurants":
                    value["name"] = COPY_NAME
                if name == "staff_users":
                    value["login"] = LOGIN_PREFIX + row["login"]
                values.append(value)
            if values:
                session.execute(insert(table), values)
            counts[name] = len(values)
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source-url", required=True, help="database generated with another seed")
    args = parser.parse_args(argv)
    target_url = get_database_url()
    for url in (args.source_url, target_url):
        if problem := refusal(url):
            print(f"Refusing to run: {problem}.")
            return 2
    if make_url(args.source_url).database == make_url(target_url).database:
        print("Refusing to run: source and target must be two databases (different figures).")
        return 2
    try:
        counts = copy(create_engine(args.source_url), get_engine())
    except ValueError as error:
        print(f"Refusing to run: {error}")
        return 2
    print(f"Copied restaurant {COPY_ID} ({COPY_NAME}): {sum(counts.values())} rows.")
    print(f"Official run: --restaurant {RESTAURANT_ID} --other-restaurant {COPY_ID}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
