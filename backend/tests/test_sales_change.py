"""Why net sales changed (SCRUM-143): planted causes, honest "no single cause", evidence.

Synthetic data only. Each scenario plants one known cause in two Tuesdays of orders
(compared: 3 Nov 2026, explained: 10 Nov 2026; Beirut is UTC+2 then) and checks the top
contributor found is the planted one. The pure tests run the same scenarios through
``app.insights.change`` without a database; the others need TEST_DATABASE_URL.
"""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.insights import change, metrics, periods
from app.insights.metrics import _CHANGE_NOTES, _change_label
from app.models import MenuItem, StaffUser
from app.schemas.insights import SalesChangeQuery
from scripts.seed import RESTAURANT_ID, seed_id
from tests.test_insights import OTHER_ID, QUERY, add_order, add_other_restaurant, ask, figures
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api

EVIDENCE = BASE + "/insights/evidence"
COMPARED, EXPLAINED = date(2026, 11, 3), date(2026, 11, 10)
BODY = {
    "metric": "sales_change",
    "period": {"start_date": EXPLAINED.isoformat()},
    "compare_to": {"start_date": COMPARED.isoformat()},
    "limit": 5,
}
NAMES = {
    seed_id(f"menu:{key}"): name
    for key, name in [
        ("hummus", "Hummus"),
        ("chicken", "Chicken"),
        ("fries", "Fries"),
        ("lemonade", "Lemonade"),
    ]
}

# channel, local time, dish, quantity, unit price[, discount]
BASE_DAY = [
    ("dine_in", "12:10", "hummus", 2, "6.50"),
    ("takeaway", "12:20", "chicken", 1, "12.00"),
    ("dine_in", "13:10", "fries", 2, "4.00"),
    ("takeaway", "14:20", "lemonade", 2, "4.50"),
    ("dine_in", "15:10", "chicken", 1, "12.00"),
    ("takeaway", "18:20", "hummus", 1, "6.50"),
    ("dine_in", "19:10", "fries", 1, "4.00"),
    ("takeaway", "20:20", "chicken", 2, "12.00"),
    ("dine_in", "21:10", "lemonade", 2, "4.50"),
    ("takeaway", "21:20", "fries", 2, "4.00"),
]  # 105.50 USD
EVENING_TAKEAWAY_CHICKEN = [
    ("takeaway", "20:10", "chicken", 1, "12.00"),
    ("takeaway", "20:50", "chicken", 1, "12.00"),
    ("takeaway", "21:30", "chicken", 1, "12.00"),
    ("takeaway", "21:50", "chicken", 2, "12.00"),
]


def dish(key: str) -> str:
    return f"dish:{seed_id(f'menu:{key}')}"


@dataclass
class Scenario:
    name: str
    compared: list[tuple]
    explained: list[tuple]
    planted: dict[str, str] = field(default_factory=dict)  # dimension -> contributor key


SCENARIOS = [
    Scenario(
        "takeaway orders lost",
        BASE_DAY
        + [
            ("takeaway", "12:40", "hummus", 1, "6.50"),
            ("takeaway", "14:40", "chicken", 1, "12.00"),
            ("takeaway", "16:40", "fries", 1, "4.00"),
            ("takeaway", "18:40", "lemonade", 1, "4.50"),
            ("takeaway", "20:40", "hummus", 1, "6.50"),
        ],
        BASE_DAY,
        {"channel": "channel:takeaway"},
    ),
    Scenario(
        "evening rush",
        BASE_DAY,
        BASE_DAY
        + [
            ("dine_in", "20:05", "hummus", 2, "6.50"),
            ("takeaway", "20:35", "chicken", 1, "12.00"),
            ("dine_in", "21:05", "fries", 2, "4.00"),
            ("takeaway", "21:35", "lemonade", 2, "4.50"),
        ],
        {"hour": "hour:20"},
    ),
    Scenario(
        "chicken lost",
        BASE_DAY
        + [
            ("dine_in", "12:30", "chicken", 1, "12.00"),
            ("takeaway", "15:30", "chicken", 1, "12.00"),
            ("dine_in", "18:30", "chicken", 1, "12.00"),
            ("takeaway", "19:30", "chicken", 1, "12.00"),
        ],
        BASE_DAY,
        {"dish": dish("chicken")},
    ),
    Scenario(
        "discount surge",
        BASE_DAY,
        [(*spec, "3.00") if number < 5 else spec for number, spec in enumerate(BASE_DAY)],
        {"dish": "discounts"},
    ),
    Scenario(
        "evening takeaway chicken lost",
        BASE_DAY + EVENING_TAKEAWAY_CHICKEN,
        BASE_DAY,
        {"channel": "channel:takeaway", "hour": "hour:20", "dish": dish("chicken")},
    ),
]
UNEXPLAINED = [
    Scenario("tiny change", BASE_DAY, BASE_DAY + [("dine_in", "13:30", "fries", 1, "2.00")]),
    Scenario("too few orders", BASE_DAY[:4], BASE_DAY[:4] + BASE_DAY[7:8]),
    Scenario("spread evenly", BASE_DAY + BASE_DAY, BASE_DAY),
]


