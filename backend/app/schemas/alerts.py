"""Service alerts for the manager on duty (EP-13: SCRUM-105)."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.common import RequestModel, UtcDatetime

IncidentKind = Literal["service_request", "remake"]
AlertSuggestion = Literal["serve_ready", "check_station", "check_guest", "confirm_remake"]
AlertActionKind = Literal["serve_ready", "check_station", "check_guest", "confirm_remake", "other"]


class TableIncidentCreate(RequestModel):
    kind: IncidentKind


class TableAlert(BaseModel):
    """One deteriorating table visit: the table, one line of context and one action."""

    id: UUID
    table_label: str
    detected_at: UtcDatetime
    kind: Literal["wait", "service_request", "remake"] = "wait"
    item_name: str | None = None
    station_name: str | None = None
    waited_minutes: int | None = None
    usual_minutes: int | None = None
    incident_count: int | None = None
    usual_count: int | None = None
    suggestion: AlertSuggestion
    action: AlertActionKind | None = Field(
        default=None,
        description="What the manager recorded doing about it, in one touch (SCRUM-107).",
    )
    acted_at: UtcDatetime | None = None


class AlertAction(RequestModel):
    """One touch: the suggested action was done, or the manager handled it another way."""

    action: AlertActionKind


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
    on_duty: bool = Field(
        description="Whether the caller can receive warnings, including the no-clock-in fallback."
    )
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
