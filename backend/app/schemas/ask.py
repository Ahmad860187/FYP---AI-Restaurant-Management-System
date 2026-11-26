"""Ask a question in plain language (SCRUM-65 part 2, ADR-0004).

A language model only picks a catalog metric and words the answer with placeholders; the
server computes and fills in every figure. The restaurant comes from the session.
"""

from typing import Annotated, Literal, get_args

from pydantic import BaseModel, Field, StringConstraints

from app.schemas.common import RequestModel
from app.schemas.insights import MetricResult

MAX_QUESTION_LENGTH = 500
Language = Literal["en", "ar", "fr"]
UnavailableReason = Literal[
    "disabled",
    "daily_limit",
    "budget",
    "timeout",
    "no_connection",
    "rate_limited",
    "refused",
    "service_error",
]
# Reasons the model may give for not answering (the not_supported tool's enum).
ModelNotSupportedReason = Literal[
    "not_in_catalog", "personal_data", "other_restaurant", "change_request"
]
# Plus not_understood: the server rejected the metric or arguments the model chose.
NotSupportedReason = Literal[ModelNotSupportedReason, "not_understood"]
# The data a not_in_catalog question needs (SCRUM-66 AC3), first those the system records
# (in app.models) but the assistant cannot use yet, then those it does not record at all.
RecordedData = Literal["food_cost", "stock", "payments", "discount_reasons", "kitchen_times"]
UnrecordedData = Literal[
    "guest_feedback",
    "reservations",
    "labour",
    "delivery_platforms",
    "weather_events",
    "competitor_prices",
    "marketing",
]
MissingData = Literal[RecordedData, UnrecordedData, "other"]


def is_recorded(kind: MissingData) -> bool:
    """Whether the system records this kind of data (``other`` counts as not recorded)."""
    return kind in get_args(RecordedData)


class AskRequest(RequestModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_LENGTH)
    ] = Field(description="What the owner typed. Phone numbers and emails are removed before use.")


class MissingDataInfo(BaseModel):
    kind: MissingData = Field(
        description="The kind of data the question needs. `other` when none of the named "
        "kinds fits; `text` then gives the general reason."
    )
    recorded: bool = Field(
        description="`true`: the system records this data, but questions about it cannot be "
        "answered yet. `false`: the system does not record it (always `false` for `other`)."
    )


class AskAnswer(BaseModel):
    status: Literal["answered", "not_supported", "unavailable"]
    text: str = Field(
        description="The answer in the asker's language. Every figure in it comes from the server."
    )
    worded_by: Literal["model", "server"] = Field(
        description="`server` when fixed sentences were used instead of the model's wording."
    )
    language: Language = Field(
        description="Language of `text`. Fixed sentences exist in English and Arabic only, so "
        "a French question answered with fixed sentences gets `en`."
    )
    basis: str | None = Field(
        None,
        description="On every answered response, whoever worded `text`: the server's sentence "
        "stating the branch, period and filters the answer covers. Show it with the answer.",
    )
    unavailable_reason: UnavailableReason | None = None
    not_supported_reason: NotSupportedReason | None = None
    missing: MissingDataInfo | None = Field(
        None,
        description="Set exactly when `not_supported_reason` is `not_in_catalog`: the data the "
        "question needs and whether the system records it. `text` already names it in words, "
        "with no figure.",
    )
    result: MetricResult | None = Field(
        None, description="The metric behind the answer: interpretation, rows and evidence."
    )
