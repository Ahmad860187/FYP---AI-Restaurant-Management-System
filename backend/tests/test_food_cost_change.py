"""Historical sold-dish costs use recorded quantities and the effective price at sale."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.insights import cost_waste_change, metrics
from app.models import Ingredient, IngredientCostChange, MenuItem, Order, OrderItem, StockMovement
from app.stock import deplete_stock_for_order
from scripts.seed import RESTAURANT_ID, seed_id
from tests.test_insights import OTHER_ID, QUERY, add_order, add_other_restaurant
from tests.test_recipes import session as session
from tests.test_staff_access import BASE, login
from tests.test_staff_access import staff_api as staff_api

_TZ = ZoneInfo("Asia/Beirut")


def _scope(day: int) -> metrics.Scope:
    start = datetime(2026, 11, day, 2, tzinfo=UTC)
    return metrics.Scope(
        RESTAURANT_ID,
        _TZ.key,
        datetime(2026, 11, 13, 12, tzinfo=UTC),
        date(2026, 11, day),
        date(2026, 11, day),
        start,
        start + timedelta(days=1),
        date(2026, 11, 13),
    )


def _ingredient(session, name, cost):
    row = Ingredient(
        restaurant_id=RESTAURANT_ID,
        name=name,
        base_unit="g",
        currency="USD",
        unit_cost=Decimal(cost),
        created_at=datetime(2026, 10, 1, tzinfo=UTC),
    )
    session.add(row)
    session.flush()
    return row


def _plant_costs(session, before, after):
    dish = session.get(MenuItem, seed_id("menu:hummus"))
    chicken = _ingredient(session, "Test chicken", "0.009001")
    bread = _ingredient(session, "Test bread", "0.001501")
    first = IngredientCostChange(
        restaurant_id=RESTAURANT_ID,
        ingredient_id=chicken.id,
        old_unit_cost=Decimal("0.004001"),
        new_unit_cost=Decimal("0.006001"),
        changed_at=datetime(2026, 11, 10, 3, tzinfo=UTC),
    )
    later = IngredientCostChange(
        restaurant_id=RESTAURANT_ID,
        ingredient_id=chicken.id,
        old_unit_cost=first.new_unit_cost,
        new_unit_cost=chicken.unit_cost,
        changed_at=datetime(2026, 11, 13, 3, tzinfo=UTC),
    )
    session.add_all([first, later])
    session.flush()

    order_ids = set()
    for scope in (before, after):
        for offset in range(5):
            order_id = UUID(
                add_order(
                    session,
                    RESTAURANT_ID,
                    scope.starts_at + timedelta(hours=1, minutes=offset + 1),
                    [(dish, 1, "8.00")],
                )
            )
            order_ids.add(str(order_id))
            line = session.scalar(select(OrderItem.id).where(OrderItem.order_id == order_id))
            session.add_all(
                [
                    StockMovement(
                        restaurant_id=RESTAURANT_ID,
                        ingredient_id=ingredient.id,
                        order_item_id=line,
                        kind="sale",
                        quantity=Decimal(quantity),
                    )
                    for ingredient, quantity in [(chicken, "-200.125"), (bread, "-0.001")]
                ]
            )
        session.flush()
    return f"ingredient:{chicken.id}:USD", first.id, order_ids


def test_food_cost_uses_effective_price_and_returns_exact_source_amounts(staff_api):
    client, engine = staff_api
    before, after = _scope(3), _scope(10)
    with Session(engine) as session:
        key, price_change_id, order_ids = _plant_costs(session, before, after)
        drink = session.get(MenuItem, seed_id("menu:lemonade"))
        drink_order = add_order(
            session, RESTAURANT_ID, after.starts_at + timedelta(hours=2), [(drink, 1, "4.50")]
        )
        deplete_stock_for_order(session, RESTAURANT_ID, UUID(drink_order))
        add_other_restaurant(session)
        other_dish = session.scalar(select(MenuItem).where(MenuItem.restaurant_id == OTHER_ID))
        other_order = add_order(
            session, OTHER_ID, before.starts_at + timedelta(hours=3), [(other_dish, 1, "9.00")]
        )
        session.commit()

    login(client)
    response = client.post(
        QUERY,
        json={
            "metric": "operating_change",
            "figure": "food_cost",
            "period": {"start_date": after.start.isoformat()},
            "compare_to": {"start_date": before.start.isoformat()},
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["interpretation"]["filters"]["explained"] == "yes"
    assert [row["key"] for row in result["rows"]] == ["total:USD", key]
    assert set(result["evidence"]["record_ids"]) == order_ids | {drink_order}
    assert any(
        "no ingredient deductions (zero cost): 1." in note
        for note in result["interpretation"]["notes"]
    )
    assert other_order not in result["evidence"]["record_ids"]
    contributor = {value["name"]: value["value"] for value in result["rows"][1]["measures"]}
    evidence_url = BASE + "/insights/evidence"
    body = result["evidence"]["recompute"]
    response = client.post(evidence_url, json=body, params={"contributor": key})
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["record_kind"] == "food_cost_order" and page["record_count"] == len(order_ids)
    assert page["rows"] == result["rows"][1:]
    assert {record["id"] for record in page["records"]} == order_ids
    records = [record["values"] for record in page["records"]]
    for period, field, price, basis in [
        ("compared", "before", "0.004001", "old_unit_cost"),
        ("explained", "after", "0.006001", "new_unit_cost"),
    ]:
        group = [row for row in records if row["period"] == period]
        assert sum(Decimal(row["contributor_amount"]) for row in group) == Decimal(
            contributor[field]
        )
        for row in group:
            [usage] = row["ingredient_costs"]
            assert usage["ingredient_cost_change_id"] == price_change_id
            assert (usage["unit_cost"], usage["cost_basis"]) == (price, basis)
            assert Decimal(usage["amount"]) == Decimal(price) * Decimal("200.125")
    assert contributor["change"] == "2.00125"
    whole = client.post(evidence_url, json=body).json()
    first_order = whole["records"][0]["values"]
    assert len(first_order["ingredient_costs"]) == 2
    drink_record = next(
        record["values"] for record in whole["records"] if record["id"] == drink_order
    )
    assert drink_record["contributor_amount"] == "0.00"
    assert drink_record["ingredient_costs"] == []


def test_change_at_the_order_timestamp_uses_the_old_unit_cost(staff_api):
    _, engine = staff_api
    before, after = _scope(3), _scope(10)
    with Session(engine) as session:
        key, change_id, _ = _plant_costs(session, before, after)
        change = session.get(IngredientCostChange, change_id)
        boundary_order = session.scalar(
            select(Order)
            .where(Order.restaurant_id == RESTAURANT_ID, Order.business_date == after.start)
            .order_by(Order.created_at)
            .limit(1)
        )
        boundary_order.created_at = change.changed_at
        session.flush()

        result = cost_waste_change.explain(session, before, after, limit=2)
        evidence = dict(result.evidence(key, _TZ))[boundary_order.id]
    [source] = evidence["ingredient_costs"]
    assert source["unit_cost"] == "0.004001"
    assert source["cost_basis"] == "old_unit_cost"
    assert source["ingredient_cost_change_id"] == change_id


def test_food_cost_reports_missing_deductions_without_figures(session):
    before, after = _scope(3), _scope(10)
    dish = session.get(MenuItem, seed_id("menu:hummus"))
    add_order(session, RESTAURANT_ID, after.starts_at + timedelta(hours=1), [(dish, 1, "8.00")])

    result = cost_waste_change.explain(session, before, after, limit=2)

    assert result.rows == result.evidence(None, _TZ) == []
    assert result.reason and "missing" in result.reason
