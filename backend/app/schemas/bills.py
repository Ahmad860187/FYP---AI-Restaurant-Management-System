"""Bills: what an order owes after discounts and payments (US-002, US-003)."""

from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, Field, PlainSerializer, WithJsonSchema, model_validator

from app.schemas.common import Currency, Money, MoneyAmount, RequestModel, UtcDatetime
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


def _rate_to_string(value: Decimal) -> str:
    return format(value.normalize(), "f")


Rate = Annotated[
    Decimal,
    Field(gt=0, allow_inf_nan=False, max_digits=14, decimal_places=4),
    PlainSerializer(_rate_to_string, return_type=str),
    WithJsonSchema(
        {
            "type": "string",
            "pattern": r"^\d{1,10}(\.\d{1,4})?$",
            "description": "Lebanese pounds for one US dollar, as an exact decimal string.",
            "examples": ["89500"],
        }
    ),
]


class PaymentMethod(StrEnum):
    CASH = "cash"
    CARD = "card"


class BillStatus(StrEnum):
    """`closed` only when nothing is owed: the bill closes at exactly zero."""

    OPEN = "open"
    CLOSED = "closed"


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


class ExchangeRateView(BaseModel):
    lbp_per_usd: Rate
    valid_from: UtcDatetime


class ExchangeRateUpdate(RequestModel):
    lbp_per_usd: Rate


class PaymentCreate(RequestModel):
    """What the guest hands over. The server converts it and applies it to the bill."""

    method: PaymentMethod
    currency: Currency = Field(description="Currency handed over; may differ from the bill's.")
    amount: PositiveMoneyAmount = Field(
        description="Total received or charged, including the explicit tip, in currency."
    )
    tip: MoneyAmount = Field(
        default=Decimal("0.00"),
        description=(
            "Voluntary tip included in amount, in the tendered currency. "
            "Never inferred from overpayment."
        ),
    )

    @model_validator(mode="after")
    def tip_within_received(self) -> Self:
        if self.tip > self.amount:
            raise ValueError("Tip cannot exceed the amount received.")
        return self


class Payment(BaseModel):
    id: UUID
    method: PaymentMethod
    tendered: Money = Field(description="What the guest handed over, including any tip.")
    tip: Money | None = Field(
        default=None, description="Explicit tip in the tendered currency; separate from sales."
    )
    exchange_rate: Rate | None = Field(
        default=None,
        description="LBP per USD used for this payment; set when it was in the other currency.",
    )
    applied: Money = Field(description="What the bill was credited, in the bill's currency.")
    change: Money = Field(description="Cash handed back, in the tendered currency.")
    recorded_by: str = Field(description="Login of the staff member who took the payment.")
    created_at: UtcDatetime


class Bill(BaseModel):
    """An order's lines, discounts, payments and what the guest still owes."""

    order_id: UUID
    display_number: str = Field(description=DISPLAY_NUMBER_DESCRIPTION, examples=["42"])
    channel: OrderChannel
    table_label: str | None = None
    lines: list[OrderLine]
    subtotal: Money = Field(description="Sum of line totals.")
    discounts: list[Discount]
    discount_total: Money
    total: Money = Field(description="Subtotal minus discounts: what the guest owes.")
    payments: list[Payment]
    paid: Money = Field(description="Sum of payments applied to the bill, excluding tips.")
    tip_total: Money | None = Field(
        default=None,
        description=(
            "Tips in bill currency, converted at each payment snapshot rate. "
            "Excluded from bill total and balance."
        ),
    )
    balance: Money = Field(description="Total minus paid: what is still owed.")
    status: BillStatus
    exchange_rate: ExchangeRateView | None = Field(
        default=None, description="The restaurant's current rate, if one is set."
    )
    balance_in_other_currency: Money | None = Field(
        default=None,
        description="The balance at the current rate in the other currency, for quoting.",
    )
    created_at: UtcDatetime


class BillSummary(BaseModel):
    """One of today's bills in the cashier's list."""

    order_id: UUID
    display_number: str = Field(description=DISPLAY_NUMBER_DESCRIPTION, examples=["42"])
    channel: OrderChannel
    table_label: str | None = None
    total: Money
    balance: Money
    status: BillStatus
    created_at: UtcDatetime
