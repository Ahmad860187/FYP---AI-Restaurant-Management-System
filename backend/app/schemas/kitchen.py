"""Kitchen station view (US-019) and its real-time notification events."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, TypeAdapter

from app.schemas.common import RequestModel, UtcDatetime
from app.schemas.orders import (
    ALLERGEN_REQUIREMENTS_DESCRIPTION,
    DISPLAY_NUMBER_DESCRIPTION,
    MODIFIERS_DESCRIPTION,
    ChosenModifier,
    LineStatus,
    OrderChannel,
)


class Station(BaseModel):
    id: UUID
    name: str


class TicketLine(BaseModel):
    order_line_id: UUID
    name: str
    quantity: int
    notes: str | None = None
    allergens: list[str] = Field(
        default_factory=list,
        description=(
            "Allergen labels captured when the order was placed, not live menu labels. "
            "Computed from the recipe with the line's modifiers applied (US-010a)."
        ),
    )
    allergen_requirements: list[str] = Field(
        default_factory=list, description=ALLERGEN_REQUIREMENTS_DESCRIPTION
    )
    modifiers: list[ChosenModifier] = Field(default_factory=list, description=MODIFIERS_DESCRIPTION)
    status: LineStatus


class KitchenTicket(BaseModel):
    """The lines of one order that are routed to one station."""

    order_id: UUID
    display_number: str = Field(description=DISPLAY_NUMBER_DESCRIPTION)
    channel: OrderChannel
    table_label: str | None = None
    placed_at: UtcDatetime
    lines: list[TicketLine]


class StationQueue(BaseModel):
    """Authoritative snapshot of a station's open tickets, oldest first.

    Kitchen screens reload this after (re)connecting, so a missed event never loses an order.
    """

    station_id: UUID
    generated_at: UtcDatetime
    tickets: list[KitchenTicket]


class StationLoad(BaseModel):
    """One station's open items against its measured normal level (SCRUM-108)."""

    station_id: UUID
    name: str
    state: Literal["learning", "normal", "overloaded"] = Field(
        description=(
            "`learning`: too little timing data (fewer than 50 finished lines in 30 days), "
            "so no warning is raised. `overloaded`: more open items than its normal level."
        )
    )
    open_items: int = Field(description="Lines at this station not ready yet.")
    normal_items: float | None = Field(
        default=None,
        description=(
            "Measured normal level: the 90th percentile of the open lines counted each "
            "time a line reached the station in the last 30 days. Null while learning."
        ),
    )
    tables: list[str] = Field(
        default_factory=list,
        description=(
            "Tables (or `#<order number>` for takeaway) with open lines here, oldest "
            "order first. Empty unless overloaded or learning."
        ),
    )
    expected_delay_minutes: int | None = Field(
        default=None,
        description=(
            "Only when overloaded: extra waiting from the lines above the normal level, "
            "by Little's law with the station's median arrival-to-ready time."
        ),
    )


class LineStatusUpdate(RequestModel):
    """One-touch advance. Allowed: queued->preparing, preparing->ready, ready->served."""

    status: Literal[LineStatus.PREPARING, LineStatus.READY, LineStatus.SERVED]


class LineStatusChange(BaseModel):
    order_line_id: UUID
    status: LineStatus
    updated_at: UtcDatetime


class TicketCreatedEvent(BaseModel):
    type: Literal["ticket.created"]
    event_id: UUID
    occurred_at: UtcDatetime
    restaurant_id: UUID
    station_id: UUID
    ticket: KitchenTicket


class LineStatusChangedEvent(BaseModel):
    type: Literal["order_line.status_changed"]
    event_id: UUID
    occurred_at: UtcDatetime
    restaurant_id: UUID
    station_id: UUID
    order_id: UUID
    order_line_id: UUID
    status: LineStatus


KitchenEvent = Annotated[TicketCreatedEvent | LineStatusChangedEvent, Field(discriminator="type")]
"""Messages pushed on the station WebSocket. Notifications only; REST stays the source of truth."""

kitchen_event_adapter: TypeAdapter[TicketCreatedEvent | LineStatusChangedEvent] = TypeAdapter(
    KitchenEvent
)
