"""Safe metric functions an owner's question can use (SCRUM-65, part 1: no AI yet).

A later language model may only pick one of these metrics and fill in its parameters.
It never writes SQL and never chooses the restaurant: that always comes from the
signed-in session. Every result states the interpretation used and its evidence.
"""

from datetime import date
from typing import Any, Literal, Self, get_args
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import RequestModel, UtcDatetime
from app.schemas.orders import OrderChannel

MAX_PERIOD_DAYS = 366
MAX_EVIDENCE_IDS = 50
# Business days a request for source records may cover; reports whose figures must
# open as records use the same limit.
MAX_EVIDENCE_DAYS = 31
PeriodPreset = Literal[
    "today", "yesterday", "this_week", "last_week", "last_7_days", "this_month", "last_month"
]
Weekday = Literal["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
WEEKDAYS: tuple[str, ...] = get_args(Weekday)


class Period(RequestModel):
    """Business days, each 04:00 to 04:00 in the restaurant's timezone; weeks start Monday.

    Give at most one of `preset`, `weekday` or `start_date` (plus an optional inclusive
    `end_date`). With none, the last 7 complete business days are used and said so.
    """

    preset: PeriodPreset | None = None
    weekday: Weekday | None = Field(
        None, description="The most recent completed business day on this weekday."
    )
    weeks_back: int = Field(
        0, ge=0, le=52, description="With `weekday`: 1 is the same weekday one week earlier."
    )
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def _one_choice(self) -> Self:
        if sum(value is not None for value in (self.preset, self.weekday, self.start_date)) > 1:
            raise ValueError("Give only one of preset, weekday or start_date.")
        if self.end_date and not self.start_date:
            raise ValueError("end_date needs start_date.")
        if self.weeks_back and not self.weekday:
            raise ValueError("weeks_back needs weekday.")
        if self.start_date and self.end_date:
            if self.end_date < self.start_date:
                raise ValueError("end_date is before start_date.")
            if (self.end_date - self.start_date).days >= MAX_PERIOD_DAYS:
                raise ValueError(f"A period covers at most {MAX_PERIOD_DAYS} days.")
        return self


class _Query(RequestModel):
    period: Period | None = Field(None, description="Omitted: the last 7 complete business days.")


class _OrderQuery(_Query):
    channel: OrderChannel | None = Field(None, description="Omitted: every channel.")


class SalesSummaryQuery(_OrderQuery):
    """Orders, gross sales, discounts, net sales and average order value, per currency."""

    metric: Literal["sales_summary"]


class SalesBreakdownQuery(_OrderQuery):
    """Orders and net sales by hour of the day or by weekday, per currency."""

    metric: Literal["sales_breakdown"]
    by: Literal["hour", "weekday"]


class TopDishesQuery(_OrderQuery):
    """Dishes ranked by quantity sold, with their sales per currency."""

    metric: Literal["top_dishes"]
    limit: int = Field(5, ge=1, le=20)


class SoldOutTimeQuery(_Query):
    """Hours each dish was marked sold out during the period."""

    metric: Literal["sold_out_time"]


class ComparisonQuery(_OrderQuery):
    """A comparison of two periods for the same restaurant."""

    period: Period | None = Field(
        None, description="The period to explain. Omitted: the last 7 complete business days."
    )
    compare_to: Period | None = Field(
        None,
        description="The period to compare with; it must not overlap `period`. Omitted: the "
        "same number of business days just before, or with `period.weekday` the same weekday "
        "one week earlier.",
    )
    limit: int = Field(2, ge=1, le=5, description="Contributors listed per dimension.")


class SalesChangeQuery(ComparisonQuery):
    """Why net sales changed between two periods: contributors by channel, hour and dish."""

    metric: Literal["sales_change"]


class OperatingChangeQuery(ComparisonQuery):
    """Why food cost, waiting time or food waste changed between two periods."""

    metric: Literal["operating_change"]
    figure: Literal["food_cost", "waiting_time", "waste"] = Field(
        description="food_cost is ingredient usage for sold dishes; waiting_time is order to "
        "service; waste is recorded food waste."
    )


MetricQuery = (
    SalesSummaryQuery
    | SalesBreakdownQuery
    | TopDishesQuery
    | SoldOutTimeQuery
    | SalesChangeQuery
    | OperatingChangeQuery
)
"""Body of POST /insights/metrics/query, discriminated by `metric`."""


class Measure(BaseModel):
    """One exact figure: `value` is a decimal string, `unit` a currency code or a count unit."""

    name: str = Field(examples=["net_sales"])
    value: str = Field(examples=["1234.50"])
    unit: str = Field(examples=["USD", "orders", "hours"])


class MetricRow(BaseModel):
    """One group, e.g. a currency, an hour, a weekday or a dish."""

    label: str
    key: str | None = Field(None, description="Stable id of the group, when there is one.")
    measures: list[Measure]


class PeriodUsed(BaseModel):
    start_date: date
    end_date: date = Field(description="Inclusive.")
    starts_at: UtcDatetime = Field(description="04:00 restaurant time on start_date.")
    ends_at: UtcDatetime = Field(description="04:00 restaurant time the day after end_date.")
    description: str = Field(examples=["last week = Mon 9 Nov 2026 to Sun 15 Nov 2026"])


class Interpretation(BaseModel):
    """What the figures cover. One restaurant is one branch in this system."""

    restaurant_id: UUID
    restaurant_name: str
    timezone: str
    period: PeriodUsed
    filters: dict[str, str]
    defaults_applied: list[str]
    notes: list[str]


class Evidence(BaseModel):
    """Enough to check a figure. Deliberately minimal until SCRUM-72's shared format."""

    tables: list[str]
    record_kind: str = Field(examples=["order"])
    record_count: int
    record_ids: list[str] = Field(description=f"At most {MAX_EVIDENCE_IDS}, oldest first.")
    ids_truncated: bool
    recompute: dict[str, Any] = Field(
        description="Body that recomputes the same figure, with the period as explicit dates."
    )


class Unavailable(BaseModel):
    code: Literal["no_data"]
    message: str


class MetricResult(BaseModel):
    metric: str
    status: Literal["ok", "unavailable"]
    unavailable: Unavailable | None = Field(
        description="Why there is no figure. Never replaced by a zero."
    )
    interpretation: Interpretation
    rows: list[MetricRow]
    evidence: Evidence


class MetricSpec(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any] = Field(description="JSON Schema of the metric's parameters.")


class MetricCatalog(BaseModel):
    today: date = Field(description="The restaurant's current business date.")
    timezone: str
    metrics: list[MetricSpec]
