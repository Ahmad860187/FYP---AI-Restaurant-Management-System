"""Restaurant-scoped PostgreSQL menu, order and HTTP kitchen operations (SCRUM-130)."""

import hashlib
import json
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import kitchen_timing, modifiers, order_numbers, stock
from app import models as db
from app.errors import ApiError
from app.order_validation import validate_order
from app.schemas import kitchen, menu, orders
from app.schemas.common import Money


def _restaurant(session: Session, restaurant_id: UUID, *, lock: bool = False) -> db.Restaurant:
    query = select(db.Restaurant).where(db.Restaurant.id == restaurant_id)
    if lock:
        query = query.with_for_update(read=True)
    restaurant = session.scalar(query)
    if restaurant is None:
        raise ApiError(404, "restaurant_not_found", "Restaurant was not found.")
    return restaurant


def _prices(session: Session, restaurant: db.Restaurant, *, lock: bool = False) -> dict:
    query = (
        select(db.MenuItemPrice)
        .where(
            db.MenuItemPrice.restaurant_id == restaurant.id,
            db.MenuItemPrice.currency == restaurant.menu_currency,
            db.MenuItemPrice.valid_to.is_(None),
        )
        .order_by(db.MenuItemPrice.id)
    )
    if lock:
        query = query.with_for_update(read=True)
    return {price.menu_item_id: price.amount for price in session.scalars(query)}


def _category_translations(session: Session, restaurant_id: UUID) -> dict:
    by_category: dict[UUID, dict] = {}
    for row in session.scalars(
        select(db.MenuCategoryTranslation)
        .where(db.MenuCategoryTranslation.restaurant_id == restaurant_id)
        .order_by(db.MenuCategoryTranslation.category_id, db.MenuCategoryTranslation.language)
    ):
        by_category.setdefault(row.category_id, {})[row.language] = menu.CategoryTranslation(
            name=row.name
        )
    return by_category


def _item_translations(session: Session, restaurant_id: UUID) -> dict:
    by_item: dict[UUID, dict] = {}
    for row in session.scalars(
        select(db.MenuItemTranslation)
        .where(db.MenuItemTranslation.restaurant_id == restaurant_id)
        .order_by(db.MenuItemTranslation.menu_item_id, db.MenuItemTranslation.language)
    ):
        by_item.setdefault(row.menu_item_id, {})[row.language] = menu.ItemTranslation(
            name=row.name, description=row.description
        )
    return by_item


def get_menu(session: Session, restaurant_id: UUID) -> menu.Menu:
    restaurant = _restaurant(session, restaurant_id)
    category_translations = _category_translations(session, restaurant_id)
    item_translations = _item_translations(session, restaurant_id)
    categories = session.scalars(
        select(db.MenuCategory)
        .where(db.MenuCategory.restaurant_id == restaurant_id)
        .order_by(db.MenuCategory.sort_order, db.MenuCategory.id)
    ).all()
    prices = _prices(session, restaurant)
    choices: dict[UUID, list[menu.MenuModifier]] = defaultdict(list)
    for modifier in session.scalars(
        select(db.Modifier)
        .where(db.Modifier.restaurant_id == restaurant_id, db.Modifier.is_active.is_(True))
        .order_by(db.Modifier.menu_item_id, db.Modifier.sort_order, db.Modifier.name)
    ):
        choices[modifier.menu_item_id].append(menu.MenuModifier(id=modifier.id, name=modifier.name))
    items = session.scalars(
        select(db.MenuItem)
        .join(
            db.MenuCategory,
            (db.MenuCategory.id == db.MenuItem.category_id)
            & (db.MenuCategory.restaurant_id == db.MenuItem.restaurant_id),
        )
        .where(db.MenuItem.restaurant_id == restaurant_id)
        .order_by(
            db.MenuCategory.sort_order, db.MenuCategory.id, db.MenuItem.sort_order, db.MenuItem.id
        )
    )
    return menu.Menu(
        restaurant_id=restaurant_id,
        currency=restaurant.menu_currency,
        categories=[
            menu.MenuCategory(
                id=c.id,
                name=c.name,
                sort_order=c.sort_order,
                translations=category_translations.get(c.id, {}),
            )
            for c in categories
        ],
        # No invented zero/stale/other-currency price: unpriced items aren't offered.
        items=[
            menu.MenuItem(
                id=item.id,
                category_id=item.category_id,
                sort_order=item.sort_order,
                name=item.name,
                description=item.description,
                price=Money(amount=prices[item.id], currency=restaurant.menu_currency),
                available=item.is_available,
                allergens=item.allergens,
                translations=item_translations.get(item.id, {}),
                modifiers=choices.get(item.id, []),
            )
            for item in items
            if item.id in prices
        ],
    )


