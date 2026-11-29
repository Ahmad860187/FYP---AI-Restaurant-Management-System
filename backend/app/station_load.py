"""Warn when a kitchen station has more open items than it normally handles (SCRUM-108).

A station's normal level is measured from its own history: over the last LOOKBACK_DAYS,
each time a line reached the station, how many of its lines were open (arrived, not yet
ready) counting that one. The normal level is the NORMAL_PERCENTILE of those counts (an
actual count, never a fraction), so ordinary busy moments do not raise a warning. A
station with fewer than MIN_ARRIVALS finished lines in that window has too little timing
data: it raises no warning and says it is still learning (AC2).

The expected delay follows Little's law: at its normal level the station finishes about
`normal / turnaround` lines per minute, where turnaround is its median arrival-to-ready
time. The extra lines therefore add about `(open - normal) * turnaround / normal` minutes.
"""

from datetime import datetime, timedelta
from math import ceil
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app import models as db
from app.schemas.kitchen import StationLoad

LOOKBACK_DAYS = 30
MIN_ARRIVALS = 50
NORMAL_PERCENTILE = 0.9

_HISTORY = text(
    """
    WITH finished AS (
        SELECT item.station_id, item.created_at AS arrived, ready.changed_at AS ready
        FROM order_items item
        JOIN order_item_status_events ready
          ON ready.restaurant_id = item.restaurant_id
         AND ready.order_item_id = item.id
         AND ready.to_status = 'ready'
        WHERE item.restaurant_id = :restaurant
          AND item.created_at >= :since
          AND ready.changed_at > item.created_at
    ),
    moves AS (
        SELECT station_id, arrived AS at, 1 AS delta FROM finished
        UNION ALL
        SELECT station_id, ready AS at, -1 AS delta FROM finished
    ),
    levels AS (
        SELECT station_id, delta,
               SUM(delta) OVER (
                   -- A line finishing as another arrives is no longer open.
                   PARTITION BY station_id ORDER BY at, delta
                   ROWS UNBOUNDED PRECEDING
               ) AS level
        FROM moves
    ),
    normal AS (
        SELECT station_id,
               COUNT(*) AS arrivals,
               percentile_disc(:percentile) WITHIN GROUP (ORDER BY level) AS level
        FROM levels
        WHERE delta = 1
        GROUP BY station_id
    ),
    turnaround AS (
        SELECT station_id,
               percentile_cont(0.5) WITHIN GROUP (
                   ORDER BY EXTRACT(EPOCH FROM ready - arrived)
               ) AS seconds
        FROM finished
        GROUP BY station_id
    )
    SELECT normal.station_id, normal.arrivals, normal.level, turnaround.seconds
    FROM normal JOIN turnaround USING (station_id)
    """
)

_OPEN = text(
    """
    SELECT item.station_id, orders.channel, orders.table_label, orders.display_number
    FROM order_items item
    JOIN orders ON orders.restaurant_id = item.restaurant_id AND orders.id = item.order_id
    JOIN restaurants ON restaurants.id = item.restaurant_id
    WHERE item.restaurant_id = :restaurant AND item.status IN ('queued', 'preparing')
      -- Today's business day only: a ticket nobody bumped yesterday is not load now.
      AND orders.business_date = ((now() AT TIME ZONE restaurants.timezone)
                                  - make_interval(hours => :rollover))::date
    ORDER BY orders.created_at, orders.id
    """
)


def station_loads(session: Session, restaurant_id: UUID, now: datetime) -> list[StationLoad]:
    stations = session.scalars(
        select(db.KitchenStation).where(db.KitchenStation.restaurant_id == restaurant_id)
    ).all()
    history = {
        row.station_id: row
        for row in session.execute(
            _HISTORY,
            {
                "restaurant": restaurant_id,
                "since": now - timedelta(days=LOOKBACK_DAYS),
                "percentile": NORMAL_PERCENTILE,
            },
        )
    }
    open_lines: dict[UUID, list] = {}
    for row in session.execute(
        _OPEN, {"restaurant": restaurant_id, "rollover": db.BUSINESS_DAY_ROLLOVER_HOURS}
    ):
        open_lines.setdefault(row.station_id, []).append(row)

    loads = []
    for station in sorted(stations, key=lambda s: (s.name, s.id)):
        lines = open_lines.get(station.id, [])
        tables: list[str] = []
        for line in lines:
            label = line.table_label if line.channel == "dine_in" else f"#{line.display_number}"
            if label not in tables:
                tables.append(label)
        measured = history.get(station.id)
        if measured is None or measured.arrivals < MIN_ARRIVALS:
            loads.append(
                StationLoad(
                    station_id=station.id,
                    name=station.name,
                    state="learning",
                    open_items=len(lines),
                    tables=tables,
                )
            )
            continue
        normal = max(float(measured.level), 1.0)
        overloaded = len(lines) > normal
        delay = (
            ceil((len(lines) - normal) * float(measured.seconds) / normal / 60)
            if overloaded
            else None
        )
        loads.append(
            StationLoad(
                station_id=station.id,
                name=station.name,
                state="overloaded" if overloaded else "normal",
                open_items=len(lines),
                normal_items=round(normal, 1),
                tables=tables if overloaded else [],
                expected_delay_minutes=delay,
            )
        )
    return loads
