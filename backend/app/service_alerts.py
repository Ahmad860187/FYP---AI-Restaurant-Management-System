"""Warn the manager on duty about a deteriorating table visit (SCRUM-105).

A visit is a dine-in table's orders in the current business day. It is deteriorating
when one of its lines has waited longer than the normal range for that dish: the 90th
percentile of its order-to-served times over the last LOOKBACK_DAYS, once the dish has
MIN_SAMPLES served orders. Dishes without enough history are not judged.

Detection runs whenever the alerts are read, under a lock per restaurant and business
day so overlapping checks cannot both warn. A table's current visit runs back from its
open lines through every earlier line that was still open when a later one was ordered,
so a second course belongs to the same visit; once all its lines were served, the next
order starts a new visit. A table is already warned when its latest warning came at or
after the start of its current visit; a later party at the same table is warned again.
A warning is about the visit's line furthest beyond its range, with one suggested action.
Minutes are compared as shown: a line is beyond its range only when its whole minutes
waited exceed the range rounded up.

So the manager is not flooded (SCRUM-106), warnings are capped at MAX_TABLE_WARNINGS
per service (a business day), worst first; the lock makes the cap hold across
overlapping checks. When at least SLOW_MIN_TABLES tables, and at least half of the open
tables that can be judged, are deteriorating at once, the whole restaurant is slow: one
service-wide note is recorded (once per business day) instead of a warning per table.
The note is shown only while a check still finds the restaurant slow, with that check's
figures, and no table warning is added meanwhile.

Only waiting time is measured: the product does not record guest service requests or
remakes yet, so those signals cannot be judged.
"""

from datetime import datetime, timedelta
from math import ceil
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import models as db
from app.errors import ApiError
from app.schemas.alerts import AlertAction, ServiceAlerts, ServiceNote, TableAlert

LOOKBACK_DAYS = 30
MIN_SAMPLES = 20
NORMAL_PERCENTILE = 0.9
MAX_TABLE_WARNINGS = 5
SLOW_MIN_TABLES = 3

_LOCK = text("SELECT pg_advisory_xact_lock(155105, hashtext(:restaurant || ':' || :today))")

_TODAY = text(
    f"""
    SELECT ((now() AT TIME ZONE timezone)
            - interval '{db.BUSINESS_DAY_ROLLOVER_HOURS} hours')::date
    FROM restaurants WHERE id = :restaurant
    """
)

_OPEN_LINES = text(
    """
    SELECT item.id, item.menu_item_id, item.item_name, item.status, orders.table_label,
           orders.created_at AS ordered_at, station.name AS station_name
    FROM order_items item
    JOIN orders ON orders.restaurant_id = item.restaurant_id AND orders.id = item.order_id
    JOIN kitchen_stations station
      ON station.restaurant_id = item.restaurant_id AND station.id = item.station_id
    WHERE item.restaurant_id = :restaurant
      AND orders.business_date = :today
      AND orders.channel = 'dine_in'
      AND item.status <> 'served'
    ORDER BY orders.created_at, item.id
    """
)

_TABLE_LINES = text(
    """
    SELECT orders.table_label, orders.created_at AS ordered_at, served.changed_at AS served_at
    FROM order_items item
    JOIN orders ON orders.restaurant_id = item.restaurant_id AND orders.id = item.order_id
    LEFT JOIN order_item_status_events served
      ON served.restaurant_id = item.restaurant_id
     AND served.order_item_id = item.id
     AND served.to_status = 'served'
    WHERE item.restaurant_id = :restaurant
      AND orders.business_date = :today
      AND orders.channel = 'dine_in'
      AND orders.table_label = ANY(:tables)
    """
)


def _visit_starts(session: Session, restaurant_id: UUID, today, lines) -> dict[str, datetime]:
    """When each open table's current visit began: walk back from its oldest open line
    through every line that was still being served when a later line was ordered."""
    starts: dict[str, datetime] = {}
    for line in lines:
        starts[line.table_label] = min(
            starts.get(line.table_label, line.ordered_at), line.ordered_at
        )
    history: dict[str, list] = {}
    for row in session.execute(
        _TABLE_LINES, {"restaurant": restaurant_id, "today": today, "tables": list(starts)}
    ):
        if row.served_at is not None:
            history.setdefault(row.table_label, []).append(row)
    for table, rows in history.items():
        moved = True
        while moved:
            moved = False
            for row in rows:
                if row.ordered_at < starts[table] < row.served_at:
                    starts[table] = row.ordered_at
                    moved = True
    return starts


_NORMAL = text(
    """
    SELECT item.menu_item_id,
           COUNT(*) AS samples,
           percentile_cont(:percentile) WITHIN GROUP (
               ORDER BY EXTRACT(EPOCH FROM served.changed_at - orders.created_at)
           ) AS seconds
    FROM order_items item
    JOIN orders ON orders.restaurant_id = item.restaurant_id AND orders.id = item.order_id
    JOIN order_item_status_events served
      ON served.restaurant_id = item.restaurant_id
     AND served.order_item_id = item.id
     AND served.to_status = 'served'
    WHERE item.restaurant_id = :restaurant
      AND item.menu_item_id = ANY(:items)
      AND served.changed_at >= :since
    GROUP BY item.menu_item_id
    """
)


