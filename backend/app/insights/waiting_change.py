"""Explain changes in recorded order-to-served times (SCRUM-143)."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import and_, or_, select, true
from sqlalchemy.orm import Session

from app import models as db
from app.insights.change import MIN_CHANGE_PERCENT, MIN_ORDERS, MIN_SHARE_PERCENT, PeriodName
from app.schemas.insights import Measure, MetricRow
from app.schemas.orders import OrderChannel

if TYPE_CHECKING:
    from app.insights.metrics import Scope

_MICROSECOND = timedelta(microseconds=1)
_MICROSECONDS_PER_MINUTE = Decimal(60_000_000)
_CENT = Decimal("0.01")
_MIN_GROUP_ORDERS = 3
_MIN_GAP_SHARE = Decimal("0.15")
_CHANNELS = {"dine_in": "Dine-in", "takeaway": "Takeaway", "delivery": "Delivery"}
NOTES = [
    "Waiting time is measured from order placement to the first recorded served event for "
    "each order line. Lines without a valid served time are excluded.",
    "Each group is a weighted contribution to the difference in mean waiting time, "
    "relative to the earlier overall mean. The separate splits overlap and are not added together.",
    "Groups describe where the measured change occurred; staff are never compared or ranked.",
]


@dataclass(frozen=True)
class WaitSample:
    order_id: UUID
    id: UUID
    period: PeriodName
    channel: str
    placed_at: datetime
    served_at: datetime
    business_date: date
    display_number: int
    station_id: UUID
    station_name: str
    menu_item_id: UUID
    item_name: str
    hour_band: int

    @property
    def elapsed(self) -> int:
        """Exact elapsed microseconds; trim only when formatting a metric for display."""
        elapsed = self.served_at.astimezone(UTC) - self.placed_at.astimezone(UTC)
        return elapsed // _MICROSECOND

    def groups(self) -> dict[str, str]:
        end_hour = (self.hour_band + 2) % 24
        return {
            f"station:{self.station_id}": self.station_name,
            f"dish:{self.menu_item_id}": self.item_name,
            f"hour:{self.hour_band}": f"{self.hour_band:02d}:00-{end_hour:02d}:00",
            f"channel:{self.channel}": _CHANNELS[self.channel],
        }

    def matches(self, row_key: str) -> bool:
        return row_key == "total" or row_key in self.groups()


@dataclass
class WaitingChange:
    rows: list[MetricRow]
    samples: list[WaitSample]
    reason: str | None
    baseline: Decimal  # earlier overall mean, in microseconds
    period_counts: dict[PeriodName, int]

    @property
    def explained(self) -> bool:
        return len(self.rows) > 1

    def source_amount(self, sample: WaitSample, row_key: str) -> Decimal:
        """One line's share of the requested group's period value, in minutes."""
        baseline = Decimal(0) if row_key == "total" else self.baseline
        return (sample.elapsed - baseline) / (
            self.period_counts[sample.period] * _MICROSECONDS_PER_MINUTE
        )

    def evidence(
        self, contributor: str | None, timezone: ZoneInfo
    ) -> list[tuple[UUID, dict[str, Any]]]:
        records: list[tuple[UUID, dict[str, Any]]] = []
        for sample in self.samples:
            if contributor is not None and not sample.matches(contributor):
                continue
            values = {
                "period": sample.period,
                "order_id": sample.order_id,
                "display_number": sample.display_number,
                "channel": sample.channel,
                "business_date": sample.business_date,
                "created_at": sample.placed_at.astimezone(timezone).isoformat(),
                "served_at": sample.served_at.astimezone(timezone).isoformat(),
                "item_name": sample.item_name,
                "station_name": sample.station_name,
                "wait_minutes": format(Decimal(sample.elapsed) / _MICROSECONDS_PER_MINUTE, "f"),
                "unit": "minutes",
            }
            if contributor is not None:
                values["contributor_amount"] = format(self.source_amount(sample, contributor), "f")
            records.append((sample.id, values))
        return records


def _samples(
    session: Session, explained: "Scope", compared: "Scope", channel: OrderChannel | None
) -> list[WaitSample]:
    order, item, event, station = db.Order, db.OrderItem, db.OrderItemStatusEvent, db.KitchenStation
    served = (
        select(event.changed_at.label("served_at"))
        .where(
            event.restaurant_id == item.restaurant_id,
            event.order_item_id == item.id,
            event.to_status == "served",
            event.changed_at >= order.created_at,
        )
        .order_by(event.changed_at)
        .limit(1)
        .correlate(order, item)
        .lateral()
    )
    # For an incomplete window, both periods have the same time to collect served events.
    partial = explained.end == explained.today and explained.ends_at == explained.now

    def window(scope: "Scope"):
        return and_(
            order.business_date.between(scope.start, scope.end),
            order.created_at >= scope.starts_at,
            order.created_at < scope.ends_at,
            served.c.served_at <= (scope.ends_at if partial else explained.now),
        )

    statement = (
        select(
            order.id.label("order_id"),
            item.id,
            order.channel,
            order.created_at.label("placed_at"),
            served.c.served_at,
            order.business_date,
            order.display_number,
            item.station_id,
            station.name.label("station_name"),
            item.menu_item_id,
            item.item_name,
        )
        .select_from(order)
        .join(item, and_(item.restaurant_id == order.restaurant_id, item.order_id == order.id))
        .join(
            station,
            and_(station.restaurant_id == item.restaurant_id, station.id == item.station_id),
        )
        .join(served, true())
        .where(
            order.restaurant_id == explained.restaurant_id, or_(window(compared), window(explained))
        )
        .order_by(order.created_at, order.id, item.id)
    )
    if channel is not None:
        statement = statement.where(order.channel == channel.value)
    zone = ZoneInfo(explained.timezone)
    samples = []
    for line in session.execute(statement):
        hour = line.placed_at.astimezone(zone).hour
        period = "compared" if line.business_date <= compared.end else "explained"
        samples.append(WaitSample(**line._mapping, hour_band=hour - hour % 2, period=period))
    return samples


def _figure(name: str, value: Decimal, unit: str = "minutes") -> Measure:
    rounded = value.quantize(_CENT, rounding=ROUND_HALF_UP)
    return Measure(name=name, value=format(rounded if rounded else abs(rounded), "f"), unit=unit)


def _row(key: str, label: str, earlier: Decimal, latest: Decimal) -> MetricRow:
    return MetricRow(
        label=label,
        key=key,
        measures=[
            _figure("before", earlier),
            _figure("after", latest),
            _figure("change", latest - earlier),
        ],
    )


def explain(samples: list[WaitSample], limit: int) -> WaitingChange:
    """Find groups with a large, distinct contribution to the change in average wait."""
    before = [line for line in samples if line.period == "compared"]
    after = [line for line in samples if line.period == "explained"]
    counts: dict[PeriodName, int] = {"compared": len(before), "explained": len(after)}
    result = WaitingChange([], samples, None, Decimal(0), counts)
    if not before or not after:
        result.reason = "at least one period has no recorded order-to-served times"
        return result

    result.baseline = Decimal(sum(line.elapsed for line in before)) / len(before)
    earlier = result.baseline / _MICROSECONDS_PER_MINUTE
    latest = Decimal(sum(line.elapsed for line in after)) / (len(after) * _MICROSECONDS_PER_MINUTE)
    change = latest - earlier
    result.rows.append(_row("total", "Mean order-to-served time", earlier, latest))
    if min(len({line.order_id for line in period}) for period in (before, after)) < MIN_ORDERS:
        result.reason = f"fewer than {MIN_ORDERS} orders with served times in a period"
        return result
    if abs(change) * 100 < MIN_CHANGE_PERCENT * earlier:
        result.reason = f"a change under {MIN_CHANGE_PERCENT}%"
        return result
    if abs(change) < _CENT / 2:
        result.reason = "the change rounds to zero minutes"
        return result

    groups: dict[str, dict[PeriodName, list[WaitSample]]] = defaultdict(
        lambda: {"compared": [], "explained": []}
    )
    labels = {}
    for sample in samples:
        for key, label in sample.groups().items():
            groups[key][sample.period].append(sample)
            labels[key] = label
    ranked: dict[str, list[tuple[Decimal, MetricRow]]] = defaultdict(list)
    for key, parts in groups.items():
        old, new = parts["compared"], parts["explained"]
        if max(len({line.order_id for line in part}) for part in (old, new)) < _MIN_GROUP_ORDERS:
            continue
        old_value, new_value = (
            sum((result.source_amount(sample, key) for sample in part), Decimal(0))
            for part in (old, new)
        )
        share = (new_value - old_value) / change
        expected = (Decimal(len(old)) / len(before) + Decimal(len(new)) / len(after)) / 2
        # A large group that moved with the rest contributes approximately its usual share.
        if share * 100 < MIN_SHARE_PERCENT or share - expected < _MIN_GAP_SHARE:
            continue
        row = _row(key, labels[key], old_value, new_value)
        row.measures.append(_figure("share_of_change_percent", share * 100, "percent"))
        ranked[key.split(":", 1)[0]].append((share, row))
    for candidates in ranked.values():
        candidates.sort(key=lambda candidate: (-candidate[0], candidate[1].label, candidate[1].key))
        result.rows.extend(row for _, row in candidates[:limit])
    if len(result.rows) == 1:
        result.reason = "no station, dish, time of day or channel stands out"
    return result


def compare(
    session: Session,
    explained: "Scope",
    compared: "Scope",
    channel: OrderChannel | None,
    limit: int,
) -> WaitingChange:
    return explain(_samples(session, explained, compared, channel), limit)
