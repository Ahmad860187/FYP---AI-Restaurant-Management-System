"""SCRUM-38 (US-009): mark a dish unavailable everywhere at once, with when and why.

AC1: once marked unavailable the dish cannot be ordered on any channel (they all use
the same menu read and order check). AC2: each period stores its time and reason and
is closed when the dish is restored.
"""

import uuid
from datetime import datetime

import pytest
from sqlalchemy import Connection, Engine, delete, func, insert, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.availability import (
    AvailabilityError,
    MenuItemNotFoundError,
    mark_unavailable,
    restore,
)
from app.models import MenuItem, MenuItemUnavailability, StaffUser
from app.ordering import get_menu
from scripts import seed as seed_module
from tests import test_ordering_api as ordering_api
from tests.test_staff_access import enroll, login
from tests.test_staff_access import staff_api as staff_api

R = seed_module.RESTAURANT_ID
HUMMUS = seed_module.seed_id("menu:hummus")
CAKE = seed_module.seed_id("menu:cake")  # seeded as unavailable
AVAILABILITY_URL = f"{ordering_api.BASE}/menu-items/{HUMMUS}/availability"


@pytest.fixture
def session(connection: Connection):
    with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
        seed_module.seed(session)
        session.flush()
        yield session


@pytest.fixture
def chef(session: Session) -> uuid.UUID:
    user = StaffUser(login="chef.availability", password_hash="synthetic-hash")
    session.add(user)
    session.flush()
    return user.id


@pytest.fixture
def committed(migrated_engine: Engine):
    """Seeded data committed for real, for tests that need two connections at once."""

    def reset() -> None:
        with migrated_engine.begin() as connection:
            connection.execute(text("TRUNCATE restaurants, staff_users RESTART IDENTITY CASCADE"))
        seed_module.run(migrated_engine)

    reset()
    yield migrated_engine
    reset()


def _periods(session: Session, item_id: uuid.UUID) -> list[MenuItemUnavailability]:
    return list(
        session.scalars(
            select(MenuItemUnavailability)
            .where(MenuItemUnavailability.menu_item_id == item_id)
            .order_by(MenuItemUnavailability.started_at, MenuItemUnavailability.id)
        )
    )


def _menu_available(session: Session, item_id: uuid.UUID) -> bool:
    return next(item.available for item in get_menu(session, R).items if item.id == item_id)


# --- service ----------------------------------------------------------------------------


def test_marking_unavailable_hides_the_dish_and_records_when_and_why(session: Session, chef):
    period = mark_unavailable(
        session, R, HUMMUS, reason="sold_out", note="  Out of chickpeas  ", by=chef
    )

    assert session.get(MenuItem, HUMMUS).is_available is False
    assert _menu_available(session, HUMMUS) is False
    session.refresh(period)
    assert (period.reason, period.note, period.started_by) == ("sold_out", "Out of chickpeas", chef)
    assert isinstance(period.started_at, datetime) and period.ended_at is None
    assert _periods(session, HUMMUS) == [period]


def test_second_tap_keeps_the_first_period(session: Session):
    first = mark_unavailable(session, R, HUMMUS, reason="sold_out")
    again = mark_unavailable(session, R, HUMMUS, reason="equipment", note="Fryer down")

    assert again is first
    assert (again.reason, again.note) == ("sold_out", None)
    assert len(_periods(session, HUMMUS)) == 1


def test_restoring_closes_the_period_and_the_dish_can_be_sold_again(session: Session, chef):
    period = mark_unavailable(session, R, HUMMUS, reason="sold_out")

    closed = restore(session, R, HUMMUS, by=chef)

    assert closed is period
    session.refresh(period)
    assert period.ended_at is not None and period.ended_at >= period.started_at
    assert period.ended_by == chef
    assert session.get(MenuItem, HUMMUS).is_available is True
    assert _menu_available(session, HUMMUS) is True

    # The next run-out is a new period; the closed one stays as history.
    mark_unavailable(session, R, HUMMUS, reason="missing_ingredient")
    reasons = [(p.reason, p.ended_at is None) for p in _periods(session, HUMMUS)]
    assert reasons == [("sold_out", False), ("missing_ingredient", True)]


def test_restoring_an_available_dish_changes_nothing_but_the_flag(session: Session):
    assert restore(session, R, HUMMUS) is None
    assert session.get(MenuItem, HUMMUS).is_available is True
    assert _periods(session, HUMMUS) == []


def test_seeded_unavailable_dish_has_an_open_period(session: Session):
    assert session.get(MenuItem, CAKE).is_available is False
    [period] = _periods(session, CAKE)
    assert period.ended_at is None

    assert restore(session, R, CAKE) is period


