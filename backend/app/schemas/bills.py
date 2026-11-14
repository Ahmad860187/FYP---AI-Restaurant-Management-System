"""Bills: what an order owes after discounts (US-002, US-003)."""

from decimal import Decimal
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, Field, PlainSerializer, WithJsonSchema, model_validator

from app.schemas.common import Money, MoneyAmount, RequestModel, UtcDatetime
from app.schemas.orders import DISPLAY_NUMBER_DESCRIPTION, OrderChannel, OrderLine


def _percent_to_string(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01")), "f")


Percent = Annotated[
    Decimal,
    Field(gt=0, le=100, allow_inf_nan=False, max_digits=5, decimal_places=2),
    PlainSerializer(_percent_to_string, return_type=str),
    WithJsonSchema(
        {
            "type": "string",
            "pattern": r"^\d{1,3}(\.\d{1,2})?$",
            "description": "Percentage of the order subtotal, above 0 and at most 100.",
            "examples": ["10"],
        }
    ),
]
PositiveMoneyAmount = Annotated[MoneyAmount, Field(gt=0)]


class DiscountReason(BaseModel):
    """One entry in the restaurant's configured list of discount reasons."""

    id: UUID
    label: str


class DiscountCreate(RequestModel):
    """Give a discount. Send exactly one of `percent` or `amount`; the reason is mandatory."""

    reason_id: UUID = Field(description="One of the restaurant's active discount reasons.")
    percent: Percent | None = None
    amount: PositiveMoneyAmount | None = Field(
        default=None, description="Fixed amount off, in the order's currency."
    )

    @model_validator(mode="after")
    def exactly_one_value(self) -> Self:
        if (self.percent is None) == (self.amount is None):
            raise ValueError("Send exactly one of percent or amount.")
        return self


class Discount(BaseModel):
    id: UUID
    reason_id: UUID
    reason: str = Field(description="Reason label captured when the discount was given.")
    percent: Percent | None = None
    amount: Money = Field(description="Money taken off, computed by the server.")
    applied_by: str = Field(description="Login of the staff member who gave the discount.")
    created_at: UtcDatetime


class Bill(BaseModel):
    """An order's lines, discounts and what the guest owes."""

    order_id: UUID
    display_number: str = Field(description=DISPLAY_NUMBER_DESCRIPTION, examples=["42"])
    channel: OrderChannel
    table_label: str | None = None
    lines: list[OrderLine]
    subtotal: Money = Field(description="Sum of line totals.")
    discounts: list[Discount]
    discount_total: Money
    total: Money = Field(description="Subtotal minus discounts: what the guest owes.")
    created_at: UtcDatetime


class BillSummary(BaseModel):
    """One of today's bills in the cashier's list."""

    order_id: UUID
    display_number: str = Field(description=DISPLAY_NUMBER_DESCRIPTION, examples=["42"])
    channel: OrderChannel
    table_label: str | None = None
    total: Money
    created_at: UtcDatetime
