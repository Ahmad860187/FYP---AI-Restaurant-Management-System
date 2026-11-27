"""The calculation consumes real catalog results without a new producer/API contract."""

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.insights import metrics
from app.insights.sales_baseline import detect_hourly_sales
from app.models import MenuItem, StaffUser
from app.schemas.common import Currency
from app.schemas.insights import Period, SalesBreakdownQuery
from scripts.seed import RESTAURANT_ID as R
from scripts.seed import seed_id
from tests.test_insights import add_order
from tests.test_staff_access import staff_api as staff_api


@pytest.mark.parametrize("target_state", ["discounted", "quiet_hour", "empty_day"])
def test_actual_catalog_values_keep_business_dates_hours_discounts_and_money(
    staff_api, target_state
):
    _, engine = staff_api
    with Session(engine) as session:
        today = metrics.catalog(session, R).today
        target = today - timedelta(days=1)
        days = [target - timedelta(weeks=n) for n in range(8, -1, -1)]
        dish = session.get(MenuItem, seed_id("menu:chicken"))
        owner = session.scalar(select(StaffUser.id).where(StaffUser.login == "test.owner"))
        for day in days:
            for hour, amount in [(12, "25.00" if day == target else "100.00"), (1, "10.00")]:
                if day == target and (
                    target_state == "empty_day" or (target_state == "quiet_hour" and hour == 12)
                ):
                    continue
                # 01:30 belongs to the previous business date, not its calendar date.
                calendar = day + timedelta(days=1) if hour < 4 else day
                placed = session.scalar(
                    text(
                        "SELECT (CAST(:day AS date) + make_interval(hours => :hour, mins => 30)) "
                        "AT TIME ZONE (SELECT timezone FROM restaurants WHERE id = :tenant)"
                    ),
                    {"day": calendar, "hour": hour, "tenant": R},
                )
                discounted = day == target and hour == 12
                add_order(
                    session,
                    R,
                    placed,
                    [(dish, 1, "30.00" if discounted else amount)],
                    discount="5.00" if discounted else None,
                    by=owner,
                )
        session.commit()

        def read(day):
            return metrics.run(
                session,
                R,
                SalesBreakdownQuery(
                    metric="sales_breakdown", by="hour", period=Period(start_date=day)
                ),
            )

        current, previous = read(target), [read(day) for day in days[:-1]]
        checked = detect_hourly_sales(current, previous, today=today, currency=Currency.USD)
        if target_state == "empty_day":
            assert current.status == "unavailable"
            assert not checked.complete and checked.unavailable_reason and checked.candidates == ()
            return
        assert current.status == "ok"
        if target_state == "quiet_hour":
            assert "12" not in [row.key for row in current.rows]
        assert checked.complete and len(checked.candidates) == 1
        found = checked.candidates[0]
        assert (found.hour, found.observed, found.expected, found.difference) == (
            12,
            Decimal("25.00") if target_state == "discounted" else Decimal("0.00"),
            Decimal("100.00"),
            Decimal("-75.00") if target_state == "discounted" else Decimal("-100.00"),
        )
        assert [day for day, _ in found.history] == days[:-1]
        assert current.evidence.recompute["period"] == {
            "start_date": target.isoformat(),
            "end_date": target.isoformat(),
        }
