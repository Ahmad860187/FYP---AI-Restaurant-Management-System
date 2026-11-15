"""Dish availability (SCRUM-38, US-009): take a dish off every channel, and put it back.

``menu_items.is_available`` is what the menu shows and what order creation checks
(``app.ordering`` locks the dish rows it reads), so once ``mark_unavailable`` is
committed no channel can order the dish: the point of sale, the QR menu and online
ordering all go through the same check. Each period is recorded with its reason, who
and when, and closed by ``restore``, so run-outs (``sold_out``) can feed the Prep and
Waste Assistant.

Both functions run in the caller's transaction and lock the dish row, so two kitchen
devices tapping at once cannot open two periods. Tapping "unavailable" again on an
unavailable dish keeps the first period (its start time and reason). The locked row is
re-read from the database, never taken from the session's cache, and period times use
``clock_timestamp()`` (the moment of the write, after the lock) rather than ``now()``
(when the transaction began), so a period never ends before it starts and periods from
two devices never overlap.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import MAX_NOTES_LENGTH, UNAVAILABILITY_REASONS, MenuItem, MenuItemUnavailability


class AvailabilityError(ValueError):
    """The availability change cannot be made as requested."""


class MenuItemNotFoundError(AvailabilityError):
    pass


def mark_unavailable(
    session: Session,
    restaurant_id: uuid.UUID,
    menu_item_id: uuid.UUID,
    *,
    reason: str,
    note: str | None = None,
    by: uuid.UUID | None = None,
) -> MenuItemUnavailability:
    """Stop the dish being ordered anywhere and open a period with its reason."""

    if reason not in UNAVAILABILITY_REASONS:
        raise AvailabilityError(f"reason must be one of {', '.join(UNAVAILABILITY_REASONS)}")
    note = (note or "").strip() or None
    if note is not None and len(note) > MAX_NOTES_LENGTH:
        raise AvailabilityError(f"note is longer than {MAX_NOTES_LENGTH} characters")

    item = _locked_item(session, restaurant_id, menu_item_id)
    item.is_available = False
    period = _open_period(session, restaurant_id, menu_item_id)
    if period is None:
        period = MenuItemUnavailability(
            restaurant_id=restaurant_id,
            menu_item_id=menu_item_id,
            reason=reason,
            note=note,
            started_at=func.clock_timestamp(),
            started_by=by,
        )
        session.add(period)
    session.flush()
    return period


def restore(
    session: Session,
    restaurant_id: uuid.UUID,
    menu_item_id: uuid.UUID,
    *,
    by: uuid.UUID | None = None,
) -> MenuItemUnavailability | None:
    """Make the dish orderable again and close its open period (None if there was none)."""

    item = _locked_item(session, restaurant_id, menu_item_id)
    item.is_available = True
    period = _open_period(session, restaurant_id, menu_item_id)
    if period is not None:
        period.ended_at = func.clock_timestamp()
        period.ended_by = by
    session.flush()
    return period


def _locked_item(session: Session, restaurant_id: uuid.UUID, menu_item_id: uuid.UUID) -> MenuItem:
    item = session.scalar(
        select(MenuItem)
        .where(MenuItem.restaurant_id == restaurant_id, MenuItem.id == menu_item_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if item is None:
        raise MenuItemNotFoundError(f"menu item {menu_item_id} not found")
    return item


def _open_period(
    session: Session, restaurant_id: uuid.UUID, menu_item_id: uuid.UUID
) -> MenuItemUnavailability | None:
    return session.scalar(
        select(MenuItemUnavailability).where(
            MenuItemUnavailability.restaurant_id == restaurant_id,
            MenuItemUnavailability.menu_item_id == menu_item_id,
            MenuItemUnavailability.ended_at.is_(None),
        )
    )
