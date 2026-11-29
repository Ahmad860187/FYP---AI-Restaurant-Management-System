"""Staff-recorded service requests and remakes for open dine-in bills."""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import bills
from app import models as db
from app.errors import ApiError
from app.schemas.alerts import IncidentKind

order, incident = db.Order, db.TableServiceIncident


def _balance():
    def total(model, amount):
        return (
            select(func.coalesce(func.sum(amount), 0))
            .where(model.restaurant_id == order.restaurant_id, model.order_id == order.id)
            .scalar_subquery()
        )

    items = total(db.OrderItem, db.OrderItem.unit_price * db.OrderItem.quantity)
    return (
        items
        - total(db.OrderDiscount, db.OrderDiscount.amount)
        - total(db.Payment, db.Payment.applied)
    )


def record(
    session: Session,
    restaurant: UUID,
    today: date,
    order_id: UUID,
    member_id: UUID,
    key: UUID,
    kind: IncidentKind,
) -> None:
    # Lock the bill like payments and discounts do, and check the balance after the lock.
    bill = bills.locked_order(session, restaurant, order_id)
    if bill.channel != "dine_in":
        raise ApiError(404, "table_order_not_found", "Dine-in order was not found.")
    lookup = select(incident).where(
        incident.restaurant_id == restaurant, incident.idempotency_key == key
    )
    existing = session.scalar(lookup)
    if existing is None:
        balance = session.scalar(select(_balance()).select_from(order).where(order.id == order_id))
        if bill.business_date != today or balance <= 0:
            raise ApiError(409, "table_order_closed", "The dine-in bill is no longer open.")
        inserted = session.scalar(
            insert(incident)
            .values(
                idempotency_key=key,
                restaurant_id=restaurant,
                order_id=order_id,
                recorded_by=member_id,
                kind=kind,
            )
            .on_conflict_do_nothing(
                index_elements=[incident.restaurant_id, incident.idempotency_key]
            )
            .returning(incident.id)
        )
        if inserted is not None:
            session.commit()
            return
        existing = session.scalar(lookup)
    if existing is None or (existing.order_id, existing.kind, existing.recorded_by) != (
        order_id,
        kind,
        member_id,
    ):
        raise ApiError(409, "idempotency_key_reused", "This key already recorded a table event.")
    session.commit()


def open_incidents(session: Session, restaurant: UUID, today: date):
    """Read events on still-open bills, including after the food has been served."""
    return session.execute(
        select(
            incident.id,
            incident.kind,
            incident.recorded_at,
            order.table_label,
            order.created_at.label("ordered_at"),
        )
        .join(
            order, (order.restaurant_id == incident.restaurant_id) & (order.id == incident.order_id)
        )
        .where(incident.restaurant_id == restaurant, order.business_date == today, _balance() > 0)
        .order_by(incident.recorded_at, incident.id)
    ).all()


def normal_counts(
    session: Session,
    restaurant: UUID,
    today: date,
    since: datetime,
    min_samples: int,
    percentile: float,
) -> dict[str, int]:
    # Before the first recorded event there was no telemetry. Start with conservative
    # defaults, then learn from completed dine-in bills, including zero-event bills.
    defaults = {"service_request": 1, "remake": 0}
    first = select(func.min(incident.recorded_at)).where(incident.restaurant_id == restaurant)
    samples = (
        select(
            *(
                func.count(incident.id).filter(incident.kind == kind).label(kind)
                for kind in defaults
            )
        )
        .select_from(order)
        .outerjoin(
            incident,
            (order.restaurant_id == incident.restaurant_id) & (order.id == incident.order_id),
        )
        .where(
            order.restaurant_id == restaurant,
            order.channel == "dine_in",
            order.business_date < today,
            order.created_at >= since,
            order.created_at >= first.scalar_subquery(),
            _balance() <= 0,
        )
        .group_by(order.id)
        .subquery()
    )
    counts = session.execute(
        select(
            func.count().label("samples"),
            *(
                func.percentile_disc(percentile).within_group(samples.c[kind]).label(kind)
                for kind in defaults
            ),
        )
    ).one()
    if counts.samples < min_samples:
        return defaults
    return {kind: max(floor, counts._mapping[kind]) for kind, floor in defaults.items()}
