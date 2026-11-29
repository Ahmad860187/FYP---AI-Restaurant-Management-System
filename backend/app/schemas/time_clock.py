"""Time clock and payroll output schemas."""

from datetime import date, datetime

from pydantic import BaseModel, Field

from app.schemas.staff import Input


class ClockChange(Input):
    clocked_in: bool
    version: int = Field(ge=0)


class ClockView(BaseModel):
    version: int
    clocked_in: bool
    starts_at: datetime | None
    ends_at: datetime | None


class PayrollRow(BaseModel):
    login: str
    scheduled_seconds: int
    actual_seconds: int
    open_punch: bool


class PayrollReport(BaseModel):
    start_date: date
    end_date: date
    timezone: str
    rows: list[PayrollRow]
