"""Bills, discounts (SCRUM-24) and payment views (SCRUM-22).

Money is Decimal and computed here, never by clients.
"""

import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models as db
from app import ordering
from app.errors import ApiError, ErrorDetail
from app.schemas import bills
from app.schemas.common import Money

CENT = Decimal("0.01")
MAX_LISTED_BILLS = 100

_BUSINESS_DATE = text(
    f"""
    SELECT ((now() AT TIME ZONE r.timezone)
            - interval '{db.BUSINESS_DAY_ROLLOVER_HOURS} hours')::date
    FROM restaurants AS r
    WHERE r.id = :restaurant_id
    """
)


def list_reasons(session: Session, restaurant_id: UUID) -> list[bills.DiscountReason]:
    ordering._restaurant(session, restaurant_id)
    return [
        bills.DiscountReason(id=reason.id, label=reason.label)
        for reason in session.scalars(
            select(db.DiscountReason)
            .where(db.DiscountReason.restaurant_id == restaurant_id, db.DiscountReason.active)
            .order_by(db.DiscountReason.sort_order, db.DiscountReason.label)
        )
    ]


def _discounts(session: Session, restaurant_id: UUID, order_id: UUID) -> list[bills.Discount]:
    rows = session.execute(
        select(db.OrderDiscount, db.StaffUser.login)
        .join(db.StaffUser, db.StaffUser.id == db.OrderDiscount.applied_by)
        .where(
            db.OrderDiscount.restaurant_id == restaurant_id,
            db.OrderDiscount.order_id == order_id,
        )
        .order_by(db.OrderDiscount.created_at, db.OrderDiscount.id)
    )
    return [
        bills.Discount(
            id=discount.id,
            reason_id=discount.reason_id,
            reason=discount.reason_label,
            percent=discount.percent,
            amount=Money(amount=discount.amount, currency=discount.currency),
            applied_by=login,
            created_at=discount.created_at,
        )
        for discount, login in rows
    ]


def current_rate(session: Session, restaurant_id: UUID) -> db.ExchangeRate | None:
    return session.scalar(
        select(db.ExchangeRate).where(
            db.ExchangeRate.restaurant_id == restaurant_id, db.ExchangeRate.valid_to.is_(None)
        )
    )


def convert(amount: Decimal, source: str, target: str, lbp_per_usd: Decimal) -> Decimal:
    """Convert between USD and LBP at an LBP-per-USD rate, rounded half up to the cent."""

    if source == target:
        return amount
    exact = amount * lbp_per_usd if source == "USD" else amount / lbp_per_usd
    return exact.quantize(CENT, rounding=ROUND_HALF_UP)


def other_currency(currency: str) -> str:
    return "LBP" if currency == "USD" else "USD"


def _payments(session: Session, restaurant_id: UUID, order_id: UUID) -> list[bills.Payment]:
    rows = session.execute(
        select(db.Payment, db.StaffUser.login)
        .join(db.StaffUser, db.StaffUser.id == db.Payment.recorded_by)
        .where(db.Payment.restaurant_id == restaurant_id, db.Payment.order_id == order_id)
        .order_by(db.Payment.created_at, db.Payment.id)
    )
    return [
        bills.Payment(
            id=payment.id,
            method=payment.method,
            tendered=Money(amount=payment.tendered, currency=payment.currency),
            tip=Money(amount=payment.tip, currency=payment.currency),
            exchange_rate=payment.exchange_rate,
            applied=Money(amount=payment.applied, currency=payment.order_currency),
            change=Money(amount=payment.change_given, currency=payment.currency),
            recorded_by=login,
            created_at=payment.created_at,
        )
        for payment, login in rows
    ]


def _status(balance: Decimal) -> bills.BillStatus:
    return bills.BillStatus.CLOSED if balance == 0 else bills.BillStatus.OPEN


