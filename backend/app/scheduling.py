"""Tenant-scoped weekly schedules using the restaurant's clock."""

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import models as db
from app.errors import ApiError
from app.insights import metrics
from app.schemas import scheduling as s
from app.staff_auth import Access


def monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def to_utc(when: datetime, timezone: ZoneInfo) -> datetime:
    """Reject local wall times that are nonexistent or ambiguous during clock changes."""
    try:
        candidates = {
            when.replace(tzinfo=timezone, fold=fold).astimezone(UTC) for fold in (0, 1)
        }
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


def audit_read(session: Session, access: Access, targets: set[UUID], action: str) -> None:
    session.add_all(
        db.StaffSensitiveAudit(
            restaurant_id=access.member.restaurant_id,
            actor_id=access.user_id,
            action=action,
            outcome="allowed",
            target=str(target),
        )
        for target in targets
    )
    session.commit()


def _check_monday(start: date) -> None:
    if start.weekday() != 0:
        raise ApiError(422, "week_must_start_monday", "Use a Monday as the start of the week.")


def view(
    session: Session,
    access: Access,
    week_start: date | None,
    manage: bool,
    preview: bool,
) -> s.ScheduleView:
    tenant = access.member.restaurant_id
    context = metrics._restaurant(session, tenant)
    zone = ZoneInfo(context.timezone)
    current = monday(context.now.astimezone(zone).date())
    weeks = list(
        session.scalars(
            select(db.StaffWeek.week_start)
            .where(db.StaffWeek.restaurant_id == tenant, db.StaffWeek.week_start >= current)
            .order_by(db.StaffWeek.week_start)
            .limit(8)
        )
    )
    start = week_start or (weeks[0] if weeks and not manage else current)
    _check_monday(start)
    week = session.get(db.StaffWeek, (tenant, start))
    members: list[s.ScheduleMember] = []
    shifts: list[s.ScheduleShift] = []
    if not preview:
        query = select(db.StaffShift).where(
            db.StaffShift.restaurant_id == tenant, db.StaffShift.week_start == start
        )
        if manage:
            members = roster(session, tenant)
        else:
            query = query.where(db.StaffShift.member_id == access.member.id)
        shifts = [
            s.ScheduleShift(
                member_id=shift.member_id,
                starts_at=shift.starts_at.astimezone(zone).replace(tzinfo=None),
                ends_at=shift.ends_at.astimezone(zone).replace(tzinfo=None),
            )
            for shift in session.scalars(query.order_by(db.StaffShift.starts_at, db.StaffShift.id))
        ]
    result = s.ScheduleView(
        week_start=start,
        timezone=context.timezone,
        version=week.version if week else 0,
        published_at=week.published_at if week else None,
        published_weeks=weeks,
        members=members,
        shifts=shifts,
    )
    if not preview:
        targets = {member.id for member in members} if manage else {access.member.id}
        audit_read(session, access, targets, "staff.schedule.read")
    return result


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


def publish(session: Session, access: Access, body: s.SchedulePublish) -> s.ScheduleView:
    tenant = access.member.restaurant_id
    start = body.week_start
    _check_monday(start)
    context = metrics._restaurant(session, tenant)
    zone = ZoneInfo(context.timezone)
    if start < monday(context.now.astimezone(zone).date()):
        raise ApiError(422, "schedule_in_past", "Choose the current week or a future week.")
    week = session.get(db.StaffWeek, (tenant, start))
    version = week.version if week else 0
    if body.version != version:
        raise ApiError(409, "stale_schedule", "The schedule changed. Reload before publishing.")

    active = {person.id for person in roster(session, tenant) if person.active}
    rows = []
    for shift in body.shifts:
        if shift.member_id not in active:
            raise ApiError(422, "inactive_member", "Choose an active employee for each shift.")
        if not 0 <= (shift.starts_at.date() - start).days < 7:
            raise ApiError(422, "shift_outside_week", "Each shift must start during this week.")
        begins, ends = to_utc(shift.starts_at, zone), to_utc(shift.ends_at, zone)
        if not timedelta(0) < ends - begins <= timedelta(days=1):
            raise ApiError(
                422, "invalid_shift_duration", "A shift must last over 0 and up to 24 hours."
            )
        rows.append(
            db.StaffShift(
                restaurant_id=tenant,
                week_start=start,
                member_id=shift.member_id,
                starts_at=begins,
                ends_at=ends,
            )
        )
    _check_overlaps(session, tenant, start, rows)
    if week:
        week.version += 1
        week.published_at = context.now
        session.execute(
            delete(db.StaffShift).where(
                db.StaffShift.restaurant_id == tenant, db.StaffShift.week_start == start
            )
        )
    else:
        session.add(
            db.StaffWeek(
                restaurant_id=tenant, week_start=start, version=1, published_at=context.now
            )
        )
        session.flush()
    session.add_all(rows)
    session.flush()
    return view(session, access, start, manage=True, preview=False)
