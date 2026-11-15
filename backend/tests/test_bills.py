"""Bills and discounts with a mandatory reason (SCRUM-24) against migrated PostgreSQL."""

from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import DiscountReason, OrderDiscount
from scripts.seed import DISCOUNT_REASONS, seed_id
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api


def place_order(client, *lines):
    """Takeaway order; lines are (menu key, quantity). Returns the order id."""

    response = client.post(
        BASE + "/orders",
        headers={"Idempotency-Key": str(uuid4())},
        json={
            "channel": "takeaway",
            "lines": [
                {"menu_item_id": str(seed_id(f"menu:{key}")), "quantity": quantity}
                for key, quantity in lines
            ],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def reason_id(label="Long wait"):
    return str(seed_id(f"discount-reason:{label}"))


def discount(client, order_id, body, key=None):
    return client.post(
        BASE + f"/orders/{order_id}/discounts",
        headers={"Idempotency-Key": str(key or uuid4())},
        json=body,
    )


def discount_count(engine):
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(OrderDiscount))


def test_reasons_come_from_the_restaurants_configured_list(staff_api):
    client, _ = staff_api
    login(client)
    response = client.get(BASE + "/discount-reasons")
    assert response.status_code == 200, response.text
    assert [reason["label"] for reason in response.json()] == DISCOUNT_REASONS


def test_discount_needs_a_reason_and_is_recorded_on_the_bill(staff_api):
    client, engine = staff_api
    login(client)
    order_id = place_order(client, ("hummus", 2), ("lemonade", 1))  # 13.00 + 4.50

    missing = discount(client, order_id, {"percent": "10"})
    assert missing.status_code == 422
    assert missing.json()["code"] == "validation_error"
    assert missing.json()["details"][0]["location"] == ["body", "reason_id"]
    unknown = discount(client, order_id, {"reason_id": str(uuid4()), "percent": "10"})
    assert unknown.status_code == 422
    assert unknown.json()["code"] == "discount_reason_unknown"
    assert discount_count(engine) == 0

    given = discount(client, order_id, {"reason_id": reason_id(), "percent": "10"})
    assert given.status_code == 201, given.text
    bill = given.json()
    assert bill["subtotal"] == {"amount": "17.50", "currency": "USD"}
    # 10% of 17.50 is 1.75 exactly; the server computes it, never the client.
    assert bill["discount_total"] == {"amount": "1.75", "currency": "USD"}
    assert bill["total"] == {"amount": "15.75", "currency": "USD"}
    [saved] = bill["discounts"]
    assert (saved["reason"], saved["percent"], saved["applied_by"]) == (
        "Long wait",
        "10.00",
        "test.owner",
    )
    assert client.get(BASE + f"/orders/{order_id}/bill").json() == bill


def test_retry_with_the_same_key_gives_the_discount_once(staff_api):
    client, engine = staff_api
    login(client)
    order_id = place_order(client, ("chicken", 1))
    key = uuid4()
    body = {"reason_id": reason_id("Regular guest"), "amount": "2.00"}
    first = discount(client, order_id, body, key)
    replay = discount(client, order_id, body, key)
    assert (first.status_code, replay.status_code) == (201, 200)
    assert replay.json() == first.json()
    assert discount_count(engine) == 1

    changed = discount(client, order_id, {**body, "amount": "3.00"}, key)
    other_order = discount(client, place_order(client, ("fries", 1)), body, key)
    assert (changed.status_code, other_order.status_code) == (409, 409)
    assert changed.json()["code"] == "idempotency_key_reused"
    assert discount_count(engine) == 1


def test_discounts_never_exceed_what_is_owed(staff_api):
    client, engine = staff_api
    login(client)
    order_id = place_order(client, ("lemonade", 1))  # 4.50
    too_much = discount(client, order_id, {"reason_id": reason_id(), "amount": "4.51"})
    assert too_much.status_code == 409
    assert too_much.json()["code"] == "discount_exceeds_total"
    assert discount(client, order_id, {"reason_id": reason_id(), "amount": "4.00"}).status_code == (
        201
    )
    # 100% of the subtotal is more than the 0.50 still owed.
    rest = discount(client, order_id, {"reason_id": reason_id(), "percent": "100"})
    assert rest.json()["code"] == "discount_exceeds_total"
    tiny = discount(client, order_id, {"reason_id": reason_id(), "percent": "0.01"})
    assert (tiny.status_code, tiny.json()["code"]) == (422, "discount_too_small")
    both = discount(client, order_id, {"reason_id": reason_id(), "percent": "5", "amount": "1.00"})
    neither = discount(client, order_id, {"reason_id": reason_id()})
    assert both.status_code == neither.status_code == 422
    assert discount_count(engine) == 1


def test_retired_reason_is_refused(staff_api):
    client, engine = staff_api
    login(client)
    with Session(engine) as session, session.begin():
        session.execute(
            update(DiscountReason)
            .where(DiscountReason.id == seed_id("discount-reason:Manager goodwill"))
            .values(active=False)
        )
    assert "Manager goodwill" not in [
        r["label"] for r in client.get(BASE + "/discount-reasons").json()
    ]
    order_id = place_order(client, ("hummus", 1))
    refused = discount(
        client, order_id, {"reason_id": reason_id("Manager goodwill"), "percent": "10"}
    )
    assert refused.json()["code"] == "discount_reason_unknown"


def test_staff_without_the_discount_grant_are_refused(staff_api):
    client, engine = staff_api
    login(client)
    order_id = place_order(client, ("hummus", 1))
    enroll(client, "Waiter")
    login(client, "test.waiter")
    assert client.get(BASE + "/discount-reasons").status_code == 403
    refused = discount(client, order_id, {"reason_id": reason_id(), "percent": "10"})
    assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")
    # Waiters still read bills.
    assert client.get(BASE + f"/orders/{order_id}/bill").status_code == 200
    assert discount_count(engine) == 0


def test_todays_bills_show_what_is_owed_after_discounts(staff_api):
    client, _ = staff_api
    login(client)
    first = place_order(client, ("hummus", 1))
    second = place_order(client, ("chicken", 2))
    discount(client, second, {"reason_id": reason_id("Dish not right"), "amount": "3.00"})
    listed = client.get(BASE + "/bills")
    assert listed.status_code == 200, listed.text
    totals = {bill["order_id"]: bill["total"]["amount"] for bill in listed.json()}
    assert totals[first] == "6.50"
    assert totals[second] == "30.00"
    numbers = [int(bill["display_number"]) for bill in listed.json()]
    assert numbers == sorted(numbers, reverse=True)
    assert client.get(BASE + f"/orders/{uuid4()}/bill").json()["code"] == "order_not_found"
