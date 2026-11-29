"""Record staff punches and summarize exact overlaps with a payroll period."""

import json
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import models as db
from app import scheduling
from app.errors import ApiError
from app.schemas import time_clock as s
from app.staff_auth import Access

SECOND = timedelta(seconds=1)


def _latest(session: Session, access: Access) -> db.StaffClockEntry | None:
    entry = db.StaffClockEntry
    return session.scalar(
        select(entry)
        .where(
            entry.restaurant_id == access.member.restaurant_id, entry.member_id == access.member.id
        )
        .order_by(entry.version.desc())
        .limit(1)
    )


def _view(entry: db.StaffClockEntry | None) -> s.ClockView:
    if entry is None:
        return s.ClockView(version=0, clocked_in=False, starts_at=None, ends_at=None)
    return s.ClockView(
        version=entry.version,
        clocked_in=entry.ends_at is None,
        starts_at=entry.starts_at.astimezone(UTC),
        ends_at=entry.ends_at.astimezone(UTC) if entry.ends_at is not None else None,
    )


def read(session: Session, access: Access) -> s.ClockView:
    return _view(_latest(session, access))


def punch(session: Session, access: Access, change: s.ClockChange) -> s.ClockView:
    # require() holds the restaurant write lock until the punch commits.
    entry = _latest(session, access)
    before = _view(entry)
    if change.version != before.version:
        if change.version + 1 == before.version and change.clocked_in == before.clocked_in:
            return before  # Retry of the previous change after a lost response.
        raise ApiError(409, "clock_changed", "Clock status changed. Refresh and try again.")
    if change.clocked_in == before.clocked_in:
        return before
    now = datetime.now(UTC)
    if change.clocked_in:
        entry = db.StaffClockEntry(
            restaurant_id=access.member.restaurant_id,
            member_id=access.member.id,
            version=before.version + 1,
            starts_at=max(now, before.ends_at) if before.ends_at else now,
        )
        session.add(entry)
    else:
        assert entry is not None
        entry.ends_at = max(now, entry.starts_at)
        entry.version += 1
    after = _view(entry)
    session.add(
        db.StaffAudit(
            restaurant_id=access.member.restaurant_id,
            actor_id=access.user_id,
            action="staff.time_clock.update",
            outcome="allowed",
            target=str(access.member.id),
            detail=json.dumps(
                {"before": before.model_dump(mode="json"), "after": after.model_dump(mode="json")}
            ),
        )
    )
    session.commit()
    return after


def _clip(
    starts_at: datetime, ends_at: datetime, period_start: datetime, period_end: datetime
) -> timedelta:
    return max(timedelta(), min(ends_at, period_end) - max(starts_at, period_start))


def payroll(session: Session, access: Access, start: date, end: date) -> s.PayrollReport:
    if end < start:
        raise ApiError(
            422, "invalid_payroll_period", "The end date must be on or after the start date."
        )
    if (end - start).days > 365 or end == date.max:
        raise ApiError(422, "invalid_payroll_period", "Choose a period of at most 366 days.")
    tenant = access.member.restaurant_id
    timezone = session.scalar(select(db.Restaurant.timezone).where(db.Restaurant.id == tenant))
    if timezone is None:
        raise ApiError(404, "restaurant_not_found", "Restaurant was not found.")
    zone = ZoneInfo(timezone)
    try:
        starts_at = datetime.combine(start, time.min, zone).astimezone(UTC)
        ends_at = datetime.combine(end + timedelta(days=1), time.min, zone).astimezone(UTC)
    except OverflowError as exc:
        raise ApiError(422, "invalid_payroll_period", "Choose a supported date range.") from exc
    planned: dict[UUID, timedelta] = defaultdict(timedelta)
    actual: dict[UUID, timedelta] = defaultdict(timedelta)
    open_punches: set[UUID] = set()
    shift, entry = db.StaffShift, db.StaffClockEntry
    for row in session.scalars(
        select(shift).where(
            shift.restaurant_id == tenant, shift.starts_at < ends_at, shift.ends_at > starts_at
        )
    ):
        planned[row.member_id] += _clip(row.starts_at, row.ends_at, starts_at, ends_at)
    for row in session.scalars(
        select(entry).where(
            entry.restaurant_id == tenant,
            entry.starts_at < ends_at,
            or_(entry.ends_at.is_(None), entry.ends_at > starts_at),
        )
    ):
        if row.ends_at is None:
            open_punches.add(row.member_id)
        else:
            actual[row.member_id] += _clip(row.starts_at, row.ends_at, starts_at, ends_at)

    people = [
        person
        for person in scheduling.roster(session, tenant)
        if person.active or person.id in planned or person.id in actual or person.id in open_punches
    ]
    report = s.PayrollReport(
        start_date=start,
        end_date=end,
        timezone=timezone,
        rows=[
            s.PayrollRow(
                login=person.login,
                scheduled_seconds=planned[person.id] // SECOND,
                actual_seconds=actual[person.id] // SECOND,
                open_punch=person.id in open_punches,
            )
            for person in people
        ],
    )
    session.add(
        db.StaffAudit(
            restaurant_id=tenant,
            actor_id=access.user_id,
            action="staff.payroll.read",
            outcome="allowed",
            target=f"{start.isoformat()}..{end.isoformat()}",
            detail=json.dumps({"members": [str(person.id) for person in people]}),
        )
    )
    session.commit()
    return report
