"""Types shared by every resource in the public API contract."""

from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, PlainSerializer, WithJsonSchema


class RequestModel(BaseModel):
    """Base for request bodies: unknown fields are rejected, so clients cannot send prices."""

    model_config = ConfigDict(extra="forbid")


class Currency(StrEnum):
    """ISO 4217 codes supported by the first slice (ADR-0001 H1)."""

    USD = "USD"
    LBP = "LBP"


def _decimal_to_string(value: Decimal) -> str:
    return format(value, "f")


DecimalString = Annotated[
    Decimal,
    PlainSerializer(_decimal_to_string, return_type=str),
    WithJsonSchema(
        {
            "type": "string",
            "pattern": r"^\d+(\.\d+)?$",
            "description": "Exact non-negative decimal as a string, never a JSON number.",
            "examples": ["12.50"],
        }
    ),
]


class Money(BaseModel):
    """Server-computed amount. Clients display it and never do money arithmetic on floats."""

    model_config = ConfigDict(frozen=True)

    amount: DecimalString
    currency: Currency