def _lines(session: Session, restaurant_id: UUID, order_id: UUID) -> list[db.OrderItem]:
    # The initial event identity supplies durable insertion order without changing
    # Sidra's schema. Repeated menu references remain distinct lines on retrieval.
    return list(
        session.scalars(
            select(db.OrderItem)
            .join(
                db.OrderItemStatusEvent,
                (db.OrderItemStatusEvent.order_item_id == db.OrderItem.id)
                & (db.OrderItemStatusEvent.restaurant_id == db.OrderItem.restaurant_id),
            )
            .where(
                db.OrderItem.restaurant_id == restaurant_id,
                db.OrderItem.order_id == order_id,
                db.OrderItemStatusEvent.from_status.is_(None),
            )
            .order_by(db.OrderItemStatusEvent.id)
        )
    )


def _chosen_modifiers(
    session: Session, restaurant_id: UUID, line_ids: list[UUID]
) -> dict[UUID, list[orders.ChosenModifier]]:
    """The modifiers saved on each order line, in the order they were chosen."""
    chosen: dict[UUID, list[orders.ChosenModifier]] = defaultdict(list)
    if not line_ids:
        return chosen
    for row in session.scalars(
        select(db.OrderItemModifier)
        .where(
            db.OrderItemModifier.restaurant_id == restaurant_id,
            db.OrderItemModifier.order_item_id.in_(line_ids),
        )
        .order_by(db.OrderItemModifier.order_item_id, db.OrderItemModifier.position)
    ):
        chosen[row.order_item_id].append(orders.ChosenModifier(id=row.modifier_id, name=row.name))
    return chosen


def _order_view(session: Session, order: db.Order) -> orders.Order:
    saved = _lines(session, order.restaurant_id, order.id)
    chosen = _chosen_modifiers(session, order.restaurant_id, [line.id for line in saved])
    lines = [
        orders.OrderLine(
            id=line.id,
            menu_item_id=line.menu_item_id,
            name=line.item_name,
            quantity=line.quantity,
            notes=line.notes,
            allergen_requirements=line.allergen_requirements,
            modifiers=chosen.get(line.id, []),
            unit_price=Money(amount=line.unit_price, currency=line.currency),
            line_total=Money(amount=line.unit_price * line.quantity, currency=line.currency),
            status=line.status,
        )
        for line in saved
    ]
    return orders.Order(
        id=order.id,
        restaurant_id=order.restaurant_id,
        display_number=str(order.display_number),
        channel=order.channel,
        table_label=order.table_label,
        lines=lines,
        total=Money(
            amount=sum((line.line_total.amount for line in lines), Decimal("0")),
            currency=order.currency,
        ),
        created_at=order.created_at,
    )


def get_order(session: Session, restaurant_id: UUID, order_id: UUID) -> orders.Order:
    _restaurant(session, restaurant_id)
    order = session.scalar(
        select(db.Order).where(
            db.Order.restaurant_id == restaurant_id,
            db.Order.id == order_id,
        )
    )
    if order is None:
        raise ApiError(404, "order_not_found", "Order was not found.")
    return _order_view(session, order)


def request_hash(order: orders.OrderCreate) -> str:
    """Hash normalized schema values, including explicit defaults (e.g. notes=None).

    A line without allergen requirements or modifiers hashes as it did before SCRUM-39
    added them, so an order queued offline before that change still replays as the same
    order.
    """
    normalized = order.model_dump(mode="json")
    if normalized.get("expected_total") is None:
        normalized.pop("expected_total", None)
    for line in normalized["lines"]:
        for added in ("allergen_requirements", "modifier_ids"):
            if not line[added]:
                del line[added]
    canonical = json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _existing(session: Session, restaurant_id: UUID, key: UUID) -> db.Order | None:
    return session.scalar(
        select(db.Order).where(
            db.Order.restaurant_id == restaurant_id,
            db.Order.idempotency_key == key,
        )
    )


def _replay(session: Session, order: db.Order, fingerprint: str) -> orders.Order:
    if order.request_hash != fingerprint:
        raise ApiError(409, "idempotency_key_reused", "This key was used for a different order.")
    return _order_view(session, order)


