"""Tenant-scoped weekly schedules using the restaurant's clock."""

import json
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app import models as db
from app.errors import ApiError
from app.schemas import scheduling as s
from app.staff_auth import Access


def monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _restaurant_clock(session: Session, tenant: UUID) -> tuple[ZoneInfo, datetime]:
    timezone, now = session.execute(
        select(db.Restaurant.timezone, func.statement_timestamp()).where(db.Restaurant.id == tenant)
    ).one()
    return ZoneInfo(timezone), now


def to_utc(when: datetime, timezone: ZoneInfo) -> datetime:
    """Reject local wall times that are nonexistent or ambiguous during clock changes."""
    try:
        candidates = {when.replace(tzinfo=timezone, fold=fold).astimezone(UTC) for fold in (0, 1)}
        [instant] = [
            utc for utc in candidates if utc.astimezone(timezone).replace(tzinfo=None) == when
        ]
    except (OverflowError, ValueError) as exc:
        raise ApiError(
            422, "ambiguous_shift_time", "Choose an unambiguous local shift time."
        ) from exc
    return instant


def roster(session: Session, tenant: UUID) -> list[s.ScheduleMember]:
    return [
        s.ScheduleMember(id=member.id, login=user.login, active=member.active and user.active)
        for member, user in session.execute(
            select(db.StaffMember, db.StaffUser)
            .join(db.StaffUser, db.StaffUser.id == db.StaffMember.user_id)
            .where(db.StaffMember.restaurant_id == tenant)
            .order_by(db.StaffUser.login)
        )
    ]


def _record(session: Session, access: Access, action: str, start: date, detail: dict) -> None:
    session.add(
        db.StaffAudit(
            restaurant_id=access.member.restaurant_id,
            actor_id=access.user_id,
            action=action,
            outcome="allowed",
            target=start.isoformat(),
            detail=json.dumps(detail),
        )
    )


def _check_monday(start: date) -> None:
    if start.weekday() != 0:
        raise ApiError(422, "week_must_start_monday", "Use a Monday as the start of the week.")


def view(
    session: Session,
    access: Access,
    week_start: date | None,
    manage: bool,
    preview: bool,
    *,
    record_read: bool = True,
) -> s.ScheduleView:
    tenant = access.member.restaurant_id
    zone, now = _restaurant_clock(session, tenant)
    current = monday(now.astimezone(zone).date())
    unread: list[date] = []
    notice = db.StaffScheduleNotice
    if manage:
        weeks = list(
            session.scalars(
                select(db.StaffWeek.week_start)
                .where(db.StaffWeek.restaurant_id == tenant, db.StaffWeek.week_start >= current)
                .order_by(db.StaffWeek.week_start)
                .limit(8)
            )
        )
    else:
        upcoming = (
            select(notice)
            .where(
                notice.restaurant_id == tenant,
                notice.member_id == access.member.id,
                notice.week_start >= current,
            )
            .order_by(notice.week_start)
        )
        weeks = [row.week_start for row in session.scalars(upcoming.limit(8))]
        unread = [
            row.week_start
            for row in session.scalars(
                upcoming.where(notice.seen_version < notice.version).limit(8)
            )
        ]
    start = week_start or (current if manage else next(iter(unread or weeks), current))
    _check_monday(start)
    own_notice = None if manage else session.get(notice, (tenant, access.member.id, start))
    week = session.get(db.StaffWeek, (tenant, start)) if manage or own_notice else None
    members: list[s.ScheduleMember] = []
    shifts: list[s.ScheduleShift] = []
    if not preview and (manage or own_notice):
        query = select(db.StaffShift).where(
            db.StaffShift.restaurant_id == tenant, db.StaffShift.week_start == start
        )
        if manage:
            members = roster(session, tenant)
        else:
            query = query.where(db.StaffShift.member_id == access.member.id)
        shifts = [
            s.ScheduleShift(
                id=shift.id,
                member_id=shift.member_id,
                starts_at=shift.starts_at.astimezone(zone).replace(tzinfo=None),
                ends_at=shift.ends_at.astimezone(zone).replace(tzinfo=None),
                has_started=shift.starts_at <= now,
            )
            for shift in session.scalars(query.order_by(db.StaffShift.starts_at, db.StaffShift.id))
        ]
    result = s.ScheduleView(
        week_start=start,
        timezone=zone.key,
        version=week.version if week else 0,
        published_at=week.published_at if week else None,
        published_weeks=weeks,
        unread_weeks=unread,
        notice_version=own_notice.version if own_notice else None,
        members=members,
        shifts=shifts,
    )
    if record_read and manage:
        targets = [str(member.id) for member in members if member.id != access.member.id]
        if targets:
            _record(session, access, "staff.schedule.read", start, {"members": targets})
            session.commit()
    return result


