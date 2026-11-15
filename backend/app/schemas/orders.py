"""Order placement and retrieval (US-001)."""

import re
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field, StrictInt, StringConstraints

from app.schemas.common import Money, RequestModel, UtcDatetime

MAX_LINE_QUANTITY = 99
MAX_ORDER_LINES = 50
MAX_NOTES_LENGTH = 140
MAX_TABLE_LABEL_LENGTH = 20
MAX_ALLERGEN_LABEL_LENGTH = 50
MAX_ALLERGEN_REQUIREMENTS = 14
MAX_LINE_MODIFIERS = 10

DISPLAY_NUMBER_DESCRIPTION = (
    "Staff-facing order number, sent as a string. Restarts at 1 each business day per "
    "restaurant; the business day rolls over at 04:00 in the restaurant's timezone "
    "(Asia/Beirut by default). Unique per restaurant and business day."
)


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


# Zero-width characters (U+200B-U+200D, U+2060, U+FEFF) and bidi marks and overrides
# (U+061C, U+200E-U+200F, U+202A-U+202E, U+2066-U+2069): invisible on a ticket, so a
# label made of them would show an empty ALLERGY banner, and an override can display
# a word reversed. They are removed before the label is checked.
_INVISIBLE = re.compile("[\u061c\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]")


def _visible(value: object) -> object:
    return _INVISIBLE.sub("", value) if isinstance(value, str) else value


def _distinct(labels: list[str]) -> list[str]:
    """Drops repeats of a label, ignoring case, so "Sesame" and "sesame" show once.

    Plain lower-casing, not ``casefold``: the frontend compares with ``toLowerCase()``, so
    the waiter's screen and the kitchen ticket agree on what is a repeat (barring
    characters newer than the server's Unicode version).
    """
    seen: set[str] = set()
    kept = []
    for label in labels:
        if label.lower() not in seen:
            seen.add(label.lower())
            kept.append(label)
    return kept


AllergenRequirements = Annotated[
    list[
        Annotated[
            # The string rules stay on the inner type so they run natively (trim, then
            # length and pattern with their usual error codes); invisible characters are
            # removed before them.
            Annotated[
                str,
                StringConstraints(
                    strip_whitespace=True,
                    min_length=1,
                    max_length=MAX_ALLERGEN_LABEL_LENGTH,
                    # No control characters: PostgreSQL cannot store NUL, and none belong
                    # on a ticket.
                    pattern=r"^[^\x00-\x1f\x7f-\x9f]*$",
                ),
            ],
            BeforeValidator(_visible),
        ]
    ],
    Field(max_length=MAX_ALLERGEN_REQUIREMENTS),
    AfterValidator(_distinct),
]


def _first_of_each(ids: list[UUID]) -> list[UUID]:
    """Drops a repeated modifier id, keeping the order the modifiers were chosen in."""
    return list(dict.fromkeys(ids))


ModifierIds = Annotated[
    list[UUID], Field(max_length=MAX_LINE_MODIFIERS), AfterValidator(_first_of_each)
]
MODIFIER_IDS_DESCRIPTION = (
    "Modifiers chosen for this line (US-010a), from the dish's `modifiers` on the menu, "
    'e.g. "No tahini". The server recomputes the line\'s allergens from the recipe with '
    "them applied. They do not change the price. Repeats are dropped."
)
MODIFIERS_DESCRIPTION = (
    "Modifiers chosen for this line, in the order chosen; names are captured when the "
    "order was placed."
)


class ChosenModifier(BaseModel):
    id: UUID
    name: str


ALLERGEN_REQUIREMENTS_DESCRIPTION = (
    "Allergens the guest stated for this line (US-010), e.g. a sesame allergy. Kitchen "
    "screens show them prominently until the line is served. Invisible formatting "
    "characters (zero-width and bidi controls) are removed and labels trimmed; labels must "
    "not contain control characters, and repeats (ignoring case) are dropped. They are not "
    "checked against the dish's own allergens."
)


class OrderLineCreate(RequestModel):
    """One line as sent by the client. The same menu item may appear on several lines."""

    menu_item_id: UUID
    quantity: Annotated[StrictInt, Field(ge=1, le=MAX_LINE_QUANTITY)]
    notes: Annotated[str | None, Field(min_length=1, max_length=MAX_NOTES_LENGTH)] = Field(
        default=None, description="Free-text kitchen note, e.g. 'no onions'."
    )
    allergen_requirements: AllergenRequirements = Field(
        default_factory=list, description=ALLERGEN_REQUIREMENTS_DESCRIPTION
    )
    modifier_ids: ModifierIds = Field(default_factory=list, description=MODIFIER_IDS_DESCRIPTION)


OrderLines = Annotated[list[OrderLineCreate], Field(min_length=1, max_length=MAX_ORDER_LINES)]


class DineInOrderCreate(RequestModel):
    """Order served at a table; `table_label` is required."""

    channel: Literal[OrderChannel.DINE_IN]
    table_label: Annotated[
        str, Field(min_length=1, max_length=MAX_TABLE_LABEL_LENGTH, examples=["T12"])
    ]
    lines: OrderLines


class TakeawayOrderCreate(RequestModel):
    """Order collected at the counter; sending `table_label` is rejected."""

    channel: Literal[OrderChannel.TAKEAWAY]
    lines: OrderLines


OrderCreate = DineInOrderCreate | TakeawayOrderCreate
"""Body of POST /orders, discriminated by `channel`. Prices are never accepted from clients."""


class OrderLine(BaseModel):
    id: UUID
    menu_item_id: UUID
    name: str = Field(description="Menu item name captured when the order was placed.")
    quantity: int
    notes: str | None = None
    allergen_requirements: list[str] = Field(
        default_factory=list, description=ALLERGEN_REQUIREMENTS_DESCRIPTION
    )
    modifiers: list[ChosenModifier] = Field(default_factory=list, description=MODIFIERS_DESCRIPTION)
    unit_price: Money
    line_total: Money
    status: LineStatus


class Order(BaseModel):
    id: UUID
    restaurant_id: UUID
    display_number: str = Field(description=DISPLAY_NUMBER_DESCRIPTION, examples=["42"])
    channel: OrderChannel
    table_label: str | None = None
    lines: list[OrderLine]
    total: Money = Field(
        description=(
            "Sum of line totals, in the restaurant's menu currency. "
            "Tax and service charges are not modelled yet."
        )
    )
    created_at: UtcDatetime