def record_action(
    session: Session,
    restaurant_id: UUID,
    alert_id: UUID,
    action: AlertAction,
    staff_user_id: UUID,
    now: datetime,
) -> TableAlert:
    """Attach the manager's action to the visit's warning (SCRUM-107). A second tap, or
    a second manager, keeps the first record, so a double tap is safe.
    """
    alert = session.scalar(
        select(db.ServiceAlert)
        .where(db.ServiceAlert.restaurant_id == restaurant_id, db.ServiceAlert.id == alert_id)
        .with_for_update()
    )
    if alert is None:
        raise ApiError(404, "alert_not_found", "Alert was not found.")
    if alert.action is None:
        alert.action = action.action
        alert.acted_at = now
        alert.acted_by = staff_user_id
    session.commit()
    return TableAlert.model_validate(alert, from_attributes=True)


def check_tables(session: Session, restaurant_id: UUID, now: datetime) -> ServiceAlerts:
    today = session.execute(_TODAY, {"restaurant": restaurant_id}).scalar_one()
    # One check at a time per restaurant and day: read, decide and insert under the lock.
    session.execute(_LOCK, {"restaurant": str(restaurant_id), "today": today.isoformat()})
    lines = session.execute(_OPEN_LINES, {"restaurant": restaurant_id, "today": today}).all()
    normal = {
        row.menu_item_id: float(row.seconds)
        for row in session.execute(
            _NORMAL,
            {
                "restaurant": restaurant_id,
                "items": list({line.menu_item_id for line in lines}),
                "since": now - timedelta(days=LOOKBACK_DAYS),
                "percentile": NORMAL_PERCENTILE,
            },
        )
        if row.samples >= MIN_SAMPLES
    }

    visit_start = _visit_starts(session, restaurant_id, today, lines)
    last_warned = dict(
        session.execute(
            select(db.ServiceAlert.table_label, func.max(db.ServiceAlert.detected_at))
            .where(
                db.ServiceAlert.restaurant_id == restaurant_id,
                db.ServiceAlert.business_date == today,
            )
            .group_by(db.ServiceAlert.table_label)
        ).all()
    )

    worst: dict[str, tuple[float, object, int, int]] = {}
    judged: set[str] = set()
    for line in lines:
        usual = normal.get(line.menu_item_id)
        if usual is None:
            continue
        judged.add(line.table_label)
        waited = (now - line.ordered_at).total_seconds()
        usual_minutes, waited_minutes = max(1, ceil(usual / 60)), int(waited // 60)
        if waited_minutes <= usual_minutes:
            continue
        beyond = waited - usual
        if line.table_label not in worst or beyond > worst[line.table_label][0]:
            worst[line.table_label] = (beyond, line, waited_minutes, usual_minutes)

    # Visits that still need their warning (a visit already warned is not counted again).
    new = sorted(
        (
            (table, entry)
            for table, entry in worst.items()
            if not (table in last_warned and last_warned[table] >= visit_start[table])
        ),
        key=lambda item: -item[1][0],
    )
    slow = len(worst) >= SLOW_MIN_TABLES and 2 * len(worst) >= len(judged)
    if slow:
        session.execute(
            insert(db.ServiceWideNote)
            .values(
                restaurant_id=restaurant_id,
                business_date=today,
                detected_at=now,
                slow_tables=len(worst),
                open_tables=len(judged),
            )
            .on_conflict_do_nothing(index_elements=["restaurant_id", "business_date"])
        )
        to_send = []
    else:
        sent = session.scalar(
            select(func.count())
            .select_from(db.ServiceAlert)
            .where(
                db.ServiceAlert.restaurant_id == restaurant_id,
                db.ServiceAlert.business_date == today,
            )
        )
        to_send = new[: max(0, MAX_TABLE_WARNINGS - sent)]

    for _, (_, line, waited_minutes, usual_minutes) in to_send:
        session.execute(
            insert(db.ServiceAlert)
            .values(
                restaurant_id=restaurant_id,
                business_date=today,
                table_label=line.table_label,
                detected_at=now,
                order_item_id=line.id,
                item_name=line.item_name,
                station_name=line.station_name,
                waited_minutes=waited_minutes,
                usual_minutes=usual_minutes,
                suggestion="serve_ready" if line.status == "ready" else "check_station",
            )
            .on_conflict_do_nothing(index_elements=["restaurant_id", "order_item_id"])
        )
    session.commit()

    alerts = session.scalars(
        select(db.ServiceAlert)
        .where(
            db.ServiceAlert.restaurant_id == restaurant_id, db.ServiceAlert.business_date == today
        )
        .order_by(db.ServiceAlert.detected_at.desc(), db.ServiceAlert.id)
    ).all()
    noted_at = (
        session.scalar(
            select(db.ServiceWideNote.detected_at).where(
                db.ServiceWideNote.restaurant_id == restaurant_id,
                db.ServiceWideNote.business_date == today,
            )
        )
        if slow
        else None
    )
    return ServiceAlerts(
        business_date=today.isoformat(),
        alerts=[TableAlert.model_validate(alert, from_attributes=True) for alert in alerts],
        learning=bool(lines) and not normal,
        service_note=(
            ServiceNote(detected_at=noted_at, slow_tables=len(worst), open_tables=len(judged))
            if slow
            else None
        ),
        not_notified=len(new) - len(to_send),
    )
