"""Failure-only, serialized PostgreSQL counters; no untrusted proxy/IP bucket."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import StaffLoginLimit
from app.staff_auth import digest


def failure_counter(session: Session, key: str, limit: int) -> StaffLoginLimit:
    """Lock one counter through verification, preventing parallel guesses bypassing it.

    The caller commits failures and deletes the counter on success. Successful
    attempts never accumulate. Deliberately per account: a proxy host is not a
    trustworthy client identity. A targeted account may still be refused for the
    bounded window; no claim of account-lockout DoS prevention is made.
    """
    now = datetime.now(UTC)
    hashed = digest(key)
    session.execute(
        insert(StaffLoginLimit)
        .values(key=hashed, attempts=0, reset_at=now + timedelta(minutes=15))
        .on_conflict_do_nothing(index_elements=[StaffLoginLimit.key])
    )
    counter = session.scalar(
        select(StaffLoginLimit).where(StaffLoginLimit.key == hashed).with_for_update()
    )
    if counter.reset_at <= now:
        counter.attempts = 0
        counter.reset_at = now + timedelta(minutes=15)
    if counter.attempts >= limit:
        session.rollback()
        raise ApiError(429, "login_throttled", "Too many failed attempts. Try later.")
    return counter
