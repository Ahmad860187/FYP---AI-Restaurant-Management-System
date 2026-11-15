"""Settling a bill in cash or card, USD or LBP (SCRUM-22) against migrated PostgreSQL."""

from uuid import uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import ExchangeRate, Payment
from tests.test_bills import discount, place_order, reason_id
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api


def pay(client, order_id, method, currency, amount, key=None):
    return client.post(
        BASE + f"/orders/{order_id}/payments",
        headers={"Idempotency-Key": str(key or uuid4())},
        json={"method": method, "currency": currency, "amount": amount},
    )


def payment_count(engine):
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(Payment))


def test_mixed_methods_and_currencies_settle_the_bill_at_exactly_zero(staff_api):
    client, _ = staff_api
    login(client)
    order_id = place_order(client, ("chicken", 2))  # 33.00 USD; seeded rate 89,500

    card = pay(client, order_id, "card", "USD", "10.00")
    assert card.status_code == 201, card.text
    assert card.json()["balance"] == {"amount": "23.00", "currency": "USD"}
    assert card.json()["status"] == "open"

    lbp = pay(client, order_id, "cash", "LBP", "895000.00").json()
    assert lbp["balance"]["amount"] == "13.00"
    assert lbp["balance_in_other_currency"] == {"amount": "1163500.00", "currency": "LBP"}
    cash = lbp["payments"][1]
    assert (cash["exchange_rate"], cash["applied"]["amount"]) == ("89500", "10.00")
    assert lbp["payments"][0]["exchange_rate"] is None

    # The guest hands over a round 1,200,000 LBP for the last 13.00 USD.
    settled = pay(client, order_id, "cash", "LBP", "1200000.00").json()
    last = settled["payments"][2]
    assert last["applied"] == {"amount": "13.00", "currency": "USD"}
    assert last["change"] == {"amount": "36500.00", "currency": "LBP"}
    assert (settled["paid"]["amount"], settled["balance"]["amount"]) == ("33.00", "0.00")
    assert settled["status"] == "closed"

    closed = pay(client, order_id, "cash", "USD", "1.00")
    assert (closed.status_code, closed.json()["code"]) == (409, "bill_closed")
    late = discount(client, order_id, {"reason_id": reason_id(), "amount": "1.00"})
    assert late.json()["code"] == "bill_closed"
    listed = {b["order_id"]: b for b in client.get(BASE + "/bills").json()}
    assert listed[order_id]["status"] == "closed"


def test_each_payment_keeps_the_rate_it_used(staff_api):
    client, engine = staff_api
    login(client)
    order_id = place_order(client, ("chicken", 2))
    pay(client, order_id, "cash", "LBP", "895000.00")
    changed = client.put(BASE + "/exchange-rate", json={"lbp_per_usd": "90000"})
    assert changed.status_code == 200, changed.text
    assert changed.json()["lbp_per_usd"] == "90000"
    bill = pay(client, order_id, "cash", "LBP", "900000.00").json()
    assert [p["exchange_rate"] for p in bill["payments"]] == ["89500", "90000"]
    assert [p["applied"]["amount"] for p in bill["payments"]] == ["10.00", "10.00"]
    assert client.get(BASE + "/exchange-rate").json()["lbp_per_usd"] == "90000"
    with Session(engine) as session:
        rates = session.scalars(select(ExchangeRate).order_by(ExchangeRate.valid_from)).all()
        assert [r.valid_to is None for r in rates] == [False, True]
        assert rates[1].set_by is not None


def test_card_never_overpays_and_tiny_payments_are_refused(staff_api):
    client, engine = staff_api
    login(client)
    order_id = place_order(client, ("chicken", 2))
    over = pay(client, order_id, "card", "USD", "40.00")
    assert (over.status_code, over.json()["code"]) == (409, "payment_exceeds_balance")
    tiny = pay(client, order_id, "cash", "LBP", "400.00")  # 0.0045 USD rounds to 0.00
    assert (tiny.status_code, tiny.json()["code"]) == (422, "payment_too_small")
    zero = pay(client, order_id, "cash", "USD", "0.00")
    assert zero.json()["code"] == "validation_error"
    assert payment_count(engine) == 0


def test_a_retried_payment_is_applied_once(staff_api):
    client, engine = staff_api
    login(client)
    order_id = place_order(client, ("chicken", 2))
    key = uuid4()
    first = pay(client, order_id, "cash", "USD", "20.00", key)
    replay = pay(client, order_id, "cash", "USD", "20.00", key)
    assert (first.status_code, replay.status_code) == (201, 200)
    assert replay.json()["balance"]["amount"] == "13.00"
    reused = pay(client, order_id, "card", "USD", "20.00", key)
    assert (reused.status_code, reused.json()["code"]) == (409, "idempotency_key_reused")
    assert payment_count(engine) == 1


def test_other_currency_needs_a_rate(staff_api):
    client, engine = staff_api
    login(client)
    with Session(engine) as session, session.begin():
        session.execute(delete(ExchangeRate))
    assert client.get(BASE + "/exchange-rate").json()["code"] == "exchange_rate_not_set"
    order_id = place_order(client, ("hummus", 1))
    refused = pay(client, order_id, "cash", "LBP", "600000.00")
    assert (refused.status_code, refused.json()["code"]) == (409, "exchange_rate_not_set")
    bill = pay(client, order_id, "cash", "USD", "6.50").json()
    assert bill["status"] == "closed"
    assert bill["exchange_rate"] is None and bill["balance_in_other_currency"] is None


def test_discount_after_a_payment_is_capped_at_the_balance(staff_api):
    client, _ = staff_api
    login(client)
    order_id = place_order(client, ("chicken", 2))
    pay(client, order_id, "cash", "USD", "30.00")
    capped = discount(client, order_id, {"reason_id": reason_id(), "amount": "5.00"})
    assert capped.json()["code"] == "discount_exceeds_total"
    bill = discount(client, order_id, {"reason_id": reason_id(), "amount": "3.00"}).json()
    assert (bill["balance"]["amount"], bill["status"]) == ("0.00", "closed")


def test_payment_and_rate_grants(staff_api):
    client, _ = staff_api
    login(client)
    order_id = place_order(client, ("hummus", 1))
    enroll(client, "Kitchen")
    login(client, "test.waiter")  # enrolled with the Kitchen role: no orders.create
    refused = pay(client, order_id, "cash", "USD", "6.50")
    assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")
    assert client.put(BASE + "/exchange-rate", json={"lbp_per_usd": "1"}).status_code == 403
