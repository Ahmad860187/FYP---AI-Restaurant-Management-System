"""Order placement and retrieval (US-001)."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, Field, StrictInt, model_validator

from app.schemas.common import Money, RequestModel

MAX_LINE_QUANTITY = 99
MAX_ORDER_LINES = 50
MAX_NOTES_LENGTH = 140
MAX_TABLE_LABEL_LENGTH = 20


class OrderChannel(StrEnum):
    """Sprint 1 channels; pickup and delivery (OP-02) are later additions."""

    DINE_IN = "dine_in"
    TAKEAWAY = "takeaway"


class LineStatus(StrEnum):
    """Kitchen lifecycle of one order line: queued -> preparing -> ready -> served."""

    QUEUED = "queued"
    PREPARING = "preparing"
    READY = "ready"
    SERVED = "served"


class OrderLineCreate(RequestModel):
    """One line as sent by the client. The same menu item may appear on several lines."""

    menu_item_id: UUID
    quantity: Annotated[StrictInt, Field(ge=1, le=MAX_LINE_QUANTITY)]
    notes: Annotated[str | None, Field(min_length=1, max_length=MAX_NOTES_LENGTH)] = Field(
        default=None, description="Free-text kitchen note, e.g. 'no onions'."
    )


class OrderCreate(RequestModel):
    """New order. Prices are never accepted from the client; the server computes them."""

    channel: OrderChannel
    table_label: Annotated[str | None, Field(min_length=1, max_length=MAX_TABLE_LABEL_LENGTH)] = (
        Field(default=None, description="Required for dine_in, e.g. 'T12' or 'Terrace 3'.")
    )
    lines: Annotated[list[OrderLineCreate], Field(min_length=1, max_length=MAX_ORDER_LINES)]

    @model_validator(mode="after")
    def dine_in_needs_table(self) -> Self:
        if self.channel is OrderChannel.DINE_IN and self.table_label is None:
            raise ValueError("table_label is required for dine_in orders")
        return self


class OrderLine(BaseModel):
    id: UUID
    menu_item_id: UUID
    name: str = Field(description="Menu item name captured when the order was placed.")
    quantity: int
    notes: str | None = None
    unit_price: Money
    line_total: Money
    status: LineStatus


class Order(BaseModel):
    id: UUID
    restaurant_id: UUID
    display_number: str = Field(
        description="Short server-assigned reference for staff screens; format not guaranteed."
    )
    channel: OrderChannel
    table_label: str | None = None
    lines: list[OrderLine]
    total: Money = Field(
        description="Sum of line totals. Tax and service charges are not modelled yet."
    )
    created_at: datetime
