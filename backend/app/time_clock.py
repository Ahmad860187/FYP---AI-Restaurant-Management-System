"""Record staff punches and summarize exact overlaps with a payroll period."""

import json
from collections import defaultdict
from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session

from app import models as db
from app import scheduling
from app.errors import ApiError
from app.schemas import time_clock as s
from app.staff_auth import Access

MICROSECOND = timedelta(microseconds=1)
MICROSECONDS_PER_SECOND = 1_000_000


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


def _period(
    session: Session, tenant: UUID, start: date, end: date
) -> tuple[str, datetime, datetime]:
    if end < start:
        raise ApiError(
            422, "invalid_payroll_period", "The end date must be on or after the start date."
        )
    if (end - start).days > 365 or end == date.max:
        raise ApiError(422, "invalid_payroll_period", "Choose a period of at most 366 days.")
    timezone = session.scalar(select(db.Restaurant.timezone).where(db.Restaurant.id == tenant))
    if timezone is None:
        raise ApiError(404, "restaurant_not_found", "Restaurant was not found.")
    zone = ZoneInfo(timezone)
    try:
        starts_at = datetime.combine(start, time.min, zone).astimezone(UTC)
        ends_at = datetime.combine(end + timedelta(days=1), time.min, zone).astimezone(UTC)
    except OverflowError as exc:
        raise ApiError(422, "invalid_payroll_period", "Choose a supported date range.") from exc
    return timezone, starts_at, ends_at


def _sources(
    session: Session,
    tenant: UUID,
    starts_at: datetime,
    ends_at: datetime,
    member_id: UUID | None = None,
) -> Iterator[tuple[UUID, s.PayrollSource]]:
    shift, entry = db.StaffShift, db.StaffClockEntry
    shifts = select(shift).where(
        shift.restaurant_id == tenant, shift.starts_at < ends_at, shift.ends_at > starts_at
    )
    punches = select(entry).where(
        entry.restaurant_id == tenant,
        entry.starts_at < ends_at,
        or_(entry.ends_at.is_(None), entry.ends_at > starts_at),
    )
    if member_id is not None:
        shifts = shifts.where(shift.member_id == member_id)
        punches = punches.where(entry.member_id == member_id)
    queries: tuple[tuple[Literal["shift", "punch"], Select], ...] = (
        ("shift", shifts),
        ("punch", punches),
    )
    for kind, query in queries:
        for row in session.scalars(query):
            original_end = row.ends_at
            counted_from = max(row.starts_at.astimezone(UTC), starts_at) if original_end else None
            counted_until = min(original_end.astimezone(UTC), ends_at) if original_end else None
            duration = (
                max(timedelta(), counted_until - counted_from) // MICROSECOND
                if counted_from is not None and counted_until is not None
                else None
            )
            yield (
                row.member_id,
                s.PayrollSource(
                    id=row.id,
                    kind=kind,
                    starts_at=row.starts_at,
                    ends_at=original_end,
                    counted_from=counted_from,
                    counted_until=counted_until,
                    counted_microseconds=duration,
                ),
            )


def _row(member_id: UUID, login: str, records: list[s.PayrollSource]) -> s.PayrollRow:
    scheduled = sum((r.counted_microseconds or 0) for r in records if r.kind == "shift")
    actual = sum((r.counted_microseconds or 0) for r in records if r.kind == "punch")
    return s.PayrollRow(
        member_id=member_id,
        login=login,
        scheduled_seconds=scheduled // MICROSECONDS_PER_SECOND,
        actual_seconds=actual // MICROSECONDS_PER_SECOND,
        open_punch=any(r.kind == "punch" and r.ends_at is None for r in records),
    )


def _audit_payroll(
    session: Session, access: Access, start: date, end: date, members: list[UUID]
) -> None:
    session.add(
        db.StaffAudit(
            restaurant_id=access.member.restaurant_id,
            actor_id=access.user_id,
            action="staff.payroll.read",
            outcome="allowed",
            target=f"{start.isoformat()}..{end.isoformat()}",
            detail=json.dumps({"members": [str(member) for member in members]}),
        )
    )
    session.commit()


def payroll(session: Session, access: Access, start: date, end: date) -> s.PayrollReport:
    tenant = access.member.restaurant_id
    timezone, starts_at, ends_at = _period(session, tenant, start, end)
    records: dict[UUID, list[s.PayrollSource]] = defaultdict(list)
    for member, source in _sources(session, tenant, starts_at, ends_at):
        records[member].append(source)
    rows = [
        _row(person.id, person.login, records.get(person.id, []))
        for person in scheduling.roster(session, tenant)
        if person.active or person.id in records
    ]
    _audit_payroll(session, access, start, end, [row.member_id for row in rows])
    return s.PayrollReport(start_date=start, end_date=end, timezone=timezone, rows=rows)


def payroll_evidence(
    session: Session,
    access: Access,
    member_id: UUID,
    start: date,
    end: date,
    offset: int,
    limit: int,
) -> s.PayrollEvidence:
    tenant = access.member.restaurant_id
    timezone, starts_at, ends_at = _period(session, tenant, start, end)
    person = next((p for p in scheduling.roster(session, tenant) if p.id == member_id), None)
    if person is None:
        raise ApiError(404, "staff_member_not_found", "Staff member was not found.")
    records = [
        record for _, record in _sources(session, tenant, starts_at, ends_at, member_id=member_id)
    ]
    if not records and not person.active:
        raise ApiError(404, "staff_member_not_found", "Staff member was not found in this report.")
    records.sort(key=lambda record: (record.starts_at, record.kind, record.id))
    _audit_payroll(session, access, start, end, [member_id])
    return s.PayrollEvidence(
        start_date=start,
        end_date=end,
        timezone=timezone,
        row=_row(person.id, person.login, records),
        record_count=len(records),
        next_offset=offset + limit if offset + limit < len(records) else None,
        records=records[offset : offset + limit],
    )