def test_reseeding_keeps_a_restored_dish_restored(session: Session):
    # Upgrade: the migration gives an already-unavailable dish an open "other" period.
    session.execute(
        delete(MenuItemUnavailability).where(MenuItemUnavailability.menu_item_id == CAKE)
    )
    session.add(MenuItemUnavailability(restaurant_id=R, menu_item_id=CAKE, reason="other"))
    session.flush()

    restore(session, R, CAKE)
    seed_module.seed(session)
    session.flush()

    assert session.get(MenuItem, CAKE).is_available is True
    assert [(p.reason, p.ended_at is None) for p in _periods(session, CAKE)] == [("other", False)]


def test_reseeding_does_not_open_a_second_period(session: Session):
    seed_module.seed(session)
    session.flush()
    assert [p.ended_at is None for p in _periods(session, CAKE)] == [True]


@pytest.mark.parametrize(
    ("reason", "note"), [("broken", None), ("", None), ("sold_out", "x" * 141)]
)
def test_invalid_reason_or_note_is_rejected_and_nothing_changes(session: Session, reason, note):
    with pytest.raises(AvailabilityError):
        mark_unavailable(session, R, HUMMUS, reason=reason, note=note)

    assert session.get(MenuItem, HUMMUS).is_available is True
    assert _periods(session, HUMMUS) == []


def test_blank_note_is_stored_as_no_note(session: Session):
    assert mark_unavailable(session, R, HUMMUS, reason="other", note="   ").note is None


def test_unknown_or_other_restaurants_dish_is_refused(session: Session):
    with pytest.raises(MenuItemNotFoundError):
        mark_unavailable(session, R, uuid.uuid4(), reason="sold_out")
    with pytest.raises(MenuItemNotFoundError):
        mark_unavailable(session, uuid.uuid4(), HUMMUS, reason="sold_out")
    with pytest.raises(MenuItemNotFoundError):
        restore(session, uuid.uuid4(), HUMMUS)


# --- database rules ---------------------------------------------------------------------


def _rejected_by(connection: Connection, statement) -> str | None:
    savepoint = connection.begin_nested()
    with pytest.raises(DBAPIError) as caught:
        connection.execute(statement)
    savepoint.rollback()
    return caught.value.orig.diag.constraint_name


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"menu_item_id": CAKE}, "uq_menu_item_unavailability_open"),  # cake is already off
        ({"reason": "broken"}, "ck_menu_item_unavailability_reason_known"),
        ({"note": "  "}, "ck_menu_item_unavailability_note_not_blank"),
        (
            {"started_at": func.now(), "ended_at": func.now() - func.make_interval(0, 0, 0, 1)},
            "ck_menu_item_unavailability_ends_after_start",
        ),
        ({"restaurant_id": uuid.uuid4()}, "fk_menu_item_unavailability_restaurant_id_menu_items"),
    ],
)
def test_unavailability_constraints(session: Session, connection, values, expected):
    row = {"restaurant_id": R, "menu_item_id": HUMMUS, "reason": "sold_out", **values}
    statement = insert(MenuItemUnavailability.__table__).values(**row)
    assert _rejected_by(connection, statement) == expected


def test_ended_by_needs_an_end_time(session: Session, connection, chef):
    statement = insert(MenuItemUnavailability.__table__).values(
        restaurant_id=R, menu_item_id=HUMMUS, reason="sold_out", ended_by=chef
    )
    assert _rejected_by(connection, statement) == (
        "ck_menu_item_unavailability_ended_by_only_when_ended"
    )


# --- two devices at once (committed transactions) ---------------------------------------


def test_restore_that_began_before_the_period_still_ends_after_it(committed: Engine):
    with Session(committed) as late, late.begin():
        late.execute(text("SELECT 1"))  # this transaction's now() is fixed from here

        with Session(committed) as early, early.begin():
            mark_unavailable(early, R, HUMMUS, reason="sold_out")

        period_id = restore(late, R, HUMMUS).id

    with Session(committed) as session:
        [stored] = _periods(session, HUMMUS)
        assert stored.id == period_id
        assert stored.ended_at >= stored.started_at
        assert session.get(MenuItem, HUMMUS).is_available is True


def _flip_elsewhere(engine: Engine, item: uuid.UUID, to_available: bool) -> None:
    with Session(engine) as other, other.begin():  # another kitchen device
        if to_available:
            restore(other, R, item)
        else:
            mark_unavailable(other, R, item, reason="sold_out")


