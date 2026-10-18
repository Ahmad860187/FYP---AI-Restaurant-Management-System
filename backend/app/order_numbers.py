"""Staff-facing order numbers (``orders.display_number``), per the API contract.

Numbers restart at 1 each business day per restaurant. The business day rolls
over at 04:00 in the restaurant's timezone (``restaurants.timezone``), so a late
service keeps its numbering. PostgreSQL does the timezone arithmetic, so no
Python timezone database is needed.

Call ``allocate_display_number`` inside the transaction that inserts the order:
the counter row is locked until commit, concurrent orders get distinct numbers,
and a rolled-back order releases its number.
"""

import uuid
from datetime import date, datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import BUSINESS_DAY_ROLLOVER_HOURS

_ALLOCATE = text(
    f"""
    INSERT INTO order_number_counters (restaurant_id, business_date, last_number)
    SELECT r.id,
           ((CAST(:at AS timestamptz) AT TIME ZONE r.timezone)
            - interval '{BUSINESS_DAY_ROLLOVER_HOURS} hours')::date,
           1
    FROM restaurants AS r
    WHERE r.id = :restaurant_id
    ON CONFLICT (restaurant_id, business_date)
    DO UPDATE SET last_number = order_number_counters.last_number + 1
    RETURNING business_date, last_number
    """
)


class RestaurantNotFoundError(LookupError):
    pass


def allocate_display_number(
    session: Session, restaurant_id: uuid.UUID, at: datetime | None = None
) -> tuple[date, int]:
    """Return ``(business_date, display_number)`` for a new order placed at ``at``.

    ``at`` defaults to the database's ``now()``; pass an aware datetime in tests.
    """

    if at is not None and at.tzinfo is None:
        raise ValueError("at must be timezone-aware")
    row = session.execute(
        _ALLOCATE,
        {"restaurant_id": restaurant_id, "at": at if at is not None else _db_now(session)},
    ).one_or_none()
    if row is None:
        raise RestaurantNotFoundError(restaurant_id)
    return row.business_date, row.last_number


def _db_now(session: Session) -> datetime:
    return session.execute(text("SELECT now()")).scalar_one()
