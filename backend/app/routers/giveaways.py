"""SCRUM-93: what was given away in money, with the discounts behind every figure."""

from datetime import date
from types import SimpleNamespace
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.dependencies import DatabaseSession
from app.errors import ApiError, error_responses
from app.insights import giveaways, metrics
from app.models import StaffAudit
from app.schemas.common import UtcDatetime
from app.schemas.insights import MAX_EVIDENCE_DAYS, Period, PeriodUsed
from app.service_periods import Part
from app.staff_auth import Access, require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}/insights",
    tags=["insights"],
    responses=error_responses(401, 403, 404, 422, 503),
)
ReportAccess = Annotated[Access, Depends(require("reports.read"))]
Category = Literal["discounts", "voids", "comps", "refunds"]


class GiveawayCategory(BaseModel):
    category: Category
    status: Literal["ok", "not_recorded"]
    amount: str | None = Field(description="Exact decimal string. Null when not recorded.")
    share_of_sales_percent: str | None = Field(
        description="Of gross sales, rounded half up to 0.01. Null when not recorded."
    )


class GiveawayReason(BaseModel):
    reason_id: UUID
    reason_label: str = Field(
        description="The reason's name today. A renamed reason stays one row."
    )
    amount: str
    share_of_sales_percent: str | None
    discounts: int
    orders: int


class GiveawayService(BaseModel):
    service: Part
    amount: str
    share_of_sales_percent: str | None
    discounts: int
    orders: int


class GiveawayItem(BaseModel):
    menu_item_id: UUID | None = Field(
        description="Null for discounts on orders whose lines are worth nothing."
    )
    item_label: str = Field(description="The dish's name today, or `Not allocated`.")
    amount: str
    share_of_sales_percent: str | None
    lines: int = Field(description="Order lines that received a share of a discount.")
    orders: int


class CurrencyGiveaways(BaseModel):
    currency: str
    orders: int = Field(description="Every order in the period, discounted or not.")
    gross_sales: str = Field(description="Order lines before discounts.")
    total_given_away: str = Field(description="Sum of the recorded categories.")
    share_of_sales_percent: str | None
    categories: list[GiveawayCategory]
    by_reason: list[GiveawayReason] = Field(description="Largest amount first.")
    by_service: list[GiveawayService] = Field(
        description="Always morning, lunch, evening, zeros included: they add up to the total."
    )
    by_item: list[GiveawayItem] = Field(
        description="Largest amount first, then name. `Not allocated` last. They add up to "
        "the total."
    )


class GiveawayReport(BaseModel):
    period: PeriodUsed
    defaults_applied: list[str]
    currencies: list[CurrencyGiveaways] = Field(
        description="One per currency with orders in the period. Empty when there are none."
    )
    notes: list[str]


class DiscountRecord(BaseModel):
    discount_id: UUID
    order_id: UUID
    business_date: date
    display_number: int
    channel: str
    reason_id: UUID
    reason_label: str = Field(description="As recorded when the discount was applied.")
    service: Part
    kind: str
    percent: str | None
    amount: str
    currency: str
    applied_at: UtcDatetime


class DiscountTotal(BaseModel):
    currency: str
    amount: str


class DiscountRecords(BaseModel):
    period: PeriodUsed
    reason_id: UUID | None
    service: Part | None
    record_count: int
    totals: list[DiscountTotal] = Field(
        description="Sum of every matching discount, not only this page. Equals the figure."
    )
    offset: int
    next_offset: int | None
    records: list[DiscountRecord] = Field(description="By order time, then when applied.")


class DiscountRecordsQuery(Period):
    reason_id: UUID | None = Field(None, description="Only this reason. Omitted: every reason.")
    service: Part | None = Field(None, description="Only this service. Omitted: every one.")
    offset: int = Field(0, ge=0)
    limit: int = Field(50, ge=1, le=100)


