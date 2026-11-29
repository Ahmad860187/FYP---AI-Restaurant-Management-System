"""Settling a bill in cash or card, in USD or LBP (SCRUM-22).

The server converts every payment into the bill's currency at the restaurant's current
LBP-per-USD rate and stores that rate on the payment. A bill closes only at zero.
"""

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import bills, ordering
from app import models as db
from app.errors import ApiError
from app.schemas import bills as schemas


def get_rate(session: Session, restaurant_id: UUID) -> schemas.ExchangeRateView:
    ordering._restaurant(session, restaurant_id)
    rate = bills.current_rate(session, restaurant_id)
    if rate is None:
        raise ApiError(404, "exchange_rate_not_set", "No exchange rate has been set yet.")
    return schemas.ExchangeRateView(lbp_per_usd=rate.lbp_per_usd, valid_from=rate.valid_from)


def set_rate(
    session: Session, restaurant_id: UUID, update: schemas.ExchangeRateUpdate, actor_id: UUID
) -> schemas.ExchangeRateView:
    """Close the current rate and open a new one; past payments keep the rate they used."""

    with session.begin_nested() if session.in_transaction() else session.begin():
        ordering._restaurant(session, restaurant_id, lock=True)
        current = session.scalar(
            select(db.ExchangeRate)
            .where(
                db.ExchangeRate.restaurant_id == restaurant_id, db.ExchangeRate.valid_to.is_(None)
            )
            .with_for_update()
        )
        if current is not None and current.lbp_per_usd == update.lbp_per_usd:
            return schemas.ExchangeRateView(
                lbp_per_usd=current.lbp_per_usd, valid_from=current.valid_from
            )
        now = datetime.now(UTC)
        if current is not None:
            current.valid_to = now
            session.flush()
        rate = db.ExchangeRate(
            restaurant_id=restaurant_id,
            lbp_per_usd=update.lbp_per_usd,
            valid_from=now,
            set_by=actor_id,
        )
        session.add(rate)
        session.add(
            db.StaffAudit(
                restaurant_id=restaurant_id,
                actor_id=actor_id,
                action="exchange_rate.update",
                outcome="allowed",
                detail=json.dumps(
                    {
                        "before": str(current.lbp_per_usd) if current else None,
                        "after": str(update.lbp_per_usd),
                    }
                ),
            )
        )
        session.flush()
        return schemas.ExchangeRateView(lbp_per_usd=rate.lbp_per_usd, valid_from=rate.valid_from)


def payment_hash(order_id: UUID, body: schemas.PaymentCreate) -> str:
    payload = body.model_dump(mode="json")
    # Preserve hashes of queued pre-tip payments and accept explicit zero identically.
    if body.tip == 0:
        payload.pop("tip", None)
    canonical = json.dumps(
        {"order_id": str(order_id), **payload},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _settle(
    body: schemas.PaymentCreate, balance: Decimal, order_currency: str, rate: Decimal | None
) -> tuple[Decimal, Decimal]:
    """Return (applied in the bill's currency, change in the tendered currency)."""

    net = body.amount - body.tip
    if body.currency == order_currency:
        converted = net
    elif rate is None:
        raise ApiError(
            409,
            "exchange_rate_not_set",
            f"Set today's exchange rate before taking {body.currency.value}.",
        )
    else:
        converted = bills.convert(net, body.currency, order_currency, rate)
    if net == 0 and body.tip > 0:
        return Decimal("0"), Decimal("0")
    if converted <= 0:
        raise ApiError(422, "payment_too_small", "This payment is worth less than one cent.")
    if converted <= balance:
        return converted, Decimal("0")
    if body.method == schemas.PaymentMethod.CARD:
        raise ApiError(
            409,
            "payment_exceeds_balance",
            f"A card payment cannot be more than the {balance} {order_currency} still owed.",
        )
    owed_in_tendered = bills.convert(balance, order_currency, body.currency, rate or Decimal(1))
    return balance, max(net - owed_in_tendered, Decimal("0"))


def record_payment(
    session: Session,
    restaurant_id: UUID,
    order_id: UUID,
    body: schemas.PaymentCreate,
    key: UUID,
    actor_id: UUID,
) -> tuple[schemas.Bill, bool]:
    """Apply one payment. The order row lock serializes payments and discounts on a bill."""

    fingerprint = payment_hash(order_id, body)
    try:
        with session.begin_nested() if session.in_transaction() else session.begin():
            order = bills.locked_order(session, restaurant_id, order_id)
            previous = session.scalar(
                select(db.Payment).where(
                    db.Payment.restaurant_id == restaurant_id, db.Payment.idempotency_key == key
                )
            )
            if previous is not None:
                if previous.request_hash != fingerprint:
                    raise ApiError(
                        409, "idempotency_key_reused", "This key was used for a different request."
                    )
                return bills.get_bill(session, restaurant_id, order_id), False
            bill = bills.get_bill(session, restaurant_id, order_id)
            if bill.status == schemas.BillStatus.CLOSED and body.tip == 0:
                raise ApiError(409, "bill_closed", "This bill is already settled.")
            rate = bills.current_rate(session, restaurant_id)
            lbp_per_usd = rate.lbp_per_usd if rate else None
            applied, change = _settle(body, bill.balance.amount, order.currency, lbp_per_usd)
            session.add(
                db.Payment(
                    restaurant_id=restaurant_id,
                    order_id=order_id,
                    order_currency=order.currency,
                    method=body.method.value,
                    currency=body.currency.value,
                    tendered=body.amount,
                    tip=body.tip,
                    exchange_rate=lbp_per_usd if body.currency != order.currency else None,
                    applied=applied,
                    change_given=change,
                    recorded_by=actor_id,
                    idempotency_key=key,
                    request_hash=fingerprint,
                )
            )
            session.flush()
            result = bills.get_bill(session, restaurant_id, order_id)
        return result, True
    except IntegrityError as exc:
        # The order lock serializes retries on one bill; this is one key sent to two bills.
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) != (
            "uq_payments_restaurant_id_idempotency_key"
        ):
            raise
        raise ApiError(
            409, "idempotency_key_reused", "This key was used for a different request."
        ) from exc
