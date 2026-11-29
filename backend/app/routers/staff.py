"""Staff login, owner administration and protected existing business operations."""

import json
import secrets
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from app import scheduling, time_clock
from app.dependencies import DatabaseSession
from app.errors import ApiError, error_responses
from app.models import (
    MenuItem,
    MenuItemPrice,
    Order,
    StaffAudit,
    StaffMember,
    StaffRole,
    StaffSensitiveAudit,
    StaffSession,
    StaffUser,
)
from app.permissions import PAYROLL_READ, SCHEDULE_MANAGE
from app.schemas.common import Money
from app.schemas.scheduling import SchedulePublish, ScheduleSeen, ScheduleView
from app.schemas.staff import (
    AccessView,
    Enroll,
    EventView,
    Grants,
    Login,
    MembershipChange,
    MemberView,
    PasswordChange,
    PriceChange,
    RoleView,
    SessionView,
)
from app.schemas.time_clock import ClockChange, ClockView, PayrollEvidence, PayrollReport
from app.staff_auth import (
    DUMMY_HASH,
    HASHER,
    Access,
    AuditEngine,
    CurrentIdentity,
    audit,
    cookie_name,
    digest,
    require,
    validate_origin,
    verify_password,
)
from app.staff_limits import failure_counter

router = APIRouter(tags=["staff"], responses=error_responses(401, 403, 404, 409, 429, 503))
OwnerAccess = Annotated[Access, Depends(require("staff.manage"))]
ReadAccess = Annotated[Access, Depends(require("staff.access"))]
PriceAccess = Annotated[Access, Depends(require("menu.prices.update"))]
ReportAccess = Annotated[Access, Depends(require("reports.read"))]
ScheduleAccess = Annotated[Access, Depends(require(SCHEDULE_MANAGE))]
PayrollAccess = Annotated[Access, Depends(require(PAYROLL_READ))]


def view(identity: CurrentIdentity, session: DatabaseSession) -> SessionView:
    return SessionView(
        user_id=identity.user.id,
        login=identity.user.login,
        csrf_token=identity.session.csrf,
        restaurants=list(
            session.scalars(
                select(StaffMember.restaurant_id).where(
                    StaffMember.user_id == identity.user.id, StaffMember.active.is_(True)
                )
            )
        ),
    )