class ItemShareRecord(BaseModel):
    discount_id: UUID
    order_id: UUID
    business_date: date
    display_number: int
    order_item_id: UUID | None = Field(description="Null when not allocated.")
    menu_item_id: UUID | None
    item_label: str = Field(description="The dish's name today, or `Not allocated`.")
    quantity: int | None
    line_value: str | None = Field(description="Unit price times quantity, before discounts.")
    order_value: str = Field(description="The order's lines before discounts.")
    discount_amount: str
    share: str = Field(description="This line's part of the discount.")
    currency: str
    reason_label: str = Field(description="As recorded when the discount was applied.")


class ItemShareRecords(BaseModel):
    period: PeriodUsed
    menu_item_id: UUID | None
    unallocated: bool
    record_count: int
    totals: list[DiscountTotal] = Field(
        description="Sum of every matching share, not only this page. Equals the figure."
    )
    offset: int
    next_offset: int | None
    records: list[ItemShareRecord] = Field(
        description="By order time, then when the discount was applied, then line order."
    )


class ItemSharesQuery(Period):
    menu_item_id: UUID | None = Field(None, description="Only this dish's shares.")
    unallocated: bool = Field(
        False, description="Only the discounts that could not be allocated to a line."
    )
    offset: int = Field(0, ge=0)
    limit: int = Field(50, ge=1, le=100)


def _percent(amount: Any, gross_sales: Any) -> str | None:
    value = giveaways.share(amount, gross_sales)
    return None if value is None else format(value, "f")


def _period(session: Session, tenant: UUID, period: Period) -> tuple[Any, PeriodUsed, str]:
    """The period rule shared with the metrics and the evidence screen.

    Also starts the snapshot every figure of the response is read from, so a write
    during the request cannot make the totals disagree with each other or with their
    records. Authorization may have committed its audit, hence the commit first.
    """
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    _, resolved, scope = metrics.resolve_scope(session, tenant, SimpleNamespace(period=period))
    # Gross sales open as sales_summary evidence, which covers at most this many days, so
    # a longer report would show a figure the owner cannot trace.
    if (resolved.end - resolved.start).days >= MAX_EVIDENCE_DAYS:
        raise ApiError(
            422,
            "period_too_long",
            f"The giveaways report covers at most {MAX_EVIDENCE_DAYS} business days, so "
            "every figure can be opened as its records.",
        )
    used = PeriodUsed(
        start_date=resolved.start,
        end_date=resolved.end,
        starts_at=scope.starts_at,
        ends_at=scope.ends_at,
        description=resolved.description,
    )
    return resolved, used, scope.timezone


def _audit(session: Session, access: Access, target: str) -> None:
    session.add(
        StaffAudit(
            restaurant_id=access.member.restaurant_id,
            actor_id=access.user_id,
            action="reports.read",
            outcome="allowed",
            target=target,
        )
    )
    session.commit()


