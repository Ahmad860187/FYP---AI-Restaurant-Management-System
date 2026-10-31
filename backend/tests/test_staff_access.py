"""Real session/permission boundaries against migrated PostgreSQL."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db import get_engine, get_session
from app.main import app
from app.models import StaffAudit, StaffMember, StaffRole, StaffSession, StaffUser
from app.staff_auth import HASHER, cookie_name, digest
from scripts.seed import RESTAURANT_ID, run, seed_id
from scripts.staff import bootstrap

BASE = f"/api/v1/restaurants/{RESTAURANT_ID}"
PASSWORD = "synthetic-test-password-48"


@pytest.fixture
def staff_api(migrated_engine, monkeypatch):
    monkeypatch.setenv("STAFF_ALLOWED_ORIGINS", "http://testserver")
    monkeypatch.setenv("APP_ENV", "development")
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE restaurants, staff_users, staff_login_limits CASCADE"))
    run(migrated_engine)
    with Session(migrated_engine) as session:
        bootstrap(session, RESTAURANT_ID, "test.owner", PASSWORD)

    def sessions():
        with Session(migrated_engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_session] = sessions
    app.dependency_overrides[get_engine] = lambda: migrated_engine
    try:
        with TestClient(app, headers={"Origin": "http://testserver"}) as client:
            yield client, migrated_engine
    finally:
        app.dependency_overrides.clear()


def login(client, name="test.owner"):
    response = client.post("/api/v1/staff/session", json={"login": name, "password": PASSWORD})
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    return response


def enroll(client, role_name="Waiter"):
    roles = client.get(BASE + "/staff/roles").json()
    role = next(r for r in roles if r["name"] == role_name)
    response = client.post(
        BASE + "/staff/memberships",
        json={"login": "test.waiter", "password": PASSWORD, "role_id": role["id"]},
    )
    assert response.status_code == 201, response.text
    return role, response.json()


def test_guest_boundary_and_durable_anonymous_refusal(staff_api):
    client, engine = staff_api
    assert client.get(BASE + "/menu").status_code == 200
    assert client.get(BASE + "/stations").status_code == 401
    with Session(engine) as session:
        assert (
            session.scalar(
                select(StaffAudit).where(StaffAudit.action == "staff.authentication")
            ).outcome
            == "denied"
        )
    key = str(uuid4())
    response = client.post(
        BASE + "/orders",
        headers={"Idempotency-Key": key},
        json={
            "channel": "takeaway",
            "lines": [{"menu_item_id": str(seed_id("menu:hummus")), "quantity": 1}],
        },
    )
    assert response.status_code == 201
    url = BASE + "/orders/" + response.json()["id"]
    assert client.get(url).status_code == 401
    assert client.get(url, headers={"Order-Receipt-Key": str(uuid4())}).status_code == 401
    assert client.get(url, headers={"Order-Receipt-Key": key}).status_code == 200


def test_cookie_csrf_origin_logout_and_expiry(staff_api):
    client, engine = staff_api
    response = login(client)
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert client.get("/api/v1/staff/session").status_code == 200
    role = client.get(BASE + "/staff/roles").json()[0]
    path = BASE + f"/staff/roles/{role['id']}/permissions"
    body = {"version": role["version"], "permissions": []}
    assert client.put(path, json=body, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert (
        client.put(path, json=body, headers={"Origin": "https://foreign.invalid"}).status_code
        == 403
    )
    token = client.cookies.get(cookie_name())
    with Session(engine) as session:
        record = session.get(StaffSession, digest(token))
        record.last_seen = datetime.now(UTC) - timedelta(minutes=31)
        session.commit()
    assert client.get("/api/v1/staff/session").status_code == 401
    login(client)
    assert client.delete("/api/v1/staff/session").status_code == 204
    assert client.get("/api/v1/staff/session").status_code == 401


def test_live_grants_refusals_price_history_and_disable(staff_api):
    client, engine = staff_api
    login(client)
    role, member = enroll(client)
    login(client, "test.waiter")
    price_path = BASE + f"/menu-items/{seed_id('menu:hummus')}/price"
    assert client.put(price_path, json={"amount": "7.00"}).status_code == 403
    assert client.get(BASE + "/reports/order-count").status_code == 403
    assert client.get(BASE + "/staff/roles").status_code == 403
    assert client.get(f"/api/v1/restaurants/{uuid4()}/staff/access").status_code == 404
    with Session(engine) as session:
        denied = list(session.scalars(select(StaffAudit).where(StaffAudit.outcome == "denied")))
        assert {"menu.prices.update", "reports.read", "staff.manage"} <= {e.action for e in denied}
        role_record = session.get(StaffRole, role["id"])
        role_record.permissions = ["menu.prices.update", "reports.read"]
        session.commit()
    assert client.get(BASE + "/reports/order-count").status_code == 200
    assert client.put(price_path, json={"amount": "7.00"}).status_code == 200
    menu = client.get(BASE + "/menu").json()
    assert (
        next(i for i in menu["items"] if i["id"] == str(seed_id("menu:hummus")))["price"]["amount"]
        == "7.00"
    )
    with Session(engine) as session:
        session.get(StaffMember, member["id"]).active = False
        session.commit()
    assert client.get(BASE + "/reports/order-count").status_code == 404


def test_owner_grants_versions_unknown_keys_and_owner_protection(staff_api):
    client, _ = staff_api
    login(client)
    role, _ = enroll(client)
    path = BASE + f"/staff/roles/{role['id']}/permissions"
    all_sensitive = [
        "discounts.apply",
        "orders.void",
        "payments.refund",
        "menu.prices.update",
        "reports.read",
    ]
    assert client.put(path, json={"version": 1, "permissions": ["staff.manage"]}).status_code == 422
    assert client.put(path, json={"version": 1, "permissions": all_sensitive}).status_code == 200
    assert client.put(path, json={"version": 1, "permissions": []}).status_code == 409
    assert client.put(path, json={"version": 2, "permissions": []}).status_code == 200
    owner = next(m for m in client.get(BASE + "/staff/memberships").json() if m["owner"])
    assert (
        client.patch(
            BASE + f"/staff/memberships/{owner['id']}",
            json={"role_id": role["id"], "active": False},
        ).status_code
        == 409
    )
    assert (
        client.post(
            BASE + "/staff/memberships",
            json={"login": "other", "password": PASSWORD, "role_id": role["id"], "is_owner": True},
        ).status_code
        == 422
    )
    assert client.get(BASE + "/staff/access-events").status_code == 200


def test_wrong_password_throttled_and_password_not_stored(staff_api):
    client, engine = staff_api
    for _ in range(10):
        assert (
            client.post(
                "/api/v1/staff/session", json={"login": "missing", "password": "incorrect"}
            ).status_code
            == 401
        )
    assert (
        client.post(
            "/api/v1/staff/session", json={"login": "missing", "password": "incorrect"}
        ).status_code
        == 429
    )
    with Session(engine) as session:
        user = session.scalar(select(StaffUser).where(StaffUser.login == "test.owner"))
        assert user.password_hash != PASSWORD and HASHER.verify(user.password_hash, PASSWORD)
        with pytest.raises(ValueError, match="Owner already exists"):
            bootstrap(session, RESTAURANT_ID, "other.owner", PASSWORD)


@pytest.mark.parametrize(
    "permission",
    ["discounts.apply", "orders.void", "payments.refund", "menu.prices.update", "reports.read"],
)
def test_each_sensitive_key_denies_by_default_then_uses_live_grant(staff_api, permission):
    from starlette.requests import Request

    from app.errors import ApiError
    from app.staff_auth import Identity, require

    client, engine = staff_api
    login(client)
    role, member = enroll(client)
    login(client, "test.waiter")
    request = Request({"type": "http", "method": "POST"})
    with Session(engine, expire_on_commit=False) as session:
        user = session.get(StaffUser, session.get(StaffMember, member["id"]).user_id)
        record = session.get(StaffSession, digest(client.cookies.get(cookie_name())))
        identity = Identity(user, record)
        with pytest.raises(ApiError) as denied:
            require(permission)(RESTAURANT_ID, request, session, engine, identity)
        assert denied.value.status_code == 403
        session.get(StaffRole, role["id"]).permissions = [permission]
        session.commit()
        assert (
            permission
            in require(permission)(RESTAURANT_ID, request, session, engine, identity).permissions
        )
        session.rollback()
        with pytest.raises(ApiError):
            require("future.unknown")(RESTAURANT_ID, request, session, engine, identity)


def test_password_change_revokes_all_sessions(staff_api):
    client, engine = staff_api
    login(client)
    first = client.cookies.get(cookie_name())
    login(client)
    assert (
        client.put(
            "/api/v1/staff/password",
            json={"current_password": "wrong", "new_password": "replacement-password-48"},
        ).status_code
        == 403
    )
    assert (
        client.put(
            "/api/v1/staff/password",
            json={"current_password": PASSWORD, "new_password": "replacement-password-48"},
        ).status_code
        == 204
    )
    assert client.get("/api/v1/staff/session").status_code == 401
    with Session(engine) as session:
        assert session.get(StaffSession, digest(first)) is None
        assert not list(session.scalars(select(StaffSession)))
    assert (
        client.post(
            "/api/v1/staff/session", json={"login": "test.owner", "password": PASSWORD}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/staff/session",
            json={"login": "test.owner", "password": "replacement-password-48"},
        ).status_code
        == 200
    )


def test_cross_tenant_role_links_rejected_by_api_and_database(staff_api):
    from sqlalchemy.exc import IntegrityError

    from app.models import Restaurant

    client, engine = staff_api
    login(client)
    _, member = enroll(client)
    with Session(engine) as session:
        restaurant = Restaurant(name="Synthetic second restaurant")
        session.add(restaurant)
        session.flush()
        role = StaffRole(restaurant_id=restaurant.id, name="Foreign role", permissions=[])
        session.add(role)
        session.commit()
        foreign_role = str(role.id)
        foreign_restaurant = str(restaurant.id)
    assert client.get(f"/api/v1/restaurants/{foreign_restaurant}/staff/roles").status_code == 404
    assert (
        client.patch(
            BASE + f"/staff/memberships/{member['id']}",
            json={"role_id": foreign_role, "active": True},
        ).status_code
        == 404
    )
    with Session(engine) as session:
        session.get(StaffMember, member["id"]).role_id = foreign_role
        with pytest.raises(IntegrityError) as error:
            session.commit()
        assert (
            error.value.orig.diag.constraint_name
            == "fk_staff_memberships_restaurant_id_staff_roles"
        )
        session.rollback()


def test_audit_failure_denies_without_business_change(staff_api, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError

    from app import staff_auth

    client, _ = staff_api
    login(client)
    enroll(client)
    login(client, "test.waiter")

    class BrokenAuditSession:
        def __init__(self, engine):
            raise SQLAlchemyError("Synthetic audit failure")

    monkeypatch.setattr(staff_auth, "Session", BrokenAuditSession)
    response = client.put(
        BASE + f"/menu-items/{seed_id('menu:hummus')}/price", json={"amount": "99.00"}
    )
    assert response.status_code == 503 and response.json()["code"] == "audit_unavailable"
    item = next(
        i
        for i in client.get(BASE + "/menu").json()["items"]
        if i["id"] == str(seed_id("menu:hummus"))
    )
    assert item["price"]["amount"] == "6.50"