def sales(specs, period, currency="USD") -> list[change.Sale]:
    found = []
    for channel, at, key, quantity, price, *discount in specs:
        gross = Decimal(price) * quantity
        found.append(
            change.Sale(
                uuid4(),
                period,
                currency,
                channel,
                int(at[:2]),
                gross,
                Decimal(discount[0]) if discount else Decimal(0),
                {seed_id(f"menu:{key}"): gross},
            )
        )
    return found


def explain(scenario: Scenario, limit: int = 5) -> change.Explanation:
    return change.explain(
        sales(scenario.compared, "compared"),
        sales(scenario.explained, "explained"),
        limit,
        lambda key: _change_label(key, NAMES),
    )


def first_in(contributors, dimension: str) -> str:
    return next(part.key for part in contributors if change.dimension(part.key) == dimension)


# Pure: the decomposition and the thresholds, no database.


def test_planted_causes_are_found_every_time():
    hits = [
        first_in(explain(scenario).contributors, dimension) == planted
        for scenario in SCENARIOS
        for dimension, planted in scenario.planted.items()
    ]
    assert len(hits) == 7 and sum(hits) / len(hits) == 1.0


@pytest.mark.parametrize("scenario", SCENARIOS + UNEXPLAINED, ids=lambda s: s.name)
def test_every_dimension_adds_up_exactly_to_the_change(scenario):
    before, after = sales(scenario.compared, "compared"), sales(scenario.explained, "explained")
    total = sum(s.net for s in after) - sum(s.net for s in before)
    for parts in change.split(before, after).values():
        assert sum((part.change for part in parts), Decimal(0)) == total


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.name)
def test_contributors_move_with_the_change_largest_first(scenario):
    found = explain(scenario, limit=2)
    assert found.reason is None and found.contributors
    for dimension in change.DIMENSIONS:
        listed = [p for p in found.contributors if change.dimension(p.key) == dimension]
        assert len(listed) <= 2
        assert all(part.change * found.change > 0 for part in listed)
        assert [abs(p.change) for p in listed] == sorted(
            (abs(p.change) for p in listed), reverse=True
        )


@pytest.mark.parametrize(
    ("scenario", "reason"),
    list(
        zip(
            UNEXPLAINED,
            [
                "a change under 3%",
                "fewer than 5 orders in a period",
                "no channel, time of day or dish stands out",
            ],
            strict=True,
        )
    ),
    ids=[scenario.name for scenario in UNEXPLAINED],
)
def test_when_the_data_does_not_explain_it_no_cause_is_given(scenario, reason):
    found = explain(scenario)
    assert (found.contributors, found.reason) == ([], reason)