@router.get(
    "/giveaways",
    response_model=GiveawayReport,
    summary="Report what was given away, in money and as a share of sales",
)
def read_giveaways(
    period: Annotated[Period, Query()],
    access: ReportAccess,
    session: DatabaseSession,
    response: Response,
) -> GiveawayReport:
    """Read-only, `reports.read`, no-store. Discounts in the period with their share of
    gross sales, by reason, by service and by item. Voids, comps and refunds are
    `not_recorded` (never a zero) because the system does not record them yet.

    The period is given as query parameters with the same rules as a metric period. A
    discount counts on the business day of its order, as in `sales_summary`. Every
    figure is read from one database snapshot. A reason is one row under its name
    today, even when it was renamed during the period.

    A discount counts in the service of its order's local time: morning 04:00 to 12:00,
    lunch 12:00 to 17:00, evening 17:00 to 04:00. By item, each discount is split over
    its order's lines in proportion to their value, in whole cents that add up to it.

    - 422 `period_too_long`: more than 31 business days, the most that `sales_summary`
      evidence covers, so gross sales can always be opened as records.
    """
    tenant = access.member.restaurant_id
    response.headers["Cache-Control"] = "no-store"
    resolved, used, timezone = _period(session, tenant, period)
    totals = giveaways.totals(session, tenant, resolved.start, resolved.end, timezone)
    missing = [
        GiveawayCategory(
            category=name, status="not_recorded", amount=None, share_of_sales_percent=None
        )
        for name in giveaways.NOT_RECORDED
    ]
    result = GiveawayReport(
        period=used,
        defaults_applied=resolved.defaults,
        currencies=[
            CurrencyGiveaways(
                currency=total.currency,
                orders=total.orders,
                gross_sales=metrics.fixed(total.gross_sales),
                total_given_away=metrics.fixed(total.discounts),
                share_of_sales_percent=_percent(total.discounts, total.gross_sales),
                categories=[
                    GiveawayCategory(
                        category="discounts",
                        status="ok",
                        amount=metrics.fixed(total.discounts),
                        share_of_sales_percent=_percent(total.discounts, total.gross_sales),
                    ),
                    *missing,
                ],
                by_reason=[
                    GiveawayReason(
                        reason_id=reason.reason_id,
                        reason_label=reason.reason_label,
                        amount=metrics.fixed(reason.amount),
                        share_of_sales_percent=_percent(reason.amount, total.gross_sales),
                        discounts=reason.discounts,
                        orders=reason.orders,
                    )
                    for reason in total.reasons
                ],
                by_service=[
                    GiveawayService(
                        service=service.service,
                        amount=metrics.fixed(service.amount),
                        share_of_sales_percent=_percent(service.amount, total.gross_sales),
                        discounts=service.discounts,
                        orders=service.orders,
                    )
                    for service in total.services
                ],
                by_item=[
                    GiveawayItem(
                        menu_item_id=item.menu_item_id,
                        item_label=item.item_label,
                        amount=metrics.fixed(item.amount),
                        share_of_sales_percent=_percent(item.amount, total.gross_sales),
                        lines=item.lines,
                        orders=item.orders,
                    )
                    for item in total.items
                ],
            )
            for total in totals
        ],
        notes=[
            *resolved.notes,
            *([] if totals else ["There are no orders in this period."]),
            "Only discounts are recorded today. Voids, comps and refunds are not recorded "
            "yet, so the total is discounts only.",
            "Share of sales is of gross sales: order lines before discounts, paid or not.",
            "Gross sales and the order count are the sales_summary metric for the same "
            "period; its records open through the evidence endpoint.",
            "By service, a discount counts at its order's time: morning 04:00 to 12:00, "
            "lunch 12:00 to 17:00, evening 17:00 to 04:00 (restaurant time).",
            "By item, a discount on an order is split over its lines in proportion to their "
            "value before discounts, in whole cents that add up to the discount; a discount "
            "on an order whose lines are worth nothing is shown as not allocated.",
            "No figure is shown per employee.",
        ],
    )
    _audit(session, access, "giveaways")
    return result


@router.get(
    "/giveaways/discounts",
    response_model=DiscountRecords,
    summary="List the discounts behind a giveaway figure",
)
def list_giveaway_discounts(
    query: Annotated[DiscountRecordsQuery, Query()],
    access: ReportAccess,
    session: DatabaseSession,
    response: Response,
) -> DiscountRecords:
    """Read-only, `reports.read`, no-store. The discounts counted by `…/giveaways` for the
    same period, optionally for one reason and one service, by order time, then when
    applied. `totals` is the sum of every matching discount and equals the reported
    figure. The count, the totals and the page are read from one database snapshot.
    Each record keeps the reason label recorded when it was applied. Who applied a
    discount is not returned.

    - 422 `period_too_long`: more than 31 business days, as for the report.
    """
    tenant = access.member.restaurant_id
    response.headers["Cache-Control"] = "no-store"
    period = Period(**query.model_dump(include=set(Period.model_fields)))
    resolved, used, timezone = _period(session, tenant, period)
    page = giveaways.discounts(
        session,
        tenant,
        resolved.start,
        resolved.end,
        timezone,
        reason_id=query.reason_id,
        service=query.service,
        offset=query.offset,
        limit=query.limit,
    )
    end = query.offset + len(page.rows)
    result = DiscountRecords(
        period=used,
        reason_id=query.reason_id,
        service=query.service,
        record_count=page.count,
        totals=[
            DiscountTotal(currency=currency, amount=metrics.fixed(amount))
            for currency, amount in page.amounts.items()
        ],
        offset=query.offset,
        next_offset=end if end < page.count else None,
        records=[
            DiscountRecord(
                discount_id=discount.id,
                order_id=order.id,
                business_date=order.business_date,
                display_number=order.display_number,
                channel=order.channel,
                reason_id=discount.reason_id,
                reason_label=discount.reason_label,
                service=service,
                kind=discount.kind,
                percent=None if discount.percent is None else format(discount.percent, "f"),
                amount=metrics.fixed(discount.amount),
                currency=discount.currency,
                applied_at=discount.created_at,
            )
            for discount, order, service in page.rows
        ],
    )
    _audit(session, access, "giveaways:discounts")
    return result


