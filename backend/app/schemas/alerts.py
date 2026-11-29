"""Service alerts for the manager on duty (EP-13: SCRUM-105)."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.common import RequestModel, UtcDatetime


class TableAlert(BaseModel):
    """One deteriorating table visit, worded on the screen as table, one line, one action."""

    id: UUID
    table_label: str
    detected_at: UtcDatetime
    item_name: str = Field(description="The dish that waits longest beyond its normal range.")
    station_name: str
    waited_minutes: int = Field(description="Minutes since it was ordered, when detected.")
    usual_minutes: int = Field(
        description="The top of the dish's normal range: 90% of its orders are served within it."
    )
    suggestion: Literal["serve_ready", "check_station"] = Field(
        description=(
            "`serve_ready`: the dish is ready at the pass, take it to the table. "
            "`check_station`: ask its station and tell the guests how long."
        )
    )
    action: Literal["serve_ready", "check_station", "other"] | None = Field(
        default=None,
        description="What the manager recorded doing about it, in one touch (SCRUM-107).",
    )
    acted_at: UtcDatetime | None = None


class AlertAction(RequestModel):
    """One touch: the suggested action was done, or the manager handled it another way."""

    action: Literal["serve_ready", "check_station", "other"]


class ServiceNote(BaseModel):
    """The whole restaurant is slow: one note instead of a warning per table (SCRUM-106)."""

    detected_at: UtcDatetime = Field(
        description=(
            "When the whole restaurant was first found slow this business day; a later "
            "slowdown the same day keeps this time, so the screen labels it as the first."
        )
    )
    slow_tables: int = Field(description="Deteriorating tables at this check.")
    open_tables: int = Field(description="Open tables that could be judged at this check.")


class ServiceAlerts(BaseModel):
    business_date: str
    alerts: list[TableAlert] = Field(description="Today's table warnings, newest first.")
    learning: bool = Field(
        description=(
            "True when no dish on an open table has enough served orders (20 in 30 days) "
            "to know its normal range yet, so no table can be judged."
        )
    )
    service_note: ServiceNote | None = Field(
        default=None,
        description=(
            "Only while this check finds the whole restaurant slow: at least 3 tables, and "
            "at least half of the open tables that can be judged, deteriorating at once. "
            "Recorded once per business day."
        ),
    )
    not_notified: int = Field(
        default=0,
        description=(
            "Deteriorating tables without a warning right now, because the restaurant is "
            "slow (the note covers them) or the cap of 5 warnings per service is reached."
        ),
    )
