"""Evidence-backed candidates for the owner's daily action list (SCRUM-148)."""

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Literal, TypedDict
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as db
from app.insights import daily_findings, margin_losers, metrics, prep_suggestions, price_suggestion
from app.schemas.suggestions import SuggestionPriceChange
from app.service_periods import daypart_windows

Kind = Literal["sales", "cost", "prep", "service"]
Fact = Decimal | str | int | None
_LABELS = {
    "businessDate": "Business date",
    "hour": "Hour",
    "observedSales": "Observed net sales",
    "typicalSales": "Typical net sales",
    "contributor": "Recorded contributor",
    "salesWindow": "Sales window",
    "portionsSold": "Portions sold",
    "marginLost": "Margin lost per portion",
    "earlierCost": "Earlier ingredient cost",
    "laterCost": "Later ingredient cost",
    "prepTarget": "Prep target",
    "comparableDays": "Comparable days",
    "soldOutDays": "Sold-out days excluded",
    "bookings": "Bookings included",
    "table": "Table",
    "dish": "Dish",
    "station": "Station",
    "waitMinutes": "Wait at detection (minutes)",
    "usualMinutes": "Usual upper bound (minutes)",
    "detectedAt": "Detected at",
}


class EvidenceDetail(TypedDict):
    label_key: str
    label: str
    value: str


class Evidence(TypedDict):
    summary_key: str
    summary: str
    details: list[EvidenceDetail]
    source: dict[str, str]


@dataclass(frozen=True)
class Candidate:
    kind: Kind
    subject: str
    title: str
    effect_amount: Decimal
    effect_unit: str
    fingerprint: str
    evidence: Evidence
    title_key: str
    title_params: dict[str, str | int]
    price_change: SuggestionPriceChange | None = None


def _candidate(
    kind: Kind,
    subject: str,
    title: str,
    amount: Decimal,
    unit: str,
    summary: str,
    details: dict[str, Fact],
    source: dict[str, str],
    facts: list[Fact],
    *,
    title_key: str,
    title_params: dict[str, str | int],
    summary_key: str,
    price_change: SuggestionPriceChange | None = None,
    include_effect_in_fingerprint: bool = True,
) -> Candidate:
    # Use the action and its underlying facts. Merely changing the render date or label
    # should never bring back the same declined opportunity.
    effect = [amount] if include_effect_in_fingerprint else []
    parts = [kind, subject, *effect, unit, *facts]
    serialized = json.dumps(
        [str(value.normalize()) if isinstance(value, Decimal) else value for value in parts],
        separators=(",", ":"),
    )
    return Candidate(
        kind=kind,
        subject=subject,
        title=title,
        title_key=title_key,
        title_params=title_params,
        effect_amount=amount,
        effect_unit=unit,
        fingerprint=sha256(serialized.encode()).hexdigest(),
        price_change=price_change,
        evidence={
            "summary": summary,
            "summary_key": summary_key,
            "details": [
                {
                    "label": _LABELS[label],
                    "label_key": label,
                    "value": format(value, "f") if isinstance(value, Decimal) else str(value),
                }
                for label, value in details.items()
                if value is not None
            ],
            "source": source,
        },
    )


def _sales(report: daily_findings.DailyFindings) -> list[Candidate]:
    if report.status != "unusual":
        return []
    candidates = []
    for finding in report.findings:
        if finding.difference >= 0 or not finding.history:
            continue
        hour = f"{finding.hour:02d}:00–{(finding.hour + 1) % 24:02d}:00"
        day = report.business_date.isoformat()
        cause = finding.cause
        candidates.append(
            _candidate(
                "sales",
                str(finding.hour),
                f"Review the sales shortfall at {hour}",
                -finding.difference,
                report.currency.value,
                "Potential net sales if this hour returns to its recorded baseline.",
                {
                    "businessDate": day,
                    "hour": hour,
                    "observedSales": finding.observed,
                    "typicalSales": finding.expected,
                    "contributor": cause.label if cause else None,
                },
                {
                    "type": "sales",
                    "business_date": day,
                    "hour": str(finding.hour),
                    "path": (
                        f"/insights/brief/daily-sales-evidence?business_date={day}"
                        f"&hour={finding.hour}"
                    ),
                },
                [
                    finding.observed,
                    finding.expected,
                    finding.lower,
                    finding.upper,
                    cause.contributor_key if cause else None,
                    cause.change if cause else None,
                    *[sample.net_sales for sample in finding.history],
                ],
                title_key="sales",
                title_params={"hour": hour},
                summary_key="sales",
            )
        )
    return sorted(candidates, key=lambda item: (-item.effect_amount, item.subject))


def price_review_dates(today: date) -> tuple[date, date]:
    """The completed business days used for the card and its price approval."""
    return today - timedelta(days=7), today - timedelta(days=1)


