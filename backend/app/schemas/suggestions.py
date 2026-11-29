"""Daily suggestions, their evidence and explicit owner decisions."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.schemas.common import RequestModel

SuggestionChoice = Literal["approved", "declined"]
SuggestionExecution = Literal["manual", "applied", "not_requested"]
SuggestionKind = Literal["sales", "cost", "prep", "service"]
SuggestionId = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class SuggestionEvidenceDetail(BaseModel):
    label: str
    label_key: str | None = None
    value: str


class SuggestionEvidence(BaseModel):
    summary: str
    summary_key: str | None = None
    details: list[SuggestionEvidenceDetail]
    source: dict[str, Any] | None = None


class SuggestionEffect(BaseModel):
    amount: str = Field(description="Exact non-negative decimal amount, as a string.")
    unit: Literal["USD", "LBP", "minutes"]


class SuggestionPriceChange(BaseModel):
    current_price: str
    proposed_price: str
    currency: Literal["USD", "LBP"]


class DailySuggestion(BaseModel):
    id: SuggestionId
    kind: SuggestionKind
    subject: str
    title: str
    title_key: str | None = None
    title_params: dict[str, str | int] = Field(default_factory=dict)
    expected_effect: SuggestionEffect
    evidence: SuggestionEvidence
    price_change: SuggestionPriceChange | None = None
    decision: SuggestionChoice | None = None
    execution_status: SuggestionExecution | None = None
    price_approval_id: UUID | None = None


class DailySuggestions(BaseModel):
    business_date: date
    timezone: str
    can_decide: bool = Field(description="Only owners can record decisions in this release.")
    suggestions: list[DailySuggestion] = Field(max_length=3)


class SuggestionDecisionRequest(RequestModel):
    decision: SuggestionChoice
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=240)] | None = None
    confirmed_price: Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)] | None = None

    @model_validator(mode="after")
    def validate_decision_fields(self) -> Self:
        self.reason = self.reason or None
        if self.reason is not None and self.decision != "declined":
            raise ValueError("A reason is only accepted when declining a suggestion.")
        if self.confirmed_price is not None and self.decision != "approved":
            raise ValueError("A confirmed price requires approval.")
        return self


class SuggestionDecisionResult(BaseModel):
    decision: SuggestionChoice
    execution_status: SuggestionExecution
    price_approval_id: UUID | None = None
