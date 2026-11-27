"""Single-process notification fan-out (ADR-0001); REST remains authoritative."""

import logging
from queue import Full, Queue
from threading import Lock
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as db
from app import ordering
from app.schemas.kitchen import LineStatusChangedEvent, TicketCreatedEvent


class StationHub:
    def __init__(self):
        self.lock = Lock()
        self.rooms: dict[tuple[UUID, UUID], set[Queue]] = {}

    def join(self, restaurant: UUID, station: UUID) -> Queue:
        queue = Queue(maxsize=100)
        with self.lock:
            self.rooms.setdefault((restaurant, station), set()).add(queue)
        return queue

    def leave(self, restaurant: UUID, station: UUID, queue: Queue) -> None:
        with self.lock:
            room = self.rooms.get((restaurant, station), set())
            room.discard(queue)
            if not room:
                self.rooms.pop((restaurant, station), None)

    def publish(self, restaurant: UUID, station: UUID, event: dict) -> None:
        with self.lock:
            for queue in self.rooms.get((restaurant, station), ()):
                try:
                    queue.put_nowait(event)
                except Full:
                    # Drop a notification, never an order. Clients reconcile over REST.
                    pass


hub = StationHub()


def order_created(session: Session, order) -> None:
    """Only called after successful creation commit, never on idempotent replay."""
    try:
        stations = set(
            session.scalars(
                select(db.OrderItem.station_id).where(
                    db.OrderItem.restaurant_id == order.restaurant_id,
                    db.OrderItem.order_id == order.id,
                )
            )
        )
        for station in stations:
            queue = ordering.get_station_queue(
                session, order.restaurant_id, station, order_id=order.id
            )
            ticket = next(t for t in queue.tickets if t.order_id == order.id)
            event = TicketCreatedEvent(
                type="ticket.created",
                event_id=uuid4(),
                occurred_at=order.created_at,
                restaurant_id=order.restaurant_id,
                station_id=station,
                ticket=ticket,
            )
            hub.publish(order.restaurant_id, station, event.model_dump(mode="json"))
    except Exception:
        logging.getLogger(__name__).exception(
            "Kitchen notification failed; REST reconciliation remains available"
        )


def line_changed(session: Session, restaurant: UUID, change) -> None:
    try:
        line = session.get(db.OrderItem, change.order_line_id)
        event = LineStatusChangedEvent(
            type="order_line.status_changed",
            event_id=uuid4(),
            occurred_at=change.updated_at,
            restaurant_id=restaurant,
            station_id=line.station_id,
            order_id=line.order_id,
            order_line_id=line.id,
            status=change.status,
        )
        hub.publish(restaurant, line.station_id, event.model_dump(mode="json"))
        if change.status == "preparing":
            # A start moves the order's other start times (SCRUM-145): tell the other
            # stations with open lines in the order, so their screens reload at once.
            others = set(
                session.scalars(
                    select(db.OrderItem.station_id).where(
                        db.OrderItem.restaurant_id == restaurant,
                        db.OrderItem.order_id == line.order_id,
                        db.OrderItem.status.in_(("queued", "preparing")),
                        db.OrderItem.station_id != line.station_id,
                    )
                )
            )
            for station in others:
                hub.publish(restaurant, station, event.model_dump(mode="json"))
    except Exception:
        logging.getLogger(__name__).exception(
            "Kitchen notification failed; REST reconciliation remains available"
        )
