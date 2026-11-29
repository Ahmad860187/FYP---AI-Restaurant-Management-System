"""The one way to change a dish's menu price (SCRUM-28, shared with SCRUM-92).

The current price row is closed and a new one opened at the same instant, so price
history is never rewritten and open POS and QR menus pick the new price up on refresh.
Every change is audited as `menu.prices.update` with the price before and after.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import MenuItem, MenuItemPrice, StaffAudit


def current_price(session: Session, restaurant_id: uuid.UUID, item_id: uuid.UUID) -> Decimal | None:
    return session.scalar(
        select(MenuItemPrice.amount).where(
            MenuItemPrice.restaurant_id == restaurant_id,
            MenuItemPrice.menu_item_id == item_id,
            MenuItemPrice.valid_to.is_(None),
        )
    )


def set_price(
    session: Session,
    restaurant_id: uuid.UUID,
    item_id: uuid.UUID,
    amount: Decimal,
    *,
    actor_id: uuid.UUID,
) -> tuple[MenuItemPrice, MenuItemPrice]:
    """Close the current price and open ``amount`` from now, in the caller's transaction.

    Returns ``(closed, opened)``. The menu item row is locked first, so two changes of
    the same dish cannot interleave.

    - 404 `not_found`: no such dish in the restaurant.
    - 409 `price_missing`: the dish has no current price.
    """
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
    before = str(old.amount)
    old.valid_to = now
    session.flush()
    new = MenuItemPrice(
        restaurant_id=restaurant_id,
        menu_item_id=item_id,
        currency=old.currency,
        amount=amount,
        valid_from=now,
    )
    session.add(new)
    session.add(
        StaffAudit(
            restaurant_id=restaurant_id,
            actor_id=actor_id,
            action="menu.prices.update",
            outcome="allowed",
            target=str(item_id),
            detail=json.dumps({"before": before, "after": format(amount, "f")}),
        )
    )
    session.flush()
    return old, new