def create_order(
    session: Session,
    restaurant_id: UUID,
    body: orders.OrderCreate,
    key: UUID,
) -> tuple[orders.Order, bool]:
    fingerprint = request_hash(body)
    try:
        with session.begin():
            restaurant = _restaurant(session, restaurant_id, lock=True)
            previous = _existing(session, restaurant_id, key)
            if previous is not None:
                return _replay(session, previous, fingerprint), False
            requested_ids = {line.menu_item_id for line in body.lines}
            items = {
                item.id: item
                for item in session.scalars(
                    select(db.MenuItem)
                    .where(
                        db.MenuItem.restaurant_id == restaurant_id,
                        db.MenuItem.id.in_(requested_ids),
                    )
                    .order_by(db.MenuItem.id)
                    .with_for_update(read=True)
                )
            }
            prices = _prices(session, restaurant, lock=True)
            requested_modifiers = {
                modifier_id for line in body.lines for modifier_id in line.modifier_ids
            }
            chosen = (
                {
                    modifier.id: modifier
                    for modifier in session.scalars(
                        select(db.Modifier).where(
                            db.Modifier.restaurant_id == restaurant_id,
                            db.Modifier.id.in_(requested_modifiers),
                            db.Modifier.is_active.is_(True),
                        )
                    )
                }
                if requested_modifiers
                else {}
            )
            validate_order(
                body,
                {item.id: item.is_available and item.id in prices for item in items.values()},
                {modifier.id: modifier.menu_item_id for modifier in chosen.values()},
            )
            if isinstance(body, orders.DineInOrderCreate) and body.expected_total is not None:
                total = sum(prices[line.menu_item_id] * line.quantity for line in body.lines)
                quote = body.expected_total
                if quote.currency != restaurant.menu_currency or quote.amount != total:
                    raise ApiError(409, "order_price_changed", "Prices changed. Review your total.")
            # Loaded once, only when a line has modifiers (SCRUM-39 AC2).
            book = modifiers.recipe_book(session, restaurant_id) if chosen else None
            business_date, number = order_numbers.allocate_display_number(session, restaurant_id)
            order = db.Order(
                restaurant_id=restaurant_id,
                idempotency_key=key,
                request_hash=fingerprint,
                channel=body.channel,
                table_label=getattr(body, "table_label", None),
                business_date=business_date,
                display_number=number,
                currency=restaurant.menu_currency,
            )
            session.add(order)
            session.flush()
            for line in body.lines:
                item = items[line.menu_item_id]
                saved = db.OrderItem(
                    restaurant_id=restaurant_id,
                    order_id=order.id,
                    menu_item_id=item.id,
                    station_id=item.station_id,
                    item_name=item.name,
                    quantity=line.quantity,
                    notes=line.notes,
                    # With modifiers, recomputed from the recipe; the guest's stated
                    # allergies stay separate in allergen_requirements.
                    allergens=modifiers.allergens_with_modifiers(
                        session, restaurant_id, item, line.modifier_ids, book
                    ),
                    allergen_requirements=list(line.allergen_requirements),
                    unit_price=prices[item.id],
                    currency=restaurant.menu_currency,
                    status="queued",
                )
                session.add(saved)
                session.flush()
                for position, modifier_id in enumerate(line.modifier_ids):
                    session.add(
                        db.OrderItemModifier(
                            restaurant_id=restaurant_id,
                            order_item_id=saved.id,
                            modifier_id=modifier_id,
                            position=position,
                            name=chosen[modifier_id].name,
                        )
                    )
                session.add(
                    db.OrderItemStatusEvent(
                        restaurant_id=restaurant_id,
                        order_item_id=saved.id,
                        from_status=None,
                        to_status="queued",
                    )
                )
                session.flush()
            # SCRUM-44: deduct what the dishes used; never fails the order.
            stock.record_sale(session, restaurant_id, order.id)
            result = _order_view(session, order)
        return result, True
    except IntegrityError as exc:
        # session.begin rolls back *everything*, including the display counter.
        # Only this known unique conflict is a retry. Other failures stay failures.
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) != (
            "uq_orders_restaurant_id_idempotency_key"
        ):
            raise
        with session.begin():
            previous = _existing(session, restaurant_id, key)
            if previous is None:
                raise
            return _replay(session, previous, fingerprint), False


def list_stations(session: Session, restaurant_id: UUID) -> list[kitchen.Station]:
    _restaurant(session, restaurant_id)
    return [
        kitchen.Station(id=s.id, name=s.name)
        for s in session.scalars(
            select(db.KitchenStation)
            .where(db.KitchenStation.restaurant_id == restaurant_id)
            .order_by(db.KitchenStation.name, db.KitchenStation.id)
        )
    ]


