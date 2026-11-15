"""SCRUM-150: tips are explicit, auditable and excluded from sales and balance."""

import hashlib
import json
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.errors import ApiError
from app.payments import _settle, payment_hash
from app.schemas.bills import PaymentCreate
from tests.test_bills import discount, place_order, reason_id
from tests.test_staff_access import BASE, login
from tests.test_staff_access import staff_api as staff_api


@pytest.mark.parametrize(
    "method,currency,amount,tip,balance,expected",
    [
        ("cash", "USD", "40", "5", "30", ("30", "5")),
        ("card", "USD", "35", "5", "30", ("30", "0")),
        ("cash", "USD", "12", "2", "30", ("10", "0")),
        ("cash", "USD", "5", "5", "0", ("0", "0")),
        ("card", "USD", "5", "5", "0", ("0", "0")),
        ("cash", "LBP", "3580000", "447500", "30", ("30", "447500")),
    ],
)
def test_tip_is_reserved_before_credit_and_change(method, currency, amount, tip, balance, expected):
    body = PaymentCreate(method=method, currency=currency, amount=amount, tip=tip)
    assert _settle(body, Decimal(balance), "USD", Decimal(89500)) == tuple(map(Decimal, expected))


def test_card_cannot_hide_overpayment_as_unspecified_tip():
    body = PaymentCreate(method="card", currency="USD", amount="40", tip="5")
    with pytest.raises(ApiError) as error:
        _settle(body, Decimal(30), "USD", None)
    assert error.value.code == "payment_exceeds_balance"


@pytest.mark.parametrize("tip", ["-1", "6", "NaN", "0.001"])
def test_tip_is_bounded_finite_and_has_at_most_two_decimals(tip):
    with pytest.raises(ValidationError):
        PaymentCreate(method="cash", currency="USD", amount="5", tip=tip)


def test_zero_tip_keeps_legacy_payment_hash():
    order = uuid4()
    body = PaymentCreate(method="cash", currency="USD", amount="30")
    payload = {"order_id": str(order), "method": "cash", "currency": "USD", "amount": "30.00"}
    expected = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    assert payment_hash(order, body) == expected
    assert payment_hash(order, body.model_copy(update={"tip": Decimal("0")})) == expected


def tipped_payment(client, order, *, amount="40", tip="5", currency="USD", method="cash", key=None):
    return client.post(
        BASE + f"/orders/{order}/payments",
        headers={"Idempotency-Key": str(key or uuid4())},
        json={"method": method, "currency": currency, "amount": amount, "tip": tip},
    )


def test_payment_tip_and_late_tip_preserve_sales_balance_and_retry(staff_api):
    client, _ = staff_api
    login(client)
    order = place_order(client, ("chicken", 2))  # 33.00
    key = uuid4()
    response = tipped_payment(client, order, amount="40", tip="5", key=key)
    assert response.status_code == 201, response.text
    bill = response.json()
    assert bill["total"]["amount"] == bill["paid"]["amount"] == "33.00"
    assert bill["balance"]["amount"] == "0.00"
    assert bill["tip_total"]["amount"] == "5.00"
    assert bill["payments"][0]["change"]["amount"] == "2.00"
    assert tipped_payment(client, order, amount="40", tip="5", key=key).status_code == 200
    conflict = tipped_payment(client, order, amount="40", tip="6", key=key)
    assert conflict.status_code == 409
    late = tipped_payment(client, order, amount="2", tip="2", method="card")
    assert late.status_code == 201, late.text
    bill = late.json()
    assert bill["status"] == "closed" and bill["balance"]["amount"] == "0.00"
    assert bill["tip_total"]["amount"] == "7.00"
    assert bill["paid"]["amount"] == bill["total"]["amount"] == "33.00"
    assert len(bill["payments"]) == 2
    assert tipped_payment(client, order, amount="2", tip="0").status_code == 409
    listed = {b["order_id"]: b for b in client.get(BASE + "/bills").json()}
    assert listed[order]["balance"]["amount"] == "0.00"


def test_foreign_currency_tip_uses_historical_rate_and_discounts_exclude_it(staff_api):
    client, _ = staff_api
    login(client)
    order = place_order(client, ("chicken", 2))
    response = tipped_payment(client, order, amount="1074000", tip="179000", currency="LBP")
    assert response.status_code == 201, response.text  # 10 USD payment + 2 USD tip
    assert response.json()["balance"]["amount"] == "23.00"
    assert response.json()["tip_total"]["amount"] == "2.00"
    assert client.put(BASE + "/exchange-rate", json={"lbp_per_usd": "90000"}).status_code == 200
    bill = client.get(BASE + f"/orders/{order}/bill").json()
    assert bill["tip_total"]["amount"] == "2.00"
    discounted = discount(client, order, {"reason_id": reason_id(), "amount": "23.00"})
    assert discounted.status_code == 201
    assert discounted.json()["status"] == "closed"
    assert discounted.json()["tip_total"]["amount"] == "2.00"
