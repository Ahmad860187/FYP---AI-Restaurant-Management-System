"""Operator-only owner bootstrap. Never runs on startup or creates default passwords."""

import argparse
import getpass
import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_engine
from app.models import Restaurant, StaffAudit, StaffMember, StaffRole, StaffUser
from app.permissions import DEFAULT_ROLES
from app.staff_auth import HASHER


def bootstrap(session: Session, restaurant_id, login: str, password: str) -> None:
    """Atomic bootstrap; refuse an existing owner rather than silently elevating users."""

    restaurant = session.scalar(
        select(Restaurant).where(Restaurant.id == restaurant_id).with_for_update()
    )

    if not restaurant:
        raise ValueError("Restaurant does not exist.")

    if session.scalar(
        select(StaffMember.id).where(
            StaffMember.restaurant_id == restaurant_id, StaffMember.is_owner.is_(True)
        )
    ):
        raise ValueError("Owner already exists. Bootstrap will not replace it.")

    if not 12 <= len(password) <= 128:
        raise ValueError("Use a password with 12-128 characters.")

    normalized = login.strip().lower()

    if not normalized or len(normalized) > 100:
        raise ValueError("Use a nonempty login with at most 100 characters.")

    if session.scalar(select(StaffUser.id).where(StaffUser.login == normalized)):
        raise ValueError("Login already exists; no existing account will be elevated.")

    user = StaffUser(login=normalized, password_hash=HASHER.hash(password))

    session.add(user)

    session.flush()

    session.add(StaffMember(restaurant_id=restaurant_id, user_id=user.id, is_owner=True))

    for name, permissions in DEFAULT_ROLES.items():
        session.add(
            StaffRole(restaurant_id=restaurant_id, name=name, permissions=sorted(permissions))
        )

    session.add(
        StaffAudit(
            restaurant_id=restaurant_id,
            actor_id=user.id,
            action="staff.bootstrap",
            outcome="allowed",
        )
    )

    session.commit()


def main() -> None:

    from uuid import UUID

    parser = argparse.ArgumentParser(description=__doc__)

    parser.add_argument("--restaurant", required=True, type=UUID)

    parser.add_argument("--login", required=True)

    parser.add_argument("--reset-password", action="store_true")

    args = parser.parse_args()

    password = os.environ.get("STAFF_BOOTSTRAP_PASSWORD") or getpass.getpass("New owner password: ")

    with Session(get_engine()) as session:
        if args.reset_password:
            from sqlalchemy import delete

            from app.models import StaffSession

            user = session.scalar(
                select(StaffUser)
                .join(StaffMember)
                .where(
                    StaffMember.restaurant_id == args.restaurant,
                    StaffUser.login == args.login.strip().lower(),
                )
                .with_for_update(of=StaffUser)
            )

            if not user or not 12 <= len(password) <= 128:
                raise ValueError(
                    "Existing restaurant member and 12-128 character password required."
                )

            user.password_hash = HASHER.hash(password)

            session.execute(delete(StaffSession).where(StaffSession.user_id == user.id))

            session.add(
                StaffAudit(
                    restaurant_id=args.restaurant,
                    actor_id=user.id,
                    action="staff.operator_recovery",
                    outcome="allowed",
                )
            )

            session.commit()

        else:
            bootstrap(session, args.restaurant, args.login, password)

    print("Account saved. Sign in through the staff screen.")


if __name__ == "__main__":
    main()
