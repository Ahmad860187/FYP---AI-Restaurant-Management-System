"""Types shared by every resource in the public API contract."""

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    WithJsonSchema,
)

MONEY_DECIMAL_PLACES = 2
MONEY_MAX_DIGITS = 14  # matches the NUMERIC(14,2) columns in SCRUM-128


class RequestModel(BaseModel):
    """Base for request bodies: unknown fields are rejected, so clients cannot send prices."""

    model_config = ConfigDict(extra="forbid")


class Currency(StrEnum):
    """ISO 4217 codes supported by the first slice (ADR-0001 H1)."""

    USD = "USD"
    LBP = "LBP"


def _money_to_string(value: Decimal) -> str:
    return format(value.quantize(Decimal(1).scaleb(-MONEY_DECIMAL_PLACES)), "f")


MoneyAmount = Annotated[
    Decimal,
    Field(
        ge=0,
        allow_inf_nan=False,
        max_digits=MONEY_MAX_DIGITS,
        decimal_places=MONEY_DECIMAL_PLACES,
    ),
    PlainSerializer(_money_to_string, return_type=str),
    WithJsonSchema(
        {
            "type": "string",
            "pattern": r"^\d{1,12}\.\d{2}$",
            "description": "Exact non-negative amount with exactly 2 decimals, as a string.",
            "examples": ["12.50"],
        }
    ),
]


class Money(BaseModel):
    """Server-computed amount. Clients display it and never do money arithmetic on floats."""

    model_config = ConfigDict(frozen=True)

    amount: MoneyAmount
    currency: Currency


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


def _utc_to_string(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


UtcDatetime = Annotated[
    AwareDatetime,
    AfterValidator(_to_utc),
    PlainSerializer(_utc_to_string, return_type=str),
    WithJsonSchema(
        {
            "type": "string",
            "format": "date-time",
            "description": "RFC 3339 timestamp in UTC, always ending in Z.",
            "examples": ["2026-10-18T12:00:00Z"],
        }
    ),
]
"""Timezone-aware instant, normalized to UTC. Naive datetimes are rejected."""
