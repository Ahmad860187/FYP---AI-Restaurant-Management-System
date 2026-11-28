"""Synthetic setup is repeatable without resetting passwords, stock or other tenants."""

from datetime import datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app import models as db
from app.db import get_engine, get_session
from app.main import app
from app.recipes import change_ingredient_cost
from app.staff_auth import HASHER
from app.stock import stock_on_hand
from scripts.demo_setup import ACCOUNTS, demo_id, setup, validate_target
from scripts.seed import RESTAURANT_ID as R
from scripts.seed import seed_id

PASSWORD = "synthetic-rehearsal-password"
BASE = f"/api/v1/restaurants/{R}"


@pytest.fixture
def empty_demo(migrated_engine, monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE restaurants, staff_users, staff_login_limits CASCADE"))
    yield migrated_engine
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE restaurants, staff_users, staff_login_limits CASCADE"))


def test_refuses_wrong_database_and_production_before_connecting(monkeypatch):
    for name in ("restaurant", "production", "restaurant_dev"):
        engine = create_engine(f"postgresql+psycopg://localhost/{name}")
        with pytest.raises(ValueError, match="dedicated"):
            validate_target(engine)
    monkeypatch.setenv("APP_ENV", "production")
    engine = create_engine("postgresql+psycopg://localhost/rehearsal_demo")
    with pytest.raises(ValueError, match="production"):
        validate_target(engine)


def test_rerun_preserves_password_and_stock(empty_demo):
    first = setup(empty_demo, PASSWORD)
    with Session(empty_demo) as session:
        hashes = {u.login: u.password_hash for u in session.scalars(select(db.StaffUser))}
        assert len(hashes) == len(ACCOUNTS) == 5
        assert all(HASHER.verify(value, PASSWORD) for value in hashes.values())
        session.add(
            db.StockMovement(
                restaurant_id=R,
                ingredient_id=demo_id("bread"),
                kind="adjustment",
                quantity=Decimal(-3),
            )
        )
        session.commit()
        before = stock_on_hand(session, R)
        costs = {i.id: i.unit_cost for i in session.scalars(select(db.Ingredient))}
        history = list(session.execute(select(db.IngredientCostChange.__table__)).all())
    second = setup(empty_demo, "a-different-demo-password")
    assert first["created"] is True and second["created"] is False
    assert PASSWORD not in str(first)
    assert "supplied password was ignored" in second["passwords"]
    with Session(empty_demo) as session:
        assert stock_on_hand(session, R) == before
        assert {i.id: i.unit_cost for i in session.scalars(select(db.Ingredient))} == costs
        assert list(session.execute(select(db.IngredientCostChange.__table__)).all()) == history
        assert {u.login: u.password_hash for u in session.scalars(select(db.StaffUser))} == hashes
        assert session.scalar(select(func.count()).select_from(db.Recipe)) == 2
        assert session.scalar(select(func.count()).select_from(db.Modifier)) == 3
        assert (
            session.scalar(
                select(func.count())
                .select_from(db.StaffAudit)
                .where(db.StaffAudit.action == "demo.setup")
            )
            == 1
        )


def test_price_history_records_above_and_below_five_percent(empty_demo):
    setup(empty_demo, PASSWORD)
    with Session(empty_demo) as session:
        changes = {
            change.ingredient_id: change
            for change in session.scalars(select(db.IngredientCostChange))
        }
        assert len(changes) == 2
        for key, old, new in [
            ("chicken", "0.012000", "0.014400"),
            ("bread", "0.300000", "0.306000"),
        ]:
            change = changes[demo_id(key)]
            assert (change.old_unit_cost, change.new_unit_cost) == (Decimal(old), Decimal(new))
            assert change.changed_by == demo_id("user:owner")
            assert session.get(db.Ingredient, demo_id(key)).unit_cost == Decimal(new)
        # Later rehearsal activity must survive setup too, without resetting a cost
        # or adding the two initial events again.
        change_ingredient_cost(session, R, demo_id("chicken"), Decimal("0.015000"))
        session.commit()
    setup(empty_demo, PASSWORD)
    with Session(empty_demo) as session:
        assert session.scalar(select(func.count()).select_from(db.IngredientCostChange)) == 3
        assert session.get(db.Ingredient, demo_id("chicken")).unit_cost == Decimal("0.015000")


def test_price_history_is_visible_in_the_completed_day_brief(empty_demo, monkeypatch):
    setup(empty_demo, PASSWORD)
    monkeypatch.setenv("STAFF_ALLOWED_ORIGINS", "http://testserver")

    def sessions():
        with Session(empty_demo, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_session] = sessions
    app.dependency_overrides[get_engine] = lambda: empty_demo
    try:
        with TestClient(app, headers={"Origin": "http://testserver"}) as client:
            login = client.post(
                "/api/v1/staff/session", json={"login": "demo.owner", "password": PASSWORD}
            )
            assert login.status_code == 200, login.text
            response = client.get(BASE + "/insights/brief")
            assert response.status_code == 200, response.text
            brief = response.json()
            rises = {rise["ingredient_id"]: rise for rise in brief["price_rises"]}
            chicken = rises[str(demo_id("chicken"))]
            assert (chicken["old_unit_cost"], chicken["new_unit_cost"]) == ("0.012000", "0.014400")
            assert chicken["name"] == "Demo chicken"
            used = brief["sales"]["interpretation"]["period"]
            assert (
                datetime.fromisoformat(used["starts_at"])
                <= datetime.fromisoformat(chicken["changed_at"])
                < datetime.fromisoformat(used["ends_at"])
            )
    finally:
        app.dependency_overrides.clear()


def test_unrecognized_tenant_and_short_password_leave_database_unchanged(empty_demo):
    with pytest.raises(ValueError, match="password"):
        setup(empty_demo, "short")
    with Session(empty_demo) as session:
        assert session.scalar(select(func.count()).select_from(db.Restaurant)) == 0
        session.add(db.Restaurant(id=uuid4(), name="Unrelated synthetic tenant"))
        session.commit()
    with pytest.raises(ValueError, match="recognized"):
        setup(empty_demo, PASSWORD)
    with Session(empty_demo) as session:
        assert session.scalar(select(func.count()).select_from(db.Restaurant)) == 1
        assert session.scalar(select(func.count()).select_from(db.StaffUser)) == 0


def test_failed_setup_rolls_back_all_seed_data(empty_demo, monkeypatch):
    def fail(_, **_kwargs):
        raise ValueError("synthetic setup failure")

    monkeypatch.setattr("scripts.demo_setup._kitchen", fail)
    with pytest.raises(ValueError, match="synthetic setup failure"):
        setup(empty_demo, PASSWORD)
    with Session(empty_demo) as session:
        assert session.scalar(select(func.count()).select_from(db.Restaurant)) == 0
        assert session.scalar(select(func.count()).select_from(db.StaffUser)) == 0


def test_cli_works_in_an_image_without_git_and_does_not_print_password(
    empty_demo, monkeypatch, capsys
):
    from scripts import demo_setup

    monkeypatch.setattr("sys.argv", ["demo_setup"])
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    monkeypatch.delenv("DEMO_SOURCE_REVISION", raising=False)
    monkeypatch.setattr(demo_setup, "get_engine", lambda: empty_demo)

    def missing_git(*args, **kwargs):
        raise FileNotFoundError("git is absent in the runtime image")

    monkeypatch.setattr(demo_setup.subprocess, "run", missing_git)
    demo_setup.main()
    output = capsys.readouterr().out
    assert '"source_revision": "unknown"' in output
    assert PASSWORD not in output and "postgresql" not in output


def test_guest_modifier_order_reaches_kitchen_and_deducts_only_used_stock(empty_demo, monkeypatch):
    setup(empty_demo, PASSWORD)
    monkeypatch.setenv("STAFF_ALLOWED_ORIGINS", "http://testserver")

    def sessions():
        with Session(empty_demo, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_session] = sessions
    app.dependency_overrides[get_engine] = lambda: empty_demo
    try:
        with TestClient(app, headers={"Origin": "http://testserver"}) as client:
            menu = client.get(BASE + "/menu").json()
            chicken = next(
                item for item in menu["items"] if item["id"] == str(seed_id("menu:chicken"))
            )
            assert {m["name"] for m in chicken["modifiers"]} == {
                "No bread",
                "No sauce",
                "Extra halloumi",
            }
            key = str(uuid4())
            body = {
                "channel": "dine_in",
                "table_label": "T1",
                "lines": [
                    {
                        "menu_item_id": chicken["id"],
                        "quantity": 1,
                        "modifier_ids": [str(demo_id("no_bread")), str(demo_id("extra_halloumi"))],
                    }
                ],
            }
            response = client.post(BASE + "/orders", json=body, headers={"Idempotency-Key": key})
            assert response.status_code == 201, response.text
            order = response.json()
            assert Decimal(order["total"]["amount"]) == Decimal("16.50")
            assert order["total"]["currency"] == "USD"
            with Session(empty_demo) as session:
                assert set(
                    session.scalar(
                        select(db.OrderItem).where(db.OrderItem.order_id == order["id"])
                    ).allergens
                ) == {"Milk", "Sesame"}
            assert client.post(
                BASE + "/orders", json=body, headers={"Idempotency-Key": key}
            ).status_code in (200, 201)
            login = client.post(
                "/api/v1/staff/session", json={"login": "demo.kitchen", "password": PASSWORD}
            )
            assert login.status_code == 200, login.text
            client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
            tickets = client.get(BASE + f"/stations/{seed_id('station:grill')}/queue")
            assert tickets.status_code == 200, tickets.text
            assert order["id"] in tickets.text
            assert client.get(BASE + "/staff/roles").status_code == 403
        with Session(empty_demo) as session:
            stock = stock_on_hand(session, R)
            assert stock[demo_id("bread")] == Decimal(100)
            assert stock[demo_id("chicken")] == Decimal(9750)
            assert stock[demo_id("halloumi")] == Decimal(1950)
            assert stock[demo_id("tahini")] == Decimal(1992)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("account", ACCOUNTS)
def test_each_demo_account_authenticates_with_expected_boundaries(empty_demo, monkeypatch, account):
    setup(empty_demo, PASSWORD)
    monkeypatch.setenv("STAFF_ALLOWED_ORIGINS", "http://testserver")

    def sessions():
        with Session(empty_demo, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_session] = sessions
    app.dependency_overrides[get_engine] = lambda: empty_demo
    try:
        with TestClient(app, headers={"Origin": "http://testserver"}) as client:
            response = client.post(
                "/api/v1/staff/session", json={"login": "demo." + account, "password": PASSWORD}
            )
            assert response.status_code == 200, response.text
            client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
            allowed = (
                "/staff/roles"
                if account == "owner"
                else (
                    f"/stations/{seed_id('station:grill')}/queue"
                    if account == "kitchen"
                    else "/bills"
                )
            )
            assert client.get(BASE + allowed).status_code == 200
            if account == "owner":
                # Even an owner cannot cross a tenant boundary.
                assert client.get(f"/api/v1/restaurants/{uuid4()}/staff/roles").status_code == 404
            else:
                assert client.get(BASE + "/staff/roles").status_code == 403
            if account == "kitchen":
                assert client.get(BASE + "/bills").status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_cli_migrate_refuses_unrelated_database_before_alembic(empty_demo, monkeypatch):
    from scripts import demo_setup

    with Session(empty_demo) as session:
        session.add(db.Restaurant(id=uuid4(), name="Unrelated synthetic restaurant"))
        session.commit()
    monkeypatch.setattr("sys.argv", ["demo_setup", "--migrate"])
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    monkeypatch.setattr(demo_setup, "get_engine", lambda: empty_demo)
    calls = []
    monkeypatch.setattr(demo_setup.command, "upgrade", lambda *args: calls.append(args))
    with pytest.raises(SystemExit) as error:
        demo_setup.main()
    assert error.value.code == 2
    assert calls == []