def _state(engine: Engine, item: uuid.UUID) -> tuple[bool, int]:
    with Session(engine) as session:
        open_periods = [p for p in _periods(session, item) if p.ended_at is None]
        return session.get(MenuItem, item).is_available, len(open_periods)


def test_restore_rereads_a_dish_the_session_already_holds(committed: Engine):
    with Session(committed) as stale, stale.begin():
        cached = stale.get(MenuItem, HUMMUS)  # held, so the session keeps it as "on"
        assert cached.is_available is True
        _flip_elsewhere(committed, HUMMUS, to_available=False)
        restore(stale, R, HUMMUS)

    assert _state(committed, HUMMUS) == (True, 0)


def test_mark_unavailable_rereads_a_dish_the_session_already_holds(committed: Engine):
    with Session(committed) as stale, stale.begin():
        cached = stale.get(MenuItem, CAKE)  # held, so the session keeps it as "off"
        assert cached.is_available is False
        _flip_elsewhere(committed, CAKE, to_available=True)
        mark_unavailable(stale, R, CAKE, reason="equipment")

    assert _state(committed, CAKE) == (False, 1)


# --- every channel, through the real HTTP API (AC1) -------------------------------------


def test_kitchen_can_mark_and_restore_a_dish_across_all_channels(staff_api):
    client, engine = staff_api
    login(client)
    enroll(client, "Kitchen")
    cook_id = uuid.UUID(login(client, "test.waiter").json()["user_id"])
    menu_url = f"{ordering_api.BASE}/menu"

    def available() -> bool:
        items = client.get(menu_url).json()["items"]
        return next(item["available"] for item in items if item["id"] == str(HUMMUS))

    marked = client.put(
        AVAILABILITY_URL,
        json={"status": "unavailable", "reason": "sold_out", "note": "  Out of chickpeas  "},
    )
    assert marked.status_code == 200, marked.text
    assert marked.json() == {"menu_item_id": str(HUMMUS), "available": False}
    assert available() is False
    for channel in ("takeaway", "dine_in"):
        refused = ordering_api.post(client, ordering_api.body("hummus", channel=channel))
        assert refused.status_code == 422
        assert refused.json()["code"] == "menu_item_unavailable"

    repeated = client.put(AVAILABILITY_URL, json={"status": "unavailable", "reason": "other"})
    assert repeated.json() == marked.json()

    restored = client.put(AVAILABILITY_URL, json={"status": "available"})
    assert restored.status_code == 200, restored.text
    assert restored.json() == {"menu_item_id": str(HUMMUS), "available": True}
    assert available() is True
    for channel in ("takeaway", "dine_in"):
        assert (
            ordering_api.post(client, ordering_api.body("hummus", channel=channel)).status_code
            == 201
        )

    with Session(engine) as session:
        [period] = _periods(session, HUMMUS)
        assert (period.reason, period.note) == ("sold_out", "Out of chickpeas")
        assert period.started_by == period.ended_by == cook_id
        assert period.ended_at is not None and period.ended_at >= period.started_at


def test_availability_requires_kitchen_grant_and_valid_input(staff_api):
    client, engine = staff_api
    update = {"status": "unavailable", "reason": "sold_out"}
    assert client.put(AVAILABILITY_URL, json=update).status_code == 401
    login(client)
    enroll(client)
    login(client, "test.waiter")
    assert client.put(AVAILABILITY_URL, json=update).json()["code"] == "permission_denied"

    login(client)
    assert (
        client.put(AVAILABILITY_URL, json=update, headers={"X-CSRF-Token": ""}).status_code == 403
    )
    assert (
        client.put(AVAILABILITY_URL, json=update, headers={"Origin": "http://other"}).status_code
        == 403
    )
    for body in (
        {"status": "unavailable"},
        {"status": "unavailable", "reason": "unknown"},
        {**update, "note": "x" * 141},
        {**update, "note": "\0"},
        {"status": "available", "reason": "sold_out"},
    ):
        assert client.put(AVAILABILITY_URL, json=body).status_code == 422
    missing = client.put(AVAILABILITY_URL.replace(str(HUMMUS), str(uuid.uuid4())), json=update)
    assert missing.status_code == 404 and missing.json()["code"] == "menu_item_not_found"
    foreign = client.put(AVAILABILITY_URL.replace(str(R), str(uuid.uuid4())), json=update)
    assert foreign.status_code == 404 and foreign.json()["code"] == "not_found"
    with Session(engine) as session:
        assert _menu_available(session, HUMMUS) is True
        assert _periods(session, HUMMUS) == []
