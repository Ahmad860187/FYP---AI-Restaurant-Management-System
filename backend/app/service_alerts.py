"""Detect deteriorating table visits and deliver capped warnings to one manager."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from math import ceil
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import models as db
from app import table_incidents
from app.errors import ApiError
from app.permissions import SCHEDULE_MANAGE
from app.schemas.alerts import AlertAction, ServiceAlerts, ServiceNote, TableAlert
from app.service_periods import daypart_windows

LOOKBACK_DAYS = 30
MIN_SAMPLES = 20
NORMAL_PERCENTILE = 0.9
MAX_TABLE_WARNINGS = 5
SLOW_MIN_TABLES = 3
MANAGER_GRANTS = ("orders.read", "kitchen.read", SCHEDULE_MANAGE)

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
    SELECT orders.table_label, orders.created_at AS ordered_at, served.changed_at AS served_at,
           item.status <> 'served' AS is_open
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


def _visit_starts(session: Session, restaurant_id: UUID, today: date, tables: set[str]):
    """Walk back from each table's latest order through overlapping food service."""
    if not tables:
        return {}
    history = defaultdict(list)
    for row in session.execute(
        _TABLE_LINES, {"restaurant": restaurant_id, "today": today, "tables": list(tables)}
    ):
        history[row.table_label].append(row)
    starts = {}
    for table, rows in history.items():
        start = max(row.ordered_at for row in rows)
        for row in sorted(rows, key=lambda row: row.ordered_at, reverse=True):
            if row.ordered_at < start and (
                row.is_open or (row.served_at and row.served_at > start)
            ):
                start = row.ordered_at
        starts[table] = start
    return starts


def business_date(session: Session, restaurant: UUID) -> date:
    return session.execute(_TODAY, {"restaurant": restaurant}).scalar_one()


def on_duty_manager(session: Session, restaurant: UUID, now: datetime) -> UUID | None:
    """The longest continuously clocked-in eligible manager receives the alerts."""
    punch, member, role, user = db.StaffClockEntry, db.StaffMember, db.StaffRole, db.StaffUser
    return session.scalar(
        select(member.id)
        .join(punch, (punch.restaurant_id == member.restaurant_id) & (punch.member_id == member.id))
        .join(user, user.id == member.user_id)
        .outerjoin(role, (role.restaurant_id == member.restaurant_id) & (role.id == member.role_id))
        .where(
            member.restaurant_id == restaurant,
            member.active,
            user.active,
            or_(member.is_owner, role.permissions.contains(list(MANAGER_GRANTS))),
            punch.starts_at <= now,
            punch.ends_at.is_(None),
        )
        .order_by(punch.starts_at, member.id)
        .limit(1)
        .with_for_update(read=True, of=punch)
    )


def _visible_to(member_id: UUID, user_id: UUID):
    alert = db.ServiceAlert
    # An outstanding warning stays available to the next manager at handoff.
    return or_(
        alert.recipient_id == member_id,
        alert.recipient_id.is_(None),
        alert.action.is_(None),
        alert.acted_by == user_id,
    )


@dataclass
class Warning:
    severity: float
    kind: str
    facts: dict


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
    member_id: UUID,
    now: datetime,
) -> TableAlert:
    """Attach the manager's action to the visit's warning (SCRUM-107). A second tap, or
    a second manager, keeps the first record, so a double tap is safe.
    """
    manager = on_duty_manager(session, restaurant_id, now)
    if manager is not None and manager != member_id:
        raise ApiError(403, "manager_off_duty", "Only the on-duty manager can record an action.")
    alert = session.scalar(
        select(db.ServiceAlert)
        .where(
            db.ServiceAlert.restaurant_id == restaurant_id,
            db.ServiceAlert.id == alert_id,
            _visible_to(member_id, staff_user_id),
        )
        .with_for_update()
    )
    if alert is None:
        raise ApiError(404, "alert_not_found", "Alert was not found.")
    if alert.action is None:
        if action.action not in {alert.suggestion, "other"}:
            raise ApiError(422, "invalid_alert_action", "Choose the suggested action or other.")
        alert.action = action.action
        alert.acted_at = now
        alert.acted_by = staff_user_id
    session.commit()
    return TableAlert.model_validate(alert, from_attributes=True)