def test_currencies_are_explained_apart():
    planted = SCENARIOS[2]
    before = sales(BASE_DAY, "compared") + sales(planted.compared, "compared", "LBP")
    after = sales(BASE_DAY, "explained") + sales(planted.explained, "explained", "LBP")
    found = change.explain_each(before, after, 2, lambda key: _change_label(key, NAMES))
    assert list(found) == ["LBP", "USD"]
    assert (found["USD"].before, found["USD"].after) == (Decimal("105.50"), Decimal("105.50"))
    assert found["USD"].contributors == [] and found["USD"].reason == "a change under 3%"
    assert found["LBP"].change == Decimal("-48.00")
    assert first_in(found["LBP"].contributors, "dish") == dish("chicken")


def test_staff_are_never_a_dimension():
    assert change.DIMENSIONS == ("channel", "hour", "dish")
    assert "Staff are never compared or ranked." in _CHANGE_NOTES


def keys(found: change.Explanation, dimension: str) -> list[str]:
    return [part.key for part in found.contributors if change.dimension(part.key) == dimension]


def test_a_channel_with_most_of_the_sales_can_still_be_the_cause():
    """90% dine-in where only dine-in falls 22%: a share-of-sales test could never name it
    (review of #61); its own fall against a flat takeaway does."""
    hours = [f"{hour}:00" for hour in range(12, 21)]
    compared = [("dine_in", at, "hummus", 1, "10.00") for at in hours]
    explained = compared[:7]
    takeaway = [("takeaway", "13:30", "hummus", 1, "10.00")]
    found = explain(Scenario("dine-in falls", compared + takeaway, explained + takeaway))
    assert found.reason is None
    assert keys(found, "channel") == ["channel:dine_in"]


def test_a_contributor_moving_the_other_way_is_listed_too():
    """Dine-in -80 and takeaway +100 (net +20): both are named, not just the 500% one."""
    found = explain(
        Scenario(
            "channels swap",
            [("dine_in", "12:00", "hummus", 1, "20.00")] * 5
            + [("takeaway", "12:00", "hummus", 1, "20.00")] * 5,
            [("dine_in", "12:00", "hummus", 1, "20.00")]
            + [("takeaway", "12:00", "hummus", 1, "20.00")] * 10,
        )
    )
    assert found.change == Decimal("20.00")
    assert keys(found, "channel") == ["channel:takeaway", "channel:dine_in"]
    assert [part.change for part in found.contributors[:2]] == [Decimal(100), Decimal(-80)]


def test_a_smaller_contributor_that_only_moved_with_the_rest_is_not_listed():
    """Hummus falls 60% while chicken and fries fall 10% each: only hummus is a cause."""
    compared = [
        ("dine_in", "12:00", dish, 1, "10.00") for dish in ("hummus", "chicken", "fries")
    ] * 5
    explained = [("dine_in", "12:00", "hummus", 1, "10.00")] * 2 + [
        ("dine_in", "12:00", dish, 1, "9.00") for dish in ("chicken", "fries")
    ] * 5
    found = explain(Scenario("hummus falls", compared, explained))
    assert keys(found, "dish") == [dish("hummus")]


# Against PostgreSQL.


def place(session, day: date, specs, owner) -> dict[str, tuple]:
    """Order id -> (day, spec), placed at the spec's Beirut time (UTC+2 in November)."""
    placed = {}
    for spec in specs:
        channel, at, key, quantity, price, *discount = spec
        local = datetime(day.year, day.month, day.day, int(at[:2]), int(at[3:]), tzinfo=UTC)
        order = add_order(
            session,
            RESTAURANT_ID,
            local - timedelta(hours=2),
            [(session.get(MenuItem, seed_id(f"menu:{key}")), quantity, price)],
            channel=channel,
            discount=discount[0] if discount else None,
            by=owner,
        )
        placed[order] = (day, spec)
    return placed


def plant(engine, scenario: Scenario) -> dict[str, tuple]:
    with Session(engine) as session:
        owner = session.scalar(select(StaffUser.id).where(StaffUser.login == "test.owner"))
        placed = place(session, COMPARED, scenario.compared, owner)
        placed |= place(session, EXPLAINED, scenario.explained, owner)
        session.commit()
    return placed


