"""Opaque sessions, live tenant grants and durable refusal events (ADR-0002)."""

import hashlib
import logging
import os
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Annotated
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, Request
from sqlalchemy import Engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_engine
from app.dependencies import DatabaseSession
from app.errors import ApiError
from app.models import Restaurant, StaffAudit, StaffMember, StaffRole, StaffSession, StaffUser
from app.permissions import PERMISSIONS

HASHER = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
DUMMY_HASH = HASHER.hash(secrets.token_urlsafe(32))
AuditEngine = Annotated[Engine, Depends(get_engine)]


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def cookie_name() -> str:
    return (
        "mezan_dev_session"
        if os.getenv("APP_ENV", "development") == "development"
        else "__Host-mezan_session"
    )


def validate_origin(request: Request) -> None:
    configured = os.getenv("STAFF_ALLOWED_ORIGINS", "")
    if not configured and os.getenv("APP_ENV", "development") == "development":
        configured = ",".join(
            f"http://{host}:{port}"
            for host in ("localhost", "127.0.0.1")
            for port in (5173, 5174, 8001, 8002)
        )
    allowed = {origin.strip() for origin in configured.split(",") if origin.strip()}
    if request.headers.get("origin") not in allowed:
        raise ApiError(403, "origin_rejected", "This request origin is not permitted.")


def audit(
    engine: Engine,
    restaurant_id: UUID | None,
    actor: UUID | None,
    action: str,
    outcome: str,
    target: str | None = None,
    detail: str | None = None,
) -> None:
    try:
        with Session(engine) as session, session.begin():
            session.add(
                StaffAudit(
                    restaurant_id=restaurant_id,
                    actor_id=actor,
                    action=action,
                    outcome=outcome,
                    target=target,
                    detail=detail,
                )
            )
    except SQLAlchemyError as exc:
        logging.getLogger(__name__).error("Staff audit persistence failed")
        raise ApiError(
            503, "audit_unavailable", "The action could not be recorded. Try later."
        ) from exc


@dataclass
class Identity:
    user: StaffUser
    session: StaffSession


def get_identity(request: Request, session: DatabaseSession, engine: AuditEngine) -> Identity:
    token = request.cookies.get(cookie_name(), "")
    record = session.get(StaffSession, digest(token)) if token else None
    now = datetime.now(UTC)
    user = session.get(StaffUser, record.user_id) if record else None
    if (
        not record
        or not user
        or not user.active
        or record.expires_at <= now
        or record.last_seen <= now - timedelta(minutes=30)
    ):
        session.rollback()
        # Cookie-less probes cannot grow the audit table. Invalid/expired
        # presented sessions still leave durable refusal evidence.
        if token:
            audit(engine, None, None, "staff.authentication", "denied")
        raise ApiError(401, "authentication_required", "Sign in to continue.")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        try:
            validate_origin(request)
        except ApiError:
            actor = user.id
            session.rollback()
            audit(engine, None, actor, "staff.origin", "denied")
            raise
        if not secrets.compare_digest(request.headers.get("x-csrf-token", ""), record.csrf):
            actor = user.id
            session.rollback()
            audit(engine, None, actor, "staff.csrf", "denied")
            raise ApiError(403, "csrf_failed", "Refresh your session and try again.")
    record.last_seen = now
    session.commit()
    return Identity(user, record)


CurrentIdentity = Annotated[Identity, Depends(get_identity)]


@dataclass
class Access:
    user_id: UUID
    member: StaffMember
    permissions: frozenset[str]


@lru_cache
def require(permission: str):
    """Check every request, including owner requests; unknown keys always deny."""

    def check(
        restaurant_id: UUID,
        request: Request,
        session: DatabaseSession,
        engine: AuditEngine,
        identity: CurrentIdentity,
    ) -> Access:
        # One lock order for all mutations avoids stale grants and last-owner races.
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            session.scalar(
                select(Restaurant)
                .where(Restaurant.id == restaurant_id)
                .with_for_update(key_share=True)
            )
        member = session.scalar(
            select(StaffMember).where(
                StaffMember.restaurant_id == restaurant_id,
                StaffMember.user_id == identity.user.id,
                StaffMember.active.is_(True),
            )
        )
        keys: frozenset[str] = frozenset()
        if member:
            role = session.get(StaffRole, member.role_id) if member.role_id else None
            keys = PERMISSIONS if member.is_owner else frozenset(role.permissions if role else [])
        allowed = member is not None and (
            (permission == "staff.access")
            or (permission in {"staff.manage", "suggestions.decide"} and member.is_owner)
            or (permission in PERMISSIONS and permission in keys)
        )
        if not allowed:
            actor = identity.user.id
            session.rollback()
            # Do not create an FK or disclose a tenant the caller cannot access.
            audit(engine, restaurant_id if member else None, actor, permission, "denied")
            raise ApiError(
                403 if member else 404,
                "permission_denied" if member else "not_found",
                "You do not have permission for this action." if member else "Not found.",
            )
        return Access(identity.user.id, member, keys)

    return check


def verify_password(encoded: str, password: str) -> bool:
    try:
        return HASHER.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False
