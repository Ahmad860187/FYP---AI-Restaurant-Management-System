"""Daily suggestions, their evidence and explicit owner decisions."""

from datetime import date
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.schemas.common import RequestModel

SuggestionChoice = Literal["approved", "declined"]
SuggestionExecution = Literal["manual", "pending_integration", "not_requested"]
SuggestionKind = Literal["sales", "cost", "prep", "service"]
SuggestionId = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class SuggestionEvidenceDetail(BaseModel):
    label: str
    value: str


class SuggestionEvidence(BaseModel):
    summary: str
    details: list[SuggestionEvidenceDetail]
    source: dict[str, Any] | None = None


class SuggestionEffect(BaseModel):
    amount: str = Field(description="Exact non-negative decimal amount, as a string.")
    unit: Literal["USD", "LBP", "minutes"]


class DailySuggestion(BaseModel):
    id: SuggestionId
    kind: SuggestionKind
    subject: str
    title: str
    expected_effect: SuggestionEffect
    evidence: SuggestionEvidence
    decision: SuggestionChoice | None = None
    execution_status: SuggestionExecution | None = None


class DailySuggestions(BaseModel):
    business_date: date
    timezone: str
    can_decide: bool = Field(description="Only owners can record decisions in this release.")
    suggestions: list[DailySuggestion] = Field(max_length=3)


class SuggestionDecisionRequest(RequestModel):
    decision: SuggestionChoice
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=240)] | None = None

    @model_validator(mode="after")
    def reason_requires_decline(self) -> Self:
        self.reason = self.reason or None
        if self.reason is not None and self.decision != "declined":
            raise ValueError("A reason is only accepted when declining a suggestion.")
        return self


class SuggestionDecisionResult(BaseModel):
    decision: SuggestionChoice
    execution_status: SuggestionExecution