def group(key: str) -> str:
    return change.dimension(key.rpartition(":")[0])


def change_of(row) -> Decimal:
    return Decimal(figures(row)["change"][0])


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.name)
def test_the_planted_cause_tops_its_dimension(staff_api, scenario):
    client, engine = staff_api
    plant(engine, scenario)
    login(client)
    result = ask(client, **BODY)

    assert result["status"] == "ok"
    assert result["interpretation"]["filters"]["explained"] == "yes"
    assert result["interpretation"]["filters"]["compared_with"] == "2026-11-03..2026-11-03"
    total, *parts = result["rows"]
    assert (total["label"], total["key"]) == ("Net sales", "total:USD")
    for dimension, planted in scenario.planted.items():
        assert next(r["key"] for r in parts if group(r["key"]) == dimension) == f"{planted}:USD"
    # When the dish split stands out and is listed, its rows (with Discounts) add up exactly
    # to the change in net sales; every split adding up is tested on all scenarios above.
    dishes = [row for row in parts if group(row["key"]) == "dish"]
    if "dish" in scenario.planted:
        assert sum(map(change_of, dishes)) == change_of(total)
    else:
        assert all(group(row["key"]) in scenario.planted for row in parts)
    pure = explain(scenario)
    assert figures(total)["before"] == (f"{pure.before:.2f}", "USD")
    assert figures(total)["after"] == (f"{pure.after:.2f}", "USD")
    assert [r["key"] for r in parts] == [f"{p.key}:USD" for p in pure.contributors]
    assert "Staff are never compared or ranked." in result["interpretation"]["notes"]
    assert result["evidence"]["record_count"] == len(scenario.compared + scenario.explained)


@pytest.mark.parametrize("scenario", UNEXPLAINED, ids=lambda s: s.name)
def test_unexplained_changes_give_only_the_totals(staff_api, scenario):
    client, engine = staff_api
    plant(engine, scenario)
    login(client)
    result = ask(client, **BODY)
    assert result["status"] == "ok"
    assert result["interpretation"]["filters"]["explained"] == "no"
    assert [row["key"] for row in result["rows"]] == ["total:USD"]
    assert any(
        note.startswith("USD: the data does not show a single cause for the change")
        for note in result["interpretation"]["notes"]
    )


def test_each_period_is_read_in_one_statement(staff_api):
    """Totals and dish lines come from one statement, so an order committed mid-read is
    either fully counted or not at all, and the dish split always adds up (review of #61).
    """
    _, engine = staff_api
    plant(engine, SCENARIOS[4])
    query = SalesChangeQuery.model_validate(BODY)
    statements = []

    def count(conn, cursor, statement, *args):
        statements.append(statement)

    with Session(engine) as session:
        _, _, scope = metrics.resolve_scope(session, RESTAURANT_ID, query)
        event.listen(engine, "before_cursor_execute", count)
        try:
            sales = metrics._sales(session, scope, query, "explained")
        finally:
            event.remove(engine, "before_cursor_execute", count)
    assert len(statements) == 1
    assert len(sales) == len(SCENARIOS[4].explained)
    for sale in sales:
        assert sale.dishes and sum(sale.dishes.values(), Decimal(0)) == sale.gross