def acknowledge(session: Session, access: Access, body: s.ScheduleSeen) -> None:
    notice = db.StaffScheduleNotice
    session.execute(
        update(notice)
        .where(
            notice.restaurant_id == access.member.restaurant_id,
            notice.member_id == access.member.id,
            notice.week_start == body.week_start,
            notice.version == body.version,
            notice.seen_version < body.version,
        )
        .values(seen_version=body.version)
    )
    session.commit()


def _check_overlaps(session: Session, tenant: UUID, start: date, rows: list[db.StaffShift]) -> None:
    by_member: dict[UUID, list[tuple[datetime, datetime]]] = defaultdict(list)
    for shift in rows:
        by_member[shift.member_id].append((shift.starts_at, shift.ends_at))
    if not rows:
        return
    existing = session.scalars(
        select(db.StaffShift).where(
            db.StaffShift.restaurant_id == tenant,
            db.StaffShift.member_id.in_(by_member),
            db.StaffShift.week_start != start,
            db.StaffShift.starts_at < max(shift.ends_at for shift in rows),
            db.StaffShift.ends_at > min(shift.starts_at for shift in rows),
        )
    )
    for shift in existing:
        by_member[shift.member_id].append((shift.starts_at, shift.ends_at))
    for intervals in by_member.values():
        intervals.sort()
        if any(left[1] > right[0] for left, right in zip(intervals, intervals[1:], strict=False)):
            raise ApiError(422, "overlapping_shifts", "An employee has overlapping shifts.")


def _values(shift: db.StaffShift) -> tuple[UUID, datetime, datetime]:
    return shift.member_id, shift.starts_at, shift.ends_at


def _recorded_shift(shift: db.StaffShift) -> dict[str, str]:
    return {
        "id": str(shift.id),
        "member_id": str(shift.member_id),
        "starts_at": shift.starts_at.isoformat(),
        "ends_at": shift.ends_at.isoformat(),
    }


