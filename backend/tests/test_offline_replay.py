"""Queued offline work is applied exactly once when retransmitted (SCRUM-114, US-048a)."""

from uuid import uuid4

from tests.test_ordering_api import api as api
from tests.test_ordering_api import body, counts, post


def test_a_retransmitted_offline_queue_applies_each_order_once(api):
    client, engine = api
    queue = [
        (uuid4(), body("hummus")),
        (uuid4(), body("chicken", channel="dine_in")),
        (uuid4(), body("fries", "lemonade")),
    ]
    before = counts(engine)
    first = [post(client, payload, key) for key, payload in queue]
    # The till never saw those answers, so it sends the whole queue again, in another order.
    again = [post(client, payload, key) for key, payload in reversed(queue)]
    once_more = [post(client, payload, key) for key, payload in queue]

    assert [r.status_code for r in first] == [201, 201, 201]
    assert [r.status_code for r in again + once_more] == [200] * 6
    created = {r.json()["id"]: r.json()["display_number"] for r in first}
    for response in again + once_more:
        assert created[response.json()["id"]] == response.json()["display_number"]
    orders, items, events, numbers = (b - a for a, b in zip(before, counts(engine), strict=True))
    assert (orders, items, events, numbers) == (3, 4, 4, 3)


def test_a_key_is_never_spent_on_different_queued_work(api):
    client, engine = api
    key = uuid4()
    assert post(client, body("hummus"), key).status_code == 201
    before = counts(engine)
    conflict = post(client, body("chicken"), key)
    assert (conflict.status_code, conflict.json()["code"]) == (409, "idempotency_key_reused")
    assert counts(engine) == before