def test_default_comparison_recompute_and_refusals(staff_api):
    client, engine = staff_api
    plant(engine, SCENARIOS[0])
    login(client)
    body = {"metric": "sales_change", "period": {"start_date": "2026-11-10"}}
    result = ask(client, **body)
    used = result["interpretation"]
    assert used["filters"]["compared_with"] == "2026-11-09..2026-11-09"
    assert used["defaults_applied"] == [
        "No comparison period was given, so the same number of business days just before was used."
    ]
    assert result["evidence"]["recompute"] == body | {
        "limit": 2,
        "period": {"start_date": "2026-11-10", "end_date": "2026-11-10"},
        "compare_to": {"start_date": "2026-11-09", "end_date": "2026-11-09"},
    }
    again = ask(client, **result["evidence"]["recompute"])
    assert again["rows"] == result["rows"] and again["interpretation"]["defaults_applied"] == []

    week = ask(client, **body | {"period": {"start_date": "2026-11-09", "end_date": "2026-11-15"}})
    assert week["interpretation"]["filters"]["compared_with"] == "2026-11-02..2026-11-08"

    empty = ask(client, **body | {"period": {"start_date": "2026-10-06"}})
    assert empty["status"] == "unavailable" and empty["rows"] == []
    assert empty["unavailable"]["message"] == "No orders were placed in either period."
    refused = [
        ({"compare_to": {"start_date": "2026-11-10"}}, "compare_overlaps"),
        ({"compare_to": {"start_date": "2099-01-01"}}, "period_in_future"),
        ({"compare_to": {"start_date": "2026-11-11"}}, "compare_after_period"),
        # One day against a week: the totals alone would look like an 86% fall.
        (
            {"compare_to": {"start_date": "2026-11-02", "end_date": "2026-11-08"}},
            "compare_length_differs",
        ),
        # A year that starts and ends in November is not a month (reviews of #61).
        (
            {
                "period": {"start_date": "2025-11-01", "end_date": "2026-11-01"},
                "compare_to": {"start_date": "2025-10-01", "end_date": "2025-10-31"},
            },
            "compare_length_differs",
        ),
        ({"limit": 6}, "validation_error"),
    ]
    for extra, code in refused:
        response = client.post(QUERY, json=body | extra)
        assert (response.status_code, response.json()["code"]) == (422, code)

    # A month against a whole month of another length: the shorter one's days from the 1st.
    months = {
        "period": {"start_date": "2026-10-01", "end_date": "2026-10-31"},
        "compare_to": {"start_date": "2026-09-01", "end_date": "2026-09-30"},
    }
    used = ask(client, **body | months)
    # The result reports the days actually counted (1-30 October), not the 31 asked for.
    period = used["interpretation"]["period"]
    assert (period["start_date"], period["end_date"]) == ("2026-10-01", "2026-10-30")
    assert used["evidence"]["recompute"]["period"] == {
        "start_date": "2026-10-01",
        "end_date": "2026-10-30",
    }
    assert "counted Thu 1 Oct 2026 to Fri 30 Oct 2026" in period["description"]


def test_a_cut_month_reports_the_days_counted_and_no_time_cut(staff_api):
    """On 31 December at 14:00, December so far (31 days) against November (30) counts 1-30
    December: complete days, so no "up to 14:00" cut; the 30 December evening order counts
    and the 31 December one does not (reviews of #61)."""
    _, engine = staff_api
    beirut = timedelta(hours=2)  # UTC+2 in winter
    query = SalesChangeQuery.model_validate(
        {
            "metric": "sales_change",
            "period": {"start_date": "2026-12-01", "end_date": "2026-12-31"},
            "compare_to": {"start_date": "2026-11-01", "end_date": "2026-11-30"},
        }
    )
    with Session(engine) as session:
        owner = session.scalar(select(StaffUser.id).where(StaffUser.login == "test.owner"))
        chicken = session.get(MenuItem, seed_id("menu:chicken"))
        placed = {}
        for name, local in [
            ("november", datetime(2026, 11, 20, 13, 0, tzinfo=UTC)),
            ("evening_30", datetime(2026, 12, 30, 22, 0, tzinfo=UTC)),
            ("morning_31", datetime(2026, 12, 31, 10, 0, tzinfo=UTC)),
        ]:
            at = local - beirut
            placed[name] = add_order(session, RESTAURANT_ID, at, [(chicken, 1, "12.00")], by=owner)
        session.commit()
        starts_at, ends_at = metrics._window(
            session, date(2026, 12, 1), date(2026, 12, 31), "Asia/Beirut"
        )
        now = datetime(2026, 12, 31, 14, 0, tzinfo=UTC) - beirut
        scope = metrics.Scope(
            RESTAURANT_ID,
            "Asia/Beirut",
            now,
            date(2026, 12, 1),
            date(2026, 12, 31),
            starts_at,
            ends_at,
            date(2026, 12, 31),
        )
        found = metrics.explain_change(session, scope, query)

    counted = found.outcome.counted
    assert (counted.start, counted.end) == (date(2026, 12, 1), date(2026, 12, 30))
    assert counted.ends_at <= now  # complete days: the evidence page says complete
    assert periods.COMPARE_SAME_DAYS in found.outcome.defaults
    assert periods.COMPARE_SAME_TIME not in found.outcome.defaults
    assert not any("counted up to" in note for note in found.outcome.notes)
    ids = {str(sale.id) for sale in found.sales}
    assert placed["evening_30"] in ids and placed["november"] in ids
    assert placed["morning_31"] not in ids


