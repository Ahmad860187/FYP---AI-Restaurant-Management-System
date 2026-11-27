"""Service alerts for the manager on duty (EP-13: SCRUM-105)."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.common import UtcDatetime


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


class ServiceAlerts(BaseModel):
    business_date: str
    alerts: list[TableAlert] = Field(description="Today's table warnings, newest first.")
    learning: bool = Field(
        description=(
            "True when no dish on an open table has enough served orders (20 in 30 days) "
            "to know its normal range yet, so no table can be judged."
        )
    )
