"""Runtime AI settings (ADR-0004 Rules 1 and 2), read from the environment on each use.

The key is read only from ``AI_MODEL_API_KEY`` and passed to the client explicitly, so the
SDK can never fall back to a developer's own login. It is never logged, returned or stored.
AI is off unless ``AI_ENABLED=true`` and a key is set.
"""

import os
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

# ADR-0004: a pinned model. Moving to another model needs an ADR update with a new cap.
MODEL_ID = "claude-haiku-5-5"
# Pinned so an ANTHROPIC_BASE_URL in a developer's shell never redirects the key or the data.
API_BASE_URL = "https://api.anthropic.com"
# Claude API prices for prompts up to 100,000 tokens (ADR-0004 Evidence), USD per token.
INPUT_USD_PER_TOKEN = Decimal("0.10") / 1_000_000
OUTPUT_USD_PER_TOKEN = Decimal("0.50") / 1_000_000
MAX_CALLS = 3
MAX_OUTPUT_TOKENS = 1024
TIMEOUT_SECONDS = 20.0
EFFORT = "low"
# Questions answered at once per server process; more are refused at once (rate_limited), so
# a slow provider can never take the request workers that ordering and the kitchen use.
MAX_CONCURRENT_QUESTIONS = 4
DEFAULT_SERVER_BUDGET_USD = "15.00"
DEFAULT_DAILY_QUESTIONS = 50


@dataclass(frozen=True)
class AiSettings:
    enabled: bool
    api_key: str = field(repr=False)
    server_budget_usd: Decimal = Decimal(DEFAULT_SERVER_BUDGET_USD)
    daily_questions: int = DEFAULT_DAILY_QUESTIONS

    @property
    def ready(self) -> bool:
        return self.enabled and bool(self.api_key)


def load_settings() -> AiSettings:
    """Raises ValueError for a malformed budget or limit; callers treat that as AI disabled."""
    try:
        budget = Decimal(os.getenv("AI_SERVER_BUDGET_USD", DEFAULT_SERVER_BUDGET_USD).strip())
        daily = int(os.getenv("AI_DAILY_QUESTIONS", str(DEFAULT_DAILY_QUESTIONS)).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("AI_SERVER_BUDGET_USD or AI_DAILY_QUESTIONS is not a number.") from exc
    if not budget.is_finite() or budget < 0 or daily < 0:
        raise ValueError("AI_SERVER_BUDGET_USD and AI_DAILY_QUESTIONS must not be negative.")
    return AiSettings(
        enabled=os.getenv("AI_ENABLED", "false").strip().lower() == "true",
        api_key=os.getenv("AI_MODEL_API_KEY", "").strip(),
        server_budget_usd=budget,
        daily_questions=daily,
    )
