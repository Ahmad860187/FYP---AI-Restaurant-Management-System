"""Real-record brief tests; clock fixed to Saturday after Friday's business day."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as db
from app.insights import metrics
from scripts.seed import RESTAURANT_ID as R
from scripts.seed import seed_id
from tests.test_insights import OTHER_ID, utc
from tests.test_insights import friday as friday
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api

URL = BASE + "/insights/brief"


@pytest.fixture
def saturday(monkeypatch):
    original = metrics._restaurant

    def context(session, tenant):
        values = dict(original(session, tenant)._mapping)
        values.update(today=date(2026, 11, 14), now=utc("2026-11-14T10:00"))
        assert session.connection().get_isolation_level() == "REPEATABLE READ"
        return SimpleNamespace(**values)

    monkeypatch.setattr(metrics, "_restaurant", context)


def test_brief_uses_completed_business_day_exact_sales_and_no_forecast(friday, saturday):
    client, engine, _ = friday
    response = client.get(URL)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    brief = response.json()
    assert brief["business_date"] == "2026-11-13"
    used = brief["sales"]["interpretation"]["period"]
    assert (used["starts_at"], used["ends_at"]) == ("2026-11-13T02:00:00Z", "2026-11-14T02:00:00Z")
    figures = {m["name"]: m["value"] for m in brief["sales"]["rows"][0]["measures"]}
    assert figures["net_sales"] == "22.25" and figures["orders"] == "2"
    assert brief["sold_out"]["rows"][0]["measures"][1]["value"] == "3.50"
    assert brief["delivery"] == "on_demand"
    assert len(brief["missing_inputs"]) == 4
    assert brief["price_rises"] == [] and brief["price_rise_count"] == 0
    with Session(engine) as session:
        assert session.scalar(select(db.StaffAudit).where(db.StaffAudit.target == "shift_brief"))


def test_still_sold_out_requires_an_open_sold_out_period(friday, saturday):
    client, engine, _ = friday
    with Session(engine) as session:
        dish = session.get(db.MenuItem, seed_id("menu:hummus"))
        dish_id, dish_name = dish.id, dish.name
        dish.is_available = False
        session.commit()
    # Yesterday's closed sold-out history plus a different current reason must
    # not be labelled as still sold out.
    assert client.get(URL).json()["still_sold_out"] == []
    with Session(engine) as session:
        session.add(
            db.MenuItemUnavailability(
                restaurant_id=R,
                menu_item_id=dish_id,
                reason="sold_out",
                started_at=utc("2026-11-14T09:00"),
            )
        )
        session.commit()
    assert client.get(URL).json()["still_sold_out"] == [dish_name]


def test_price_rises_keep_precision_count_limit_and_tenant_scope(friday, saturday):
    client, engine, _ = friday
    with Session(engine) as session:
        ingredients = []
        for tenant in (R, OTHER_ID):
            item = db.Ingredient(
                id=uuid4(),
                restaurant_id=tenant,
                name="Synthetic ingredient",
                base_unit="g",
                unit_cost=Decimal("0.500000"),
                currency="USD",
            )
            session.add(item)
            session.flush()
            ingredients.append(item)
            for hour in (10, 11, 12, 13):
                session.add(
                    db.IngredientCostChange(
                        restaurant_id=tenant,
                        ingredient_id=item.id,
                        old_unit_cost=Decimal("0.123456"),
                        new_unit_cost=Decimal("0.234567"),
                        changed_at=utc(f"2026-11-13T{hour}:00"),
                    )
                )
        # Outside the previous day and a price reduction must not be reported.
        for at, old, new in [("2026-11-14T02:00", "1", "2"), ("2026-11-13T14:00", "2", "1")]:
            session.add(
                db.IngredientCostChange(
                    restaurant_id=R,
                    ingredient_id=ingredients[0].id,
                    old_unit_cost=Decimal(old),
                    new_unit_cost=Decimal(new),
                    changed_at=utc(at),
                )
            )
        other_id = str(ingredients[1].id)
        session.commit()
    brief = client.get(URL).json()
    assert brief["price_rise_count"] == 4 and len(brief["price_rises"]) == 3
    assert all(rise["new_unit_cost"] == "0.234567" for rise in brief["price_rises"])
    assert other_id not in str(brief)
    assert brief["price_rises"][0]["changed_at"] == "2026-11-13T13:00:00Z"


def test_missing_records_produce_no_sales_figures(staff_api, saturday):
    client, _ = staff_api
    login(client)
    brief = client.get(URL).json()
    assert brief["sales"]["status"] == "unavailable" and brief["sales"]["rows"] == []
    assert brief["sold_out"]["rows"] == [] and brief["price_rises"] == []


def test_brief_requires_report_permission_and_rejects_another_tenant(staff_api):
    client, _ = staff_api
    assert client.get(URL).status_code == 401
    login(client)
    assert client.get(f"/api/v1/restaurants/{OTHER_ID}/insights/brief").status_code == 404
    enroll(client)
    login(client, "test.waiter")
    assert client.get(URL).status_code == 403