def test_a_period_including_today_is_compared_up_to_the_same_time(staff_api):
    """Today is not over: yesterday is counted up to the same time, so the hours today has
    not had yet are never reported as the cause (AC3; reviews of #61)."""
    client, engine = staff_api
    query = SalesChangeQuery.model_validate(
        {"metric": "sales_change", "period": {"preset": "today"}}
    )
    login(client)
    # The seed's sample order is placed today; the planted orders come on top of it.
    already = ask(client, metric="sales_change", period={"preset": "today"})
    base = Decimal(figures(already["rows"][0])["after"][0])
    with Session(engine) as session:
        _, _, scope = metrics.resolve_scope(session, RESTAURANT_ID, query)
        elapsed = scope.now - scope.starts_at
        if elapsed < timedelta(minutes=2) or elapsed > timedelta(hours=23, minutes=30):
            pytest.skip("too close to the 04:00 business-day rollover")
        owner = session.scalar(select(StaffUser.id).where(StaffUser.login == "test.owner"))
        chicken = session.get(MenuItem, seed_id("menu:chicken"))
        yesterday = scope.starts_at - timedelta(days=1)
        for number in range(6):  # the same trading so far on both days
            for start in (scope.starts_at, yesterday):
                at = start + timedelta(seconds=10 * (number + 1))
                add_order(session, RESTAURANT_ID, at, [(chicken, 1, "12.00")], by=owner)
        for number in range(6):  # yesterday's evening, after the time it is now (144.00)
            at = yesterday + elapsed + timedelta(minutes=number + 1)
            add_order(session, RESTAURANT_ID, at, [(chicken, 2, "12.00")], by=owner)
        session.commit()
    result = ask(client, metric="sales_change", period={"preset": "today"})
    used = result["interpretation"]
    total = figures(result["rows"][0])
    # Yesterday up to the same time only: its evening orders never count, so they can
    # never be reported as the cause.
    assert (total["before"][0], total["after"][0]) == ("72.00", f"{base + 72:.2f}")
    assert not any(
        row["key"].startswith("hour:")
        for row in result["rows"]
        if Decimal(figures(row)["change"][0]) < 0
    )
    assert (
        "Today is not over, so both periods are counted for the same length of time, up to now."
        in used["defaults_applied"]
    )
    assert result["evidence"]["record_count"] == already["evidence"]["record_count"] + 12

    week = ask(client, metric="sales_change", period={"preset": "this_week"})
    assert any("up to now" in default for default in week["interpretation"]["defaults_applied"])


def test_another_restaurants_orders_never_count(staff_api):
    client, engine = staff_api
    plant(engine, SCENARIOS[4])
    with Session(engine) as session:
        add_other_restaurant(session)
        theirs = session.scalar(select(MenuItem).where(MenuItem.restaurant_id == OTHER_ID))
        other = [
            add_order(session, OTHER_ID, placed, [(theirs, 7, "100.00")], channel="takeaway")
            for placed in (
                datetime(2026, 11, 3, 18, tzinfo=UTC),
                datetime(2026, 11, 10, 18, tzinfo=UTC),
            )
        ]
        session.commit()
    login(client)
    result = ask(client, **BODY)
    assert not set(result["evidence"]["record_ids"]) & set(other)
    assert "700.00" not in str(result["rows"])
    assert figures(result["rows"][0])["before"] == ("165.50", "USD")
    page = client.post(EVIDENCE, params={"contributor": "total:USD"}, json=BODY).json()
    assert not {record["id"] for record in page["records"]} & set(other)


