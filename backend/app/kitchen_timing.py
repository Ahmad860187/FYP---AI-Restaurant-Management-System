"""Start times so that an order's dishes are ready together (SCRUM-145).

Each dish's usual preparation time is the median of its recent started-to-ready times
(SCRUM-37 saves both). A dish with fewer than MIN_SAMPLES of them uses the head chef's
default, or FALLBACK_MINUTES when none is set, and is marked as an estimate.

The plan is computed on every queue read, so it always reflects the latest starts:
- a started dish is expected ready at its start time plus its usual time;
- a dish not started yet can be ready at the earliest now plus its usual time;
- the order's target is the latest of those, and each dish not started yet should
  start at the target minus its usual time.
A dish started late moves the target, so the other dishes' start times move with it
(AC2). Start times are advice only: nothing stops a cook starting earlier (AC4).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app import models as db

HISTORY_DAYS = 30
MIN_SAMPLES = 5
FALLBACK_MINUTES = 10


@dataclass(frozen=True)
class LinePlan:
    start_at: datetime | None
    estimated: bool


def usual_seconds(
    session: Session, restaurant_id: UUID, menu_item_ids: set[UUID], now: datetime
) -> dict[UUID, float]:
    """Median started-to-ready seconds per dish, only for dishes with enough history."""
    if not menu_item_ids:
        return {}
    started = aliased(db.OrderItemStatusEvent)
    ready = aliased(db.OrderItemStatusEvent)
    duration = func.extract("epoch", ready.changed_at - started.changed_at)
    rows = session.execute(
        select(
            db.OrderItem.menu_item_id,
            func.count(),
            func.percentile_cont(0.5).within_group(duration),
        )
        .join(
            started,
            (started.restaurant_id == db.OrderItem.restaurant_id)
            & (started.order_item_id == db.OrderItem.id)
            & (started.to_status == "preparing"),
        )
        .join(
            ready,
            (ready.restaurant_id == db.OrderItem.restaurant_id)
            & (ready.order_item_id == db.OrderItem.id)
            & (ready.to_status == "ready"),
        )
        .where(
            db.OrderItem.restaurant_id == restaurant_id,
            db.OrderItem.menu_item_id.in_(menu_item_ids),
            ready.changed_at >= now - timedelta(days=HISTORY_DAYS),
            ready.changed_at > started.changed_at,
        )
        .group_by(db.OrderItem.menu_item_id)
    )
    return {item: float(median) for item, count, median in rows if count >= MIN_SAMPLES}


def plan_orders(
    session: Session, restaurant_id: UUID, order_ids: set[UUID], now: datetime
) -> dict[UUID, LinePlan]:
    """A plan for every line of these orders, across all stations, keyed by line id."""
    if not order_ids:
        return {}
    lines = session.execute(
        select(
            db.OrderItem.id,
            db.OrderItem.order_id,
            db.OrderItem.status,
            db.OrderItem.status_changed_at,
            db.OrderItem.menu_item_id,
            db.MenuItem.default_prep_minutes,
        )
        .join(
            db.MenuItem,
            (db.MenuItem.restaurant_id == db.OrderItem.restaurant_id)
            & (db.MenuItem.id == db.OrderItem.menu_item_id),
        )
        .where(db.OrderItem.restaurant_id == restaurant_id, db.OrderItem.order_id.in_(order_ids))
    ).all()
    measured = usual_seconds(session, restaurant_id, {line.menu_item_id for line in lines}, now)

    plans: dict[UUID, LinePlan] = {}
    by_order: dict[UUID, list[tuple]] = {}
    for line in lines:
        estimated = line.menu_item_id not in measured
        seconds = (
            (line.default_prep_minutes or FALLBACK_MINUTES) * 60
            if estimated
            else measured[line.menu_item_id]
        )
        prep = timedelta(seconds=seconds)
        plans[line.id] = LinePlan(start_at=None, estimated=estimated)
        if line.status in ("queued", "preparing"):
            by_order.setdefault(line.order_id, []).append((line, prep, estimated))

    for open_lines in by_order.values():
        # status_changed_at is the start time of a line that is preparing.
        target = max(
            (line.status_changed_at if line.status == "preparing" else now) + prep
            for line, prep, _ in open_lines
        )
        for line, prep, estimated in open_lines:
            if line.status == "queued":
                plans[line.id] = LinePlan(start_at=target - prep, estimated=estimated)
    return plans
