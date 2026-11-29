"""Order placement and retrieval (US-001)."""

import unicodedata
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field, StrictInt, StringConstraints
from pydantic_core import PydanticCustomError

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


# Invisible characters are removed before a label is checked, so nothing blank or
# reversed reaches a ticket: every Unicode format character (category Cf: zero-width
# spaces and joiners, bidi marks and overrides, the soft hyphen, invisible operators,
# U+FEFF ...) and the blank fillers that are not Cf (combining grapheme joiner,
# Hangul fillers, braille blank, musical null notehead: letters or symbols to Unicode,
# yet they draw nothing). The frontend's allergenLabel removes the same set.
_BLANKS = frozenset("\u034f\u115f\u1160\u2800\u3164\uffa0\U0001d159")


def _visible(value: object) -> object:
    if not isinstance(value, str):
        return value
    return "".join(ch for ch in value if ch not in _BLANKS and unicodedata.category(ch) != "Cf")


def _readable(label: str) -> str:
    """Refuses a label with no visible character left (e.g. only variation selectors).

    Visible means a letter, number, punctuation mark or symbol (categories L, N, P, S).
    A character this server's Unicode tables do not know yet (Cn) also counts: the
    frontend may have newer tables, and must never send a label the server refuses.
    """
    for ch in label:
        category = unicodedata.category(ch)
        if category[0] in "LNPS" or category == "Cn":
            return label
    raise PydanticCustomError("string_too_short", "Label has no visible character.")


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
            AfterValidator(_readable),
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
    "screens show them prominently until the line is served. Invisible characters "
    "(Unicode format characters such as zero-width and bidi controls, and blank fillers) "
    "are removed and labels trimmed; labels must keep at least one visible letter, "
    "number, punctuation mark or symbol, must not contain control characters, and "
    "repeats (ignoring case) are dropped. They are not checked against the dish's own "
    "allergens."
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
    expected_total: Money | None = Field(
        default=None, description="Total shown in review. The server still prices each line."
    )


class TakeawayOrderCreate(RequestModel):
    """Order collected at the counter; sending `table_label` is rejected."""

    channel: Literal[OrderChannel.TAKEAWAY]
    lines: OrderLines


OrderCreate = DineInOrderCreate | TakeawayOrderCreate
"""Body of POST /orders, discriminated by `channel`."""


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