def expected_ids(placed: dict[str, tuple], key: str) -> set[str]:
    """The orders behind a row key, worked out from the planted specs."""
    part = key.rpartition(":")[0]

    def behind(spec) -> bool:
        channel, at, dish_key = spec[:3]
        band = int(at[:2]) - int(at[:2]) % 2
        return part == "total" or part in {
            f"channel:{channel}",
            f"hour:{band}",
            dish(dish_key),
            *(["discounts"] if len(spec) > 5 else []),
        }

    return {order for order, (_, spec) in placed.items() if behind(spec)}


def test_each_contributor_pages_exactly_its_orders_from_both_periods(staff_api):
    client, engine = staff_api
    scenario = Scenario(
        "chicken lost, some discounts",
        SCENARIOS[4].compared,
        [(*spec, "1.00") if number in (1, 7) else spec for number, spec in enumerate(BASE_DAY)],
    )
    placed = plant(engine, scenario)
    login(client)
    result = ask(client, **BODY)
    keys = [row["key"] for row in result["rows"]]
    assert "discounts:USD" in keys and len(keys) > 4
    body = result["evidence"]["recompute"]

    whole = client.post(EVIDENCE, params={"limit": 100}, json=body).json()
    assert {r["id"] for r in whole["records"]} == set(placed)
    for record in whole["records"]:
        day = placed[record["id"]][0]
        assert record["values"]["period"] == ("explained" if day == EXPLAINED else "compared")

    for row in result["rows"]:
        response = client.post(
            EVIDENCE, params={"limit": 100, "contributor": row["key"]}, json=body
        )
        assert response.status_code == 200, response.text
        page = response.json()
        assert page["rows"] == [row]
        assert {r["id"] for r in page["records"]} == expected_ids(placed, row["key"])
        assert page["record_count"] == len(page["records"])
        # Every row, dishes and discounts too, adds up from its records' own amounts.
        for side, name in (("explained", "after"), ("compared", "before")):
            own = sum(
                (
                    Decimal(r["values"]["contributor_amount"])
                    for r in page["records"]
                    if r["values"]["period"] == side
                ),
                Decimal(0),
            )
            assert f"{own:.2f}" == figures(row)[name][0]
            if group(row["key"]) in ("total", "channel", "hour"):
                net = sum(
                    (
                        Decimal(r["values"]["net_sales"])
                        for r in page["records"]
                        if r["values"]["period"] == side
                    ),
                    Decimal(0),
                )
                assert net == own

    for key in ("channel:delivery:USD", f"dish:{uuid4()}:USD", "total:LBP", "total"):
        response = client.post(EVIDENCE, params={"contributor": key}, json=body)
        assert (response.status_code, response.json()["code"]) == (
            422,
            "evidence_contributor_unknown",
        )
    summary = {"metric": "sales_summary", "period": BODY["period"]}
    response = client.post(EVIDENCE, params={"contributor": "total:USD"}, json=summary)
    assert (response.status_code, response.json()["code"]) == (422, "evidence_contributor_filter")
    long = body | {  # two equal 41-day periods, over the 31-day evidence cap
        "period": {"start_date": "2026-10-01", "end_date": "2026-11-10"},
        "compare_to": {"start_date": "2026-08-21", "end_date": "2026-09-30"},
    }
    response = client.post(EVIDENCE, json=long)
    assert (response.status_code, response.json()["code"]) == (422, "evidence_period_too_long")


def test_only_staff_with_reports_read_see_why_sales_changed(staff_api):
    client, _ = staff_api
    assert client.post(EVIDENCE, json=BODY).status_code == 401
    login(client)
    enroll(client)
    login(client, "test.waiter")
    for url in (QUERY, EVIDENCE):
        denied = client.post(url, json=BODY)
        assert (denied.status_code, denied.json()["code"]) == (403, "permission_denied")