def get_bill(session: Session, restaurant_id: UUID, order_id: UUID) -> bills.Bill:
    order = ordering.get_order(session, restaurant_id, order_id)
    currency = order.total.currency
    discounts = _discounts(session, restaurant_id, order_id)
    discount_total = sum((d.amount.amount for d in discounts), Decimal("0"))
    payments = _payments(session, restaurant_id, order_id)
    paid = sum((p.applied.amount for p in payments), Decimal("0"))
    balance = order.total.amount - discount_total - paid
    rate = current_rate(session, restaurant_id)
    return bills.Bill(
        order_id=order.id,
        display_number=order.display_number,
        channel=order.channel,
        table_label=order.table_label,
        lines=order.lines,
        subtotal=order.total,
        discounts=discounts,
        discount_total=Money(amount=discount_total, currency=currency),
        total=Money(amount=order.total.amount - discount_total, currency=currency),
        payments=payments,
        paid=Money(amount=paid, currency=currency),
        tip_total=Money(
            amount=sum(
                (
                    convert(p.tip.amount, p.tip.currency, currency, p.exchange_rate or Decimal(1))
                    for p in payments
                    if p.tip is not None
                ),
                Decimal("0"),
            ),
            currency=currency,
        ),
        balance=Money(amount=balance, currency=currency),
        status=_status(balance),
        exchange_rate=(
            bills.ExchangeRateView(lbp_per_usd=rate.lbp_per_usd, valid_from=rate.valid_from)
            if rate
            else None
        ),
        balance_in_other_currency=(
            Money(
                amount=convert(balance, currency, other_currency(currency), rate.lbp_per_usd),
                currency=other_currency(currency),
            )
            if rate
            else None
        ),
        created_at=order.created_at,
    )


def list_bills(session: Session, restaurant_id: UUID) -> list[bills.BillSummary]:
    """Today's bills (current business day), newest first."""

    ordering._restaurant(session, restaurant_id)
    today = session.scalar(_BUSINESS_DATE, {"restaurant_id": restaurant_id})
    orders = session.scalars(
        select(db.Order)
        .where(db.Order.restaurant_id == restaurant_id, db.Order.business_date == today)
        .order_by(db.Order.display_number.desc())
        .limit(MAX_LISTED_BILLS)
    ).all()
    ids = [order.id for order in orders]
    subtotals = dict(
        session.execute(
            select(db.OrderItem.order_id, func.sum(db.OrderItem.unit_price * db.OrderItem.quantity))
            .where(db.OrderItem.restaurant_id == restaurant_id, db.OrderItem.order_id.in_(ids))
            .group_by(db.OrderItem.order_id)
        ).all()
    )
    discounted = dict(
        session.execute(
            select(db.OrderDiscount.order_id, func.sum(db.OrderDiscount.amount))
            .where(
                db.OrderDiscount.restaurant_id == restaurant_id,
                db.OrderDiscount.order_id.in_(ids),
            )
            .group_by(db.OrderDiscount.order_id)
        ).all()
    )
    paid = dict(
        session.execute(
            select(db.Payment.order_id, func.sum(db.Payment.applied))
            .where(db.Payment.restaurant_id == restaurant_id, db.Payment.order_id.in_(ids))
            .group_by(db.Payment.order_id)
        ).all()
    )
    zero = Decimal("0")
    summaries = []
    for order in orders:
        total = subtotals.get(order.id, zero) - discounted.get(order.id, zero)
        balance = total - paid.get(order.id, zero)
        summaries.append(
            bills.BillSummary(
                order_id=order.id,
                display_number=str(order.display_number),
                channel=order.channel,
                table_label=order.table_label,
                total=Money(amount=total, currency=order.currency),
                balance=Money(amount=balance, currency=order.currency),
                status=_status(balance),
                created_at=order.created_at,
            )
        )
    return summaries