def check_tables(
    session: Session, restaurant_id: UUID, member_id: UUID, user_id: UUID
) -> ServiceAlerts:
    timezone = session.execute(
        select(db.Restaurant.timezone).where(db.Restaurant.id == restaurant_id)
    ).scalar_one()
    zone = ZoneInfo(timezone)
    # Use the app clock for the whole check so tests can freeze a service boundary.
    now = datetime.now(UTC)
    local_now = now.astimezone(zone)
    today = (local_now - timedelta(hours=db.BUSINESS_DAY_ROLLOVER_HOURS)).date()
    # One check at a time per restaurant and day: read, decide and insert under the lock.
    session.execute(_LOCK, {"restaurant": str(restaurant_id), "today": today.isoformat()})
    manager = on_duty_manager(session, restaurant_id, now)
    if manager is not None and manager != member_id:
        return ServiceAlerts(
            business_date=today.isoformat(), on_duty=False, alerts=[], learning=False
        )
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

    incidents = table_incidents.open_incidents(session, restaurant_id, today)
    visit_start = _visit_starts(
        session, restaurant_id, today, {row.table_label for row in [*lines, *incidents]}
    )
    # An incident on an unpaid earlier course is still part of the visit after
    # its food was served. Keep its order inside the warning's deduplication window.
    for event in incidents:
        table = event.table_label
        visit_start[table] = min(visit_start.get(table, event.ordered_at), event.ordered_at)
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

    waits: dict[str, Warning] = {}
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
        if line.table_label not in waits or beyond > waits[line.table_label].severity:
            waits[line.table_label] = Warning(
                severity=beyond,
                kind="wait",
                facts={
                    "order_item_id": line.id,
                    "item_name": line.item_name,
                    "station_name": line.station_name,
                    "waited_minutes": waited_minutes,
                    "usual_minutes": usual_minutes,
                    "suggestion": "serve_ready" if line.status == "ready" else "check_station",
                },
            )

    # Keep the existing kitchen-slowdown summary about waits. Other problems still
    # deserve an individual recommendation, subject to the same service cap.
    slow = len(waits) >= SLOW_MIN_TABLES and 2 * len(waits) >= len(judged)
    worst = waits.copy()
    if incidents:
        counts = table_incidents.normal_counts(
            session,
            restaurant_id,
            today,
            now - timedelta(days=LOOKBACK_DAYS),
            MIN_SAMPLES,
            NORMAL_PERCENTILE,
        )
        grouped = defaultdict(list)
        for event in incidents:
            grouped[event.table_label, event.kind].append(event)
        # On equal excess counts, prioritize remakes over service requests. Both
        # take precedence over waits when describing a visit with several problems.
        for (table, kind), events in grouped.items():
            usual = counts[kind]
            severity = len(events) - usual
            if severity <= 0:
                continue
            prior = worst.get(table)
            if (
                prior
                and prior.kind != "wait"
                and (prior.severity, prior.kind == "remake") >= (severity, kind == "remake")
            ):
                continue
            worst[table] = Warning(
                severity=severity,
                kind=kind,
                facts={
                    "incident_id": events[-1].id,
                    "incident_count": len(events),
                    "usual_count": usual,
                    "suggestion": "check_guest" if kind == "service_request" else "confirm_remake",
                },
            )

    # Visits that still need their warning (a visit already warned is not counted again).
    new = sorted(
        (
            (table, entry)
            for table, entry in worst.items()
            if not (table in last_warned and last_warned[table] >= visit_start[table])
        ),
        key=lambda item: (item[1].kind == "wait", -item[1].severity, item[0]),
    )
    if slow:
        session.execute(
            insert(db.ServiceWideNote)
            .values(
                restaurant_id=restaurant_id,
                business_date=today,
                detected_at=now,
                slow_tables=len(waits),
                open_tables=len(judged),
            )
            .on_conflict_do_nothing(index_elements=["restaurant_id", "business_date"])
        )

    service_start, service_end = next(
        (start, end)
        for start, end in daypart_windows(today, zone).values()
        if start <= local_now < end
    )
    sent = session.scalar(
        select(func.count())
        .select_from(db.ServiceAlert)
        .where(
            db.ServiceAlert.restaurant_id == restaurant_id,
            db.ServiceAlert.business_date == today,
            db.ServiceAlert.detected_at >= service_start,
            db.ServiceAlert.detected_at < service_end,
        )
    )
    to_send = [(table, entry) for table, entry in new if not slow or entry.kind != "wait"][
        : max(0, MAX_TABLE_WARNINGS - sent)
    ]
    for table, entry in to_send:
        session.execute(
            insert(db.ServiceAlert)
            .values(
                restaurant_id=restaurant_id,
                business_date=today,
                table_label=table,
                detected_at=now,
                recipient_id=manager,
                kind=entry.kind,
                **entry.facts,
            )
            .on_conflict_do_nothing(index_elements=["restaurant_id", "order_item_id"])
        )
    session.commit()

    alerts = session.scalars(
        select(db.ServiceAlert)
        .where(
            db.ServiceAlert.restaurant_id == restaurant_id,
            db.ServiceAlert.business_date == today,
            _visible_to(member_id, user_id),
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
        on_duty=True,
        alerts=[TableAlert.model_validate(alert, from_attributes=True) for alert in alerts],
        learning=bool(lines) and not normal,
        service_note=(
            ServiceNote(detected_at=noted_at, slow_tables=len(waits), open_tables=len(judged))
            if slow
            else None
        ),
        not_notified=len(new) - len(to_send),
    )
