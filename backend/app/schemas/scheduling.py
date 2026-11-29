"""Weekly scheduling data. Shift inputs are wall times in the restaurant timezone."""

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, Field, NaiveDatetime

from app.schemas.staff import Input


class ScheduleShift(Input):
    member_id: UUID
    starts_at: NaiveDatetime
    ends_at: NaiveDatetime


class SchedulePublish(Input):
    week_start: date
    version: int = Field(ge=0)
    shifts: list[ScheduleShift] = Field(max_length=500)


class ScheduleMember(BaseModel):
    id: UUID
    login: str
    active: bool


class ScheduleView(BaseModel):
    week_start: date
    timezone: str
    version: int
    published_at: datetime | None
    published_weeks: list[date]
    members: list[ScheduleMember]
    shifts: list[ScheduleShift]
