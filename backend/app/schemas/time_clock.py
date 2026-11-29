"""Time clock and payroll output schemas."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.common import UtcDatetime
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
    member_id: UUID
    login: str
    scheduled_seconds: int
    actual_seconds: int
    open_punch: bool


class PayrollReport(BaseModel):
    start_date: date
    end_date: date
    timezone: str
    rows: list[PayrollRow]


class PayrollSource(BaseModel):
    id: UUID
    kind: Literal["shift", "punch"]
    starts_at: UtcDatetime
    ends_at: UtcDatetime | None
    counted_from: UtcDatetime | None
    counted_until: UtcDatetime | None
    counted_microseconds: int | None


class PayrollEvidence(BaseModel):
    start_date: date
    end_date: date
    timezone: str
    row: PayrollRow
    record_count: int
    next_offset: int | None
    records: list[PayrollSource]