@router.post("/staff/session", response_model=SessionView)
def login(
    body: Login, request: Request, response: Response, session: DatabaseSession, engine: AuditEngine
) -> SessionView:
    try:
        validate_origin(request)
    except ApiError:
        audit(engine, None, None, "staff.login_origin", "denied")
        raise
    name = body.login.strip().lower()
    now = datetime.now(UTC)
    counter = failure_counter(session, "login:" + name, 10)
    user = session.scalar(select(StaffUser).where(StaffUser.login == name).with_for_update())
    valid = verify_password(user.password_hash if user else DUMMY_HASH, body.password)
    if not valid or not user or not user.active:
        counter.attempts += 1
        session.commit()
        audit(engine, None, None, "staff.login", "denied")
        raise ApiError(401, "invalid_credentials", "Invalid login or password.")
    session.delete(counter)
    old = session.get(StaffSession, digest(request.cookies.get(cookie_name(), "")))
    if old:
        session.delete(old)
    token = secrets.token_urlsafe(32)
    record = StaffSession(
        digest=digest(token),
        user_id=user.id,
        csrf=secrets.token_hex(32),
        created_at=now,
        last_seen=now,
        expires_at=now + timedelta(hours=12),
    )
    session.add(record)
    session.add(StaffAudit(actor_id=user.id, action="staff.login", outcome="allowed"))
    if HASHER.check_needs_rehash(user.password_hash):
        user.password_hash = HASHER.hash(body.password)
    session.commit()
    response.set_cookie(
        cookie_name(),
        token,
        httponly=True,
        secure=cookie_name().startswith("__Host-"),
        samesite="lax",
        max_age=43200,
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    from app.staff_auth import Identity

    return view(Identity(user, record), session)


@router.get("/staff/session", response_model=SessionView)
def current(identity: CurrentIdentity, session: DatabaseSession, response: Response) -> SessionView:
    response.headers["Cache-Control"] = "no-store"
    return view(identity, session)


@router.delete("/staff/session", status_code=204)
def logout(identity: CurrentIdentity, session: DatabaseSession, response: Response) -> None:
    session.delete(identity.session)
    session.add(StaffAudit(actor_id=identity.user.id, action="staff.logout", outcome="allowed"))
    session.commit()
    response.delete_cookie(
        cookie_name(),
        path="/",
        secure=cookie_name().startswith("__Host-"),
        httponly=True,
        samesite="lax",
    )


@router.get("/restaurants/{restaurant_id}/staff/access", response_model=AccessView)
def access_info(access: ReadAccess) -> AccessView:
    return AccessView(
        user_id=access.user_id, owner=access.member.is_owner, permissions=sorted(access.permissions)
    )


@router.get("/restaurants/{restaurant_id}/staff/roles", response_model=list[RoleView])
def roles(restaurant_id: UUID, access: OwnerAccess, session: DatabaseSession) -> list[StaffRole]:
    return list(
        session.scalars(
            select(StaffRole)
            .where(StaffRole.restaurant_id == restaurant_id)
            .order_by(StaffRole.name)
        )
    )


@router.put(
    "/restaurants/{restaurant_id}/staff/roles/{role_id}/permissions", response_model=RoleView
)
def grants(
    restaurant_id: UUID, role_id: UUID, body: Grants, access: OwnerAccess, session: DatabaseSession
) -> StaffRole:
    role = session.scalar(
        select(StaffRole)
        .where(StaffRole.restaurant_id == restaurant_id, StaffRole.id == role_id)
        .with_for_update()
    )
    if not role:
        raise ApiError(404, "not_found", "Not found.")
    if role.version != body.version:
        raise ApiError(409, "stale_version", "Permissions changed. Reload before saving.")
    before = list(role.permissions)
    role.permissions = body.permissions
    role.version += 1
    session.add(
        StaffAudit(
            restaurant_id=restaurant_id,
            actor_id=access.user_id,
            action="staff.grants",
            outcome="allowed",
            target=str(role.id),
            detail=json.dumps({"before": before, "after": body.permissions}),
        )
    )
    session.commit()
    return role


def member_view(member: StaffMember, user: StaffUser) -> MemberView:
    return MemberView(
        id=member.id,
        login=user.login,
        role_id=member.role_id,
        owner=member.is_owner,
        active=member.active,
    )


@router.get("/restaurants/{restaurant_id}/staff/memberships", response_model=list[MemberView])
def members(restaurant_id: UUID, access: OwnerAccess, session: DatabaseSession) -> list[MemberView]:
    people = [
        member_view(member, user)
        for member, user in session.execute(
            select(StaffMember, StaffUser)
            .join(StaffUser, StaffUser.id == StaffMember.user_id)
            .where(StaffMember.restaurant_id == restaurant_id)
            .order_by(StaffUser.login)
        )
    ]
    if people:
        session.add(
            StaffAudit(
                restaurant_id=restaurant_id,
                actor_id=access.user_id,
                action="staff.memberships.read",
                outcome="allowed",
                detail=json.dumps({"members": [str(person.id) for person in people]}),
            )
        )
        session.commit()
    return people


@router.post(
    "/restaurants/{restaurant_id}/staff/memberships", status_code=201, response_model=MemberView
)
def enroll(
    restaurant_id: UUID, body: Enroll, access: OwnerAccess, session: DatabaseSession
) -> MemberView:
    role = session.scalar(
        select(StaffRole).where(
            StaffRole.restaurant_id == restaurant_id, StaffRole.id == body.role_id
        )
    )
    if not role:
        raise ApiError(404, "not_found", "Not found.")
    user = StaffUser(login=body.login.lower(), password_hash=HASHER.hash(body.password))
    session.add(user)
    try:
        session.flush()
        member = StaffMember(restaurant_id=restaurant_id, user_id=user.id, role_id=role.id)
        session.add(member)
        session.add(
            StaffAudit(
                restaurant_id=restaurant_id,
                actor_id=access.user_id,
                action="staff.enroll",
                outcome="allowed",
                target=str(user.id),
                detail=json.dumps({"before": None, "after": {"role_id": str(role.id)}}),
            )
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ApiError(409, "login_unavailable", "This login cannot be used.") from exc
    return member_view(member, user)


@router.patch(
    "/restaurants/{restaurant_id}/staff/memberships/{membership_id}", response_model=MemberView
)
def change_member(
    restaurant_id: UUID,
    membership_id: UUID,
    body: MembershipChange,
    access: OwnerAccess,
    session: DatabaseSession,
) -> MemberView:
    member = session.scalar(
        select(StaffMember).where(
            StaffMember.restaurant_id == restaurant_id, StaffMember.id == membership_id
        )
    )
    role = session.scalar(
        select(StaffRole).where(
            StaffRole.restaurant_id == restaurant_id, StaffRole.id == body.role_id
        )
    )
    if not member or not role:
        raise ApiError(404, "not_found", "Not found.")
    # Owner changes use the operator recovery tool, not a grantable UI role.
    if member.is_owner:
        raise ApiError(409, "owner_protected", "Owner membership cannot be changed here.")
    before = {"active": member.active, "role_id": str(member.role_id) if member.role_id else None}
    member.active, member.role_id = body.active, role.id
    session.add(
        StaffAudit(
            restaurant_id=restaurant_id,
            actor_id=access.user_id,
            action="staff.membership",
            outcome="allowed",
            target=str(member.id),
            detail=json.dumps(
                {"before": before, "after": {"active": body.active, "role_id": str(role.id)}}
            ),
        )
    )
    session.commit()
    return member_view(member, session.get(StaffUser, member.user_id))


@router.get("/restaurants/{restaurant_id}/staff/access-events", response_model=list[EventView])
def events(
    restaurant_id: UUID, access: OwnerAccess, session: DatabaseSession, offset: int = 0
) -> list[StaffAudit]:
    if offset < 0:
        raise ApiError(422, "validation_error", "Offset must be non-negative.")
    # Use the immutable version of a sensitive event even if the live copy changes.
    archived = select(StaffSensitiveAudit).where(StaffSensitiveAudit.restaurant_id == restaurant_id)
    unarchived = select(StaffAudit).where(
        StaffAudit.restaurant_id == restaurant_id,
        ~select(StaffSensitiveAudit.id).where(StaffSensitiveAudit.id == StaffAudit.id).exists(),
    )
    event = aliased(StaffAudit, unarchived.union_all(archived).subquery())
    return list(
        session.scalars(
            select(event)
            .order_by(event.created_at.desc(), event.id.desc())
            .offset(offset)
            .limit(50)
        )
    )


@router.put("/restaurants/{restaurant_id}/menu-items/{item_id}/price", response_model=Money)
def set_price(
    restaurant_id: UUID,
    item_id: UUID,
    body: PriceChange,
    access: PriceAccess,
    session: DatabaseSession,
) -> Money:
    item = session.scalar(
        select(MenuItem)
        .where(MenuItem.restaurant_id == restaurant_id, MenuItem.id == item_id)
        .with_for_update()
    )
    if not item:
        raise ApiError(404, "not_found", "Not found.")
    old = session.scalar(
        select(MenuItemPrice).where(
            MenuItemPrice.restaurant_id == restaurant_id,
            MenuItemPrice.menu_item_id == item_id,
            MenuItemPrice.valid_to.is_(None),
        )
    )
    if not old:
        raise ApiError(409, "price_missing", "No current price exists.")
    now = max(datetime.now(UTC), old.valid_from + timedelta(microseconds=1))
    currency, before = old.currency, str(old.amount)
    old.valid_to = now
    session.flush()
    session.add(
        MenuItemPrice(
            restaurant_id=restaurant_id,
            menu_item_id=item_id,
            currency=currency,
            amount=Decimal(body.amount),
            valid_from=now,
        )
    )
    session.add(
        StaffAudit(
            restaurant_id=restaurant_id,
            actor_id=access.user_id,
            action="menu.prices.update",
            outcome="allowed",
            target=str(item_id),
            detail=json.dumps({"before": before, "after": body.amount}),
        )
    )
    session.commit()
    return Money(amount=Decimal(body.amount), currency=currency)


@router.get("/restaurants/{restaurant_id}/reports/order-count", response_model=int)
def report(restaurant_id: UUID, access: ReportAccess, session: DatabaseSession) -> int:
    """Minimal factual report, no financial settlement or refund claims."""
    count = session.scalar(
        select(func.count()).select_from(Order).where(Order.restaurant_id == restaurant_id)
    )
    session.add(
        StaffAudit(
            restaurant_id=restaurant_id,
            actor_id=access.user_id,
            action="reports.read",
            outcome="allowed",
        )
    )
    session.commit()
    return count


@router.put("/staff/password", status_code=204)
def change_password(
    body: PasswordChange,
    identity: CurrentIdentity,
    session: DatabaseSession,
    response: Response,
    engine: AuditEngine,
) -> None:
    from sqlalchemy import delete

    counter = failure_counter(session, "password:" + str(identity.user.id), 5)
    user = session.scalar(
        select(StaffUser)
        .where(StaffUser.id == identity.user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not verify_password(user.password_hash, body.current_password):
        actor = identity.user.id
        counter.attempts += 1
        session.commit()
        audit(engine, None, actor, "staff.password", "denied")
        raise ApiError(403, "invalid_credentials", "Current password is incorrect.")
    user.password_hash = HASHER.hash(body.new_password)
    session.delete(counter)
    session.execute(delete(StaffSession).where(StaffSession.user_id == identity.user.id))
    session.add(StaffAudit(actor_id=identity.user.id, action="staff.password", outcome="allowed"))
    session.commit()
    response.delete_cookie(
        cookie_name(),
        path="/",
        secure=cookie_name().startswith("__Host-"),
        httponly=True,
        samesite="lax",
    )


@router.get(
    "/restaurants/{restaurant_id}/staff/schedule",
    response_model=ScheduleView,
    summary="Read a published staff schedule",
)
def read_schedule(
    access: ReadAccess,
    session: DatabaseSession,
    response: Response,
    week_start: date | None = None,
    manage: bool = False,
    preview: bool = False,
) -> ScheduleView:
    """Staff see their own shifts. Schedule managers can request the full roster."""
    if manage and SCHEDULE_MANAGE not in access.permissions:
        raise ApiError(403, "permission_denied", "You do not have permission to manage schedules.")
    response.headers["Cache-Control"] = "no-store"
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    return scheduling.view(session, access, week_start, manage, preview)


@router.put(
    "/restaurants/{restaurant_id}/staff/schedule",
    response_model=ScheduleView,
    summary="Publish a weekly staff schedule",
)
def publish_schedule(
    body: SchedulePublish,
    access: ScheduleAccess,
    session: DatabaseSession,
) -> ScheduleView:
    """Publish one restaurant's weekly roster using a version to protect concurrent edits."""
    return scheduling.publish(session, access, body)


@router.post(
    "/restaurants/{restaurant_id}/staff/schedule/seen",
    status_code=204,
    summary="Acknowledge an employee's own schedule update",
)
def acknowledge_schedule(
    body: ScheduleSeen, access: ReadAccess, session: DatabaseSession
) -> Response:
    """Only the viewed version can be acknowledged by the employee it belongs to."""
    scheduling.acknowledge(session, access, body)
    return Response(status_code=204)


@router.get(
    "/restaurants/{restaurant_id}/staff/time-clock",
    response_model=ClockView,
    summary="Read my time clock",
)
def read_clock(access: ReadAccess, session: DatabaseSession, response: Response) -> ClockView:
    """Return the signed-in employee's current time clock and latest punch."""
    response.headers["Cache-Control"] = "no-store"
    return time_clock.read(session, access)


@router.put(
    "/restaurants/{restaurant_id}/staff/time-clock",
    response_model=ClockView,
    summary="Change my time clock",
)
def change_clock(body: ClockChange, access: ReadAccess, session: DatabaseSession) -> ClockView:
    """Record a clock-in or clock-out using the server clock and the last read version."""
    return time_clock.punch(session, access, body)


@router.get(
    "/restaurants/{restaurant_id}/staff/payroll",
    response_model=PayrollReport,
    summary="Compare scheduled and actual staff hours",
)
def payroll_hours(
    start_date: date,
    end_date: date,
    access: PayrollAccess,
    session: DatabaseSession,
    response: Response,
) -> PayrollReport:
    """Summarize completed punches and published shifts over an inclusive local date range."""
    response.headers["Cache-Control"] = "no-store"
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    return time_clock.payroll(session, access, start_date, end_date)


@router.get(
    "/restaurants/{restaurant_id}/staff/payroll/evidence",
    response_model=PayrollEvidence,
    summary="Inspect the shifts and punches behind one payroll row",
)
def payroll_evidence(
    member_id: UUID,
    start_date: date,
    end_date: date,
    access: PayrollAccess,
    session: DatabaseSession,
    response: Response,
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> PayrollEvidence:
    """Return clipped source intervals under the same payroll permission as the report."""
    response.headers["Cache-Control"] = "no-store"
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    return time_clock.payroll_evidence(
        session, access, member_id, start_date, end_date, offset, limit
    )