@router.get(
    "/giveaways/item-shares",
    response_model=ItemShareRecords,
    summary="List the line shares behind a giveaway figure by item",
)
def list_giveaway_item_shares(
    query: Annotated[ItemSharesQuery, Query()],
    access: ReportAccess,
    session: DatabaseSession,
    response: Response,
) -> ItemShareRecords:
    """Read-only, `reports.read`, no-store. Each discount of the period split over its
    order's lines, as counted by `…/giveaways` in `by_item`: for one `menu_item_id`, for
    the discounts that were `unallocated` (`by_item` row without an id), or for all.
    `totals` is the sum of every matching share and equals the reported figure. Read
    from one database snapshot. Who applied a discount is not returned.

    - 422 `period_too_long`: more than 31 business days, as for the report.
    - 422 `invalid_filter`: both `menu_item_id` and `unallocated`.
    """
    tenant = access.member.restaurant_id
    response.headers["Cache-Control"] = "no-store"
    if query.unallocated and query.menu_item_id is not None:
        raise ApiError(422, "invalid_filter", "Give either menu_item_id or unallocated, not both.")
    period = Period(**query.model_dump(include=set(Period.model_fields)))
    resolved, used, _ = _period(session, tenant, period)
    shares = [
        item_share
        for item_share in giveaways.item_shares(session, tenant, resolved.start, resolved.end)
        if (not query.unallocated or item_share.line is None)
        and (
            query.menu_item_id is None
            or (item_share.line is not None and item_share.line.menu_item_id == query.menu_item_id)
        )
    ]
    sums: dict[str, Any] = {}
    for item_share in shares:
        currency = item_share.discount.currency
        sums[currency] = sums.get(currency, 0) + item_share.amount
    page = shares[query.offset : query.offset + query.limit]
    end = query.offset + len(page)
    result = ItemShareRecords(
        period=used,
        menu_item_id=query.menu_item_id,
        unallocated=query.unallocated,
        record_count=len(shares),
        totals=[
            DiscountTotal(currency=currency, amount=metrics.fixed(amount))
            for currency, amount in sorted(sums.items())
        ],
        offset=query.offset,
        next_offset=end if end < len(shares) else None,
        records=[
            ItemShareRecord(
                discount_id=item.discount.id,
                order_id=item.order.id,
                business_date=item.order.business_date,
                display_number=item.order.display_number,
                order_item_id=item.line and item.line.id,
                menu_item_id=item.line and item.line.menu_item_id,
                item_label=item.line.item_label if item.line else giveaways.UNALLOCATED_LABEL,
                quantity=item.line and item.line.quantity,
                line_value=metrics.fixed(item.line.value) if item.line else None,
                order_value=metrics.fixed(item.order_value),
                discount_amount=metrics.fixed(item.discount.amount),
                share=metrics.fixed(item.amount),
                currency=item.discount.currency,
                reason_label=item.discount.reason_label,
            )
            for item in page
        ],
    )
    _audit(session, access, "giveaways:item-shares")
    return result
