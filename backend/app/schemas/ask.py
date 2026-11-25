"""Ask a question in plain language (SCRUM-65 part 2, ADR-0004).

A language model only picks a catalog metric and words the answer with placeholders; the
server computes and fills in every figure. The restaurant comes from the session.
"""

from typing import Annotated, Literal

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


class AskRequest(RequestModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_LENGTH)
    ] = Field(description="What the owner typed. Phone numbers and emails are removed before use.")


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
    result: MetricResult | None = Field(
        None, description="The metric behind the answer: interpretation, rows and evidence."
    )
