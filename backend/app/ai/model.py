"""The one interface between owner questions and a language model (ADR-0004).

``app.ai.anthropic_model`` implements it for the Claude API; tests use a fake. The model
only picks a catalog metric (or says the question is not supported) and words an answer
that refers to figures through placeholders such as ``{{r1.net_sales}}``.
"""

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.schemas.ask import Language, MissingData, ModelNotSupportedReason, UnavailableReason


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens, self.output_tokens + other.output_tokens
        )


@dataclass(frozen=True)
class ToolSpec:
    """One metric the model may pick: its catalog name, description and JSON Schema."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class Choice:
    """The model's pick; ``metric`` is None (with a reason) when the question is not supported.

    ``missing`` is set only with ``not_in_catalog``: the kind of data the question needs.
    """

    metric: str | None
    arguments: dict[str, Any]
    language: Language
    not_supported: ModelNotSupportedReason | None = None
    usage: Usage = field(default_factory=Usage)
    missing: MissingData | None = None


@dataclass(frozen=True)
class Wording:
    text: str
    usage: Usage = field(default_factory=Usage)


class ModelUnavailable(Exception):
    """The model could not be used. ``reason`` is shown to the user; provider details are not."""

    def __init__(self, reason: UnavailableReason, usage: Usage | None = None) -> None:
        super().__init__(reason)
        self.reason: UnavailableReason = reason
        self.usage = usage or Usage()


class LanguageModel(Protocol):
    def choose(self, question: str, tools: list[ToolSpec], context: str, timeout: float) -> Choice:
        """Pick one tool for ``question``. ``context`` holds today's date, timezone, currency."""
        ...

    def word(
        self, question: str, language: Language, facts: str, placeholders: list[str], timeout: float
    ) -> Wording:
        """Word an answer from ``facts`` using only ``placeholders`` for figures and dates."""
        ...