def _costs(session: Session, tenant: UUID, today: date, timezone: str) -> list[Candidate]:
    start, end = price_review_dates(today)
    starts_at, ends_at = metrics.business_window(session, start, end, timezone)
    report = margin_losers.report(session, tenant, start, end, starts_at, ends_at)
    if not report.ranked:
        return []
    current = margin_losers.report(
        session, tenant, start, end, starts_at, ends_at, compare_now=True
    ).computed
    results = []
    for dish in report.ranked[:50]:
        item_id = str(dish.menu_item_id)
        live = current.get(dish.menu_item_id)
        proposal = None
        amount = dish.margin_lost
        if live and live.margin_lost_per_dish > 0:
            proposed = price_suggestion.recommended_price(live)
            if proposed <= Decimal("999999999999.99"):
                proposal = SuggestionPriceChange(
                    current_price=f"{live.price_end:.2f}",
                    proposed_price=f"{proposed:.2f}",
                    currency=report.currency,
                )
                amount = (proposed - live.price_end) * dish.units_sold
        latest = live if live is not None else dish
        results.append(
            _candidate(
                "cost",
                item_id,
                f"Review the margin on {dish.name}",
                amount,
                report.currency,
                (
                    "Potential margin recovered with the proposed price at the same volume."
                    if proposal
                    else (
                        "Potential margin recovered by restoring the prior margin "
                        "at the same volume."
                    )
                ),
                {
                    "salesWindow": f"{start} – {end}",
                    "portionsSold": dish.units_sold,
                    "marginLost": dish.margin_lost_per_dish,
                    "earlierCost": dish.cost_start,
                    "laterCost": dish.cost_end,
                },
                {
                    "type": "margin",
                    "menu_item_id": item_id,
                    "start_date": start.isoformat(),
                    "end_date": end.isoformat(),
                    "path": f"/insights/margin-losers?start_date={start}&end_date={end}&limit=50",
                },
                [
                    latest.cost_end,
                    latest.price_end,
                    proposal.proposed_price if proposal else None,
                    *sorted(str(change.id) for change, _ in latest.changes),
                ],
                title_key="margin",
                title_params={"dish": dish.name},
                summary_key="price" if proposal else "margin",
                price_change=proposal,
                include_effect_in_fingerprint=False,
            )
        )
    return results


def _prep(plan: prep_suggestions.PrepPlan, now: datetime) -> list[Candidate]:
    windows = daypart_windows(plan.business_date, ZoneInfo(plan.timezone))
    day = plan.business_date.isoformat()
    as_of = plan.today.isoformat()
    candidates = []
    for row in plan.rows:
        cost = row.waste_per_extra_portion
        if cost is None or cost <= 0:
            continue
        for part, (_, ends_at) in windows.items():
            quantity = getattr(row, part)
            basis = row.basis[part]
            if not quantity or ends_at <= now:
                continue
            item_id = str(row.item_id)
            candidates.append(
                _candidate(
                    "prep",
                    f"{item_id}:{part}",
                    f"Plan {quantity} portions of {row.item} for {part}",
                    cost,
                    plan.currency,
                    "Ingredient cost avoided for each extra portion not made.",
                    {
                        "prepTarget": quantity,
                        "comparableDays": len(basis.dates),
                        "soldOutDays": len(basis.sold_out_dates),
                        "bookings": 0,
                    },
                    {
                        "type": "prep",
                        "item_id": item_id,
                        "part": part,
                        "business_date": day,
                        "as_of": as_of,
                        "path": (
                            f"/insights/prep-suggestions/evidence?business_date={day}&as_of={as_of}"
                            f"&item_id={item_id}&part={part}&bookings=0"
                        ),
                    },
                    [quantity, len(basis.dates), len(basis.sold_out_dates)],
                    title_key="prep",
                    title_params={"quantity": quantity, "dish": row.item, "part": part},
                    summary_key="prep",
                )
            )
    return sorted(candidates, key=lambda item: (-item.effect_amount, item.subject))


def _service(session: Session, tenant: UUID, today: date) -> list[Candidate]:
    alert, line = db.ServiceAlert, db.OrderItem
    rows = session.execute(
        select(alert, line.order_id, line.status)
        .join(line, (line.restaurant_id == alert.restaurant_id) & (line.id == alert.order_item_id))
        .where(
            alert.restaurant_id == tenant,
            alert.business_date == today,
            alert.action.is_(None),
            alert.waited_minutes > alert.usual_minutes,
            line.status != "served",
        )
        .order_by((alert.waited_minutes - alert.usual_minutes).desc(), alert.id)
    )
    candidates = []
    for warning, order_id, status in rows:
        action = "Serve" if status == "ready" else "Check"
        candidates.append(
            _candidate(
                "service",
                str(warning.id),
                f"{action} {warning.item_name} at table {warning.table_label}",
                Decimal(warning.waited_minutes - warning.usual_minutes),
                "minutes",
                "Delay above the recorded usual range at detection, used as the recovery target.",
                {
                    "table": warning.table_label,
                    "dish": warning.item_name,
                    "station": warning.station_name,
                    "waitMinutes": warning.waited_minutes,
                    "usualMinutes": warning.usual_minutes,
                    "detectedAt": warning.detected_at.isoformat(),
                },
                {
                    "type": "service",
                    "alert_id": str(warning.id),
                    "order_id": str(order_id),
                    "order_line_id": str(warning.order_item_id),
                },
                [warning.waited_minutes, warning.usual_minutes, status],
                title_key="serve" if status == "ready" else "check",
                title_params={"dish": warning.item_name, "table": warning.table_label},
                summary_key="service",
            )
        )
    return candidates


def candidates(session: Session, tenant: UUID, today: date) -> list[Candidate]:
    """Read current facts in priority order, without changing the underlying records."""
    context = metrics.restaurant_context(session, tenant)
    yesterday = today - timedelta(days=1)
    published = session.get(db.PublishedDailyFindings, (tenant, yesterday))
    sales = (
        _sales(daily_findings.DailyFindings.model_validate(published.report)) if published else []
    )
    prep = prep_suggestions.suggest(session, tenant, today, (0, 0, 0), as_of=today)
    return [
        *_service(session, tenant, today),
        *sales,
        *_costs(session, tenant, today, context.timezone),
        *_prep(prep, context.now),
    ]