def discount_hash(order_id: UUID, body: bills.DiscountCreate) -> str:
    """Hash of the validated request and its order, so one key cannot serve two orders."""

    canonical = json.dumps(
        {"order_id": str(order_id), **body.model_dump(mode="json")},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def locked_order(session: Session, restaurant_id: UUID, order_id: UUID) -> db.Order:
    ordering._restaurant(session, restaurant_id)
    order = session.scalar(
        select(db.Order)
        .where(db.Order.restaurant_id == restaurant_id, db.Order.id == order_id)
        .with_for_update()
    )
    if order is None:
        raise ApiError(404, "order_not_found", "Order was not found.")
    return order


def _discount_amount(subtotal: Decimal, body: bills.DiscountCreate) -> Decimal:
    if body.amount is not None:
        return body.amount
    assert body.percent is not None
    return (subtotal * body.percent / 100).quantize(CENT, rounding=ROUND_HALF_UP)


def apply_discount(
    session: Session,
    restaurant_id: UUID,
    order_id: UUID,
    body: bills.DiscountCreate,
    key: UUID,
    actor_id: UUID,
) -> tuple[bills.Bill, bool]:
    """Record one discount. The order row lock serializes discounts on the same bill."""

    fingerprint = discount_hash(order_id, body)
    try:
        with session.begin_nested() if session.in_transaction() else session.begin():
            order = locked_order(session, restaurant_id, order_id)
            previous = session.scalar(
                select(db.OrderDiscount).where(
                    db.OrderDiscount.restaurant_id == restaurant_id,
                    db.OrderDiscount.idempotency_key == key,
                )
            )
            if previous is not None:
                if previous.request_hash != fingerprint:
                    raise ApiError(
                        409, "idempotency_key_reused", "This key was used for a different request."
                    )
                return get_bill(session, restaurant_id, order_id), False
            reason = session.scalar(
                select(db.DiscountReason).where(
                    db.DiscountReason.restaurant_id == restaurant_id,
                    db.DiscountReason.id == body.reason_id,
                    db.DiscountReason.active,
                )
            )
            if reason is None:
                message = "Pick one of the restaurant's discount reasons."
                raise ApiError(
                    422,
                    "discount_reason_unknown",
                    message,
                    [ErrorDetail(location=["body", "reason_id"], code="unknown", message=message)],
                )
            bill = get_bill(session, restaurant_id, order_id)
            if bill.status == bills.BillStatus.CLOSED:
                raise ApiError(409, "bill_closed", "This bill is already settled.")
            amount = _discount_amount(bill.subtotal.amount, body)
            if amount <= 0:
                raise ApiError(
                    422, "discount_too_small", "This discount rounds to nothing on this bill."
                )
            if amount > bill.balance.amount:
                raise ApiError(
                    409,
                    "discount_exceeds_total",
                    f"The discount is more than the {bill.balance.amount} {order.currency} owed.",
                )
            session.add(
                db.OrderDiscount(
                    restaurant_id=restaurant_id,
                    order_id=order_id,
                    reason_id=reason.id,
                    reason_label=reason.label,
                    kind="percent" if body.percent is not None else "amount",
                    percent=body.percent,
                    amount=amount,
                    currency=order.currency,
                    applied_by=actor_id,
                    idempotency_key=key,
                    request_hash=fingerprint,
                )
            )
            session.flush()
            result = get_bill(session, restaurant_id, order_id)
            session.add(
                db.StaffAudit(
                    restaurant_id=restaurant_id,
                    actor_id=actor_id,
                    action="discounts.apply",
                    outcome="allowed",
                    target=str(order_id),
                    detail=json.dumps(
                        {
                            "before": bill.discount_total.model_dump(mode="json"),
                            "after": result.discount_total.model_dump(mode="json"),
                        }
                    ),
                )
            )
        return result, True
    except IntegrityError as exc:
        # The order lock serializes retries on one bill; this is one key sent to two bills.
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) != (
            "uq_order_discounts_restaurant_id_idempotency_key"
        ):
            raise
        raise ApiError(
            409, "idempotency_key_reused", "This key was used for a different request."
        ) from exc