def get_station_queue(
    session: Session, restaurant_id: UUID, station_id: UUID, *, order_id: UUID | None = None
) -> kitchen.StationQueue:
    """Read open tickets, optionally restricted to one order for dispatch publication."""
    _restaurant(session, restaurant_id)
    station = session.scalar(
        select(db.KitchenStation.id).where(
            db.KitchenStation.restaurant_id == restaurant_id,
            db.KitchenStation.id == station_id,
        )
    )
    if station is None:
        raise ApiError(404, "station_not_found", "Station was not found.")
    statement = (
        select(db.Order, db.OrderItem)
        .join(
            db.OrderItem,
            (db.OrderItem.order_id == db.Order.id)
            & (db.OrderItem.restaurant_id == db.Order.restaurant_id),
        )
        .join(
            db.OrderItemStatusEvent,
            (db.OrderItemStatusEvent.order_item_id == db.OrderItem.id)
            & (db.OrderItemStatusEvent.restaurant_id == db.OrderItem.restaurant_id),
        )
        .where(
            db.Order.restaurant_id == restaurant_id,
            db.OrderItem.restaurant_id == restaurant_id,
            db.OrderItem.station_id == station_id,
            db.OrderItem.status != "served",
            db.OrderItemStatusEvent.from_status.is_(None),
        )
        .order_by(db.Order.created_at, db.Order.id, db.OrderItemStatusEvent.id)
    )
    if order_id is not None:
        statement = statement.where(db.Order.id == order_id)
    rows = session.execute(statement).all()
    chosen = _chosen_modifiers(session, restaurant_id, [line.id for _, line in rows])
    now = datetime.now(UTC)
    plans = kitchen_timing.plan_orders(session, restaurant_id, {order.id for order, _ in rows}, now)
    tickets: dict[UUID, kitchen.KitchenTicket] = {}
    for order, line in rows:
        if order.id not in tickets:
            tickets[order.id] = kitchen.KitchenTicket(
                order_id=order.id,
                display_number=str(order.display_number),
                channel=order.channel,
                table_label=order.table_label,
                placed_at=order.created_at,
                lines=[],
            )
        tickets[order.id].lines.append(
            kitchen.TicketLine(
                order_line_id=line.id,
                menu_item_id=line.menu_item_id,
                name=line.item_name,
                quantity=line.quantity,
                notes=line.notes,
                allergens=line.allergens,
                allergen_requirements=line.allergen_requirements,
                modifiers=chosen.get(line.id, []),
                status=line.status,
                start_at=plans[line.id].start_at,
                start_time_estimated=plans[line.id].estimated,
            )
        )
    return kitchen.StationQueue(
        station_id=station_id, generated_at=now, tickets=list(tickets.values())
    )


def set_default_prep_time(
    session: Session, restaurant_id: UUID, menu_item_id: UUID, update: kitchen.DefaultPrepTime
) -> kitchen.DefaultPrepTimeSet:
    with session.begin_nested() if session.in_transaction() else session.begin():
        _restaurant(session, restaurant_id)
        item = session.scalar(
            select(db.MenuItem)
            .where(db.MenuItem.restaurant_id == restaurant_id, db.MenuItem.id == menu_item_id)
            .with_for_update()
        )
        if item is None:
            raise ApiError(404, "menu_item_not_found", "Menu item was not found.")
        item.default_prep_minutes = update.minutes
        session.flush()
        result = kitchen.DefaultPrepTimeSet(menu_item_id=item.id, minutes=item.default_prep_minutes)
    return result


def update_line_status(
    session: Session,
    restaurant_id: UUID,
    line_id: UUID,
    update: kitchen.LineStatusUpdate,
) -> kitchen.LineStatusChange:
    with session.begin_nested() if session.in_transaction() else session.begin():
        _restaurant(session, restaurant_id)
        line = session.scalar(
            select(db.OrderItem)
            .where(
                db.OrderItem.restaurant_id == restaurant_id,
                db.OrderItem.id == line_id,
            )
            .with_for_update()
        )
        if line is None:
            raise ApiError(404, "order_line_not_found", "Order line was not found.")
        target = update.status.value
        if target != line.status:
            if {"queued": "preparing", "preparing": "ready", "ready": "served"}.get(
                line.status
            ) != target:
                raise ApiError(
                    409, "invalid_status_transition", "Cannot skip or reverse line status."
                )
            changed_at = datetime.now(UTC)
            session.add(
                db.OrderItemStatusEvent(
                    restaurant_id=restaurant_id,
                    order_item_id=line.id,
                    from_status=line.status,
                    to_status=target,
                    changed_at=changed_at,
                )
            )
            line.status = target
            line.status_changed_at = changed_at
            session.flush()
        result = kitchen.LineStatusChange(
            order_line_id=line.id, status=line.status, updated_at=line.status_changed_at
        )
    return result