def _proposed_shifts(
    body: s.SchedulePublish,
    tenant: UUID,
    existing: dict[UUID, db.StaffShift],
    active: set[UUID],
    now: datetime,
    zone: ZoneInfo,
) -> dict[UUID, db.StaffShift]:
    start = body.week_start
    explicit_ids = {shift.id for shift in body.shifts if shift.id is not None}
    by_values = {
        _values(shift): shift.id for shift in existing.values() if shift.id not in explicit_ids
    }
    rows: dict[UUID, db.StaffShift] = {}
    for index, shift in enumerate(body.shifts, 1):
        if not 0 <= (shift.starts_at.date() - start).days < 7:
            raise ApiError(422, "shift_outside_week", "Each shift must start during this week.")
        begins, ends = to_utc(shift.starts_at, zone), to_utc(shift.ends_at, zone)
        if not timedelta(0) < ends - begins <= timedelta(days=1):
            raise ApiError(
                422, "invalid_shift_duration", "A shift must last over 0 and up to 24 hours."
            )
        values = (shift.member_id, begins, ends)
        if shift.id and shift.id not in existing:
            raise ApiError(
                422, "invalid_shift_id", "This shift does not belong to the selected week."
            )
        shift_id = shift.id or by_values.get(values) or uuid4()
        if shift_id in rows:
            raise ApiError(422, "duplicate_shift", "Each shift can only appear once.")
        old = existing.get(shift_id)
        if old is None or _values(old) != values:
            if begins <= now or (old is not None and old.starts_at <= now):
                raise ApiError(422, "shift_has_started", "Shifts that have started cannot change.")
            if shift.member_id not in active:
                raise ApiError(
                    422, "inactive_member", f"Choose an active employee for shift {index}."
                )
        rows[shift_id] = db.StaffShift(
            id=shift_id,
            restaurant_id=tenant,
            week_start=start,
            member_id=shift.member_id,
            starts_at=begins,
            ends_at=ends,
        )
    if any(existing[key].starts_at <= now for key in existing.keys() - rows.keys()):
        raise ApiError(422, "shift_has_started", "Shifts that have started cannot be removed.")
    return rows


def _mark_changed(session: Session, tenant: UUID, week: db.StaffWeek, members: set[UUID]) -> None:
    if not members:
        return
    notice = db.StaffScheduleNotice
    prior = {
        row.member_id: row
        for row in session.scalars(
            select(notice).where(
                notice.restaurant_id == tenant,
                notice.week_start == week.week_start,
                notice.member_id.in_(members),
            )
        )
    }
    for member in members:
        if row := prior.get(member):
            row.version = week.version
        else:
            session.add(
                notice(
                    restaurant_id=tenant,
                    member_id=member,
                    week_start=week.week_start,
                    version=week.version,
                )
            )


def publish(session: Session, access: Access, body: s.SchedulePublish) -> s.ScheduleView:
    """The staff mutation guard holds the restaurant lock across neighboring weeks."""
    tenant = access.member.restaurant_id
    start = body.week_start
    _check_monday(start)
    zone, now = _restaurant_clock(session, tenant)
    if start < monday(now.astimezone(zone).date()):
        raise ApiError(422, "schedule_in_past", "Choose the current week or a future week.")
    week = session.get(db.StaffWeek, (tenant, start))
    version = week.version if week else 0
    if body.version != version:
        raise ApiError(409, "stale_schedule", "The schedule changed. Reload before publishing.")
    existing = {
        shift.id: shift
        for shift in session.scalars(
            select(db.StaffShift).where(
                db.StaffShift.restaurant_id == tenant,
                db.StaffShift.week_start == start,
            )
        )
    }
    active = {person.id for person in roster(session, tenant) if person.active}
    rows = _proposed_shifts(body, tenant, existing, active, now, zone)
    _check_overlaps(session, tenant, start, list(rows.values()))
    if week is None:
        week = db.StaffWeek(restaurant_id=tenant, week_start=start)
        session.add(week)
    week.version = version + 1
    week.published_at = now
    session.flush()
    before, after, notified = [], [], set()
    for key in sorted(existing.keys() | rows.keys()):
        old, new = existing.get(key), rows.get(key)
        if old is not None and new is not None and _values(old) == _values(new):
            continue
        if old is not None:
            before.append(_recorded_shift(old))
            notified.add(old.member_id)
        if new is not None:
            after.append(_recorded_shift(new))
            notified.add(new.member_id)
        if old is None:
            session.add(new)
        elif new is None:
            session.delete(old)
        else:
            old.member_id, old.starts_at, old.ends_at = _values(new)
    _mark_changed(session, tenant, week, notified)
    _record(
        session,
        access,
        "staff.schedule.publish",
        start,
        {
            "before": {"version": version, "shifts": before},
            "after": {"version": week.version, "shifts": after},
        },
    )
    session.flush()
    result = view(session, access, start, manage=True, preview=False, record_read=False)
    session.commit()
    return result
