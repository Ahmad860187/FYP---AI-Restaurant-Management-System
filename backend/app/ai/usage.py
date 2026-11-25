"""Question limits and the server budget for the runtime model (ADR-0004 Rule 2).

Every question gets an ``ai_questions`` row before the model is called (``reserve``) and
its outcome, calls, tokens and cost afterwards (``finish``). A restaurant may ask
``AI_DAILY_QUESTIONS`` per business day (04:00 rollover in its timezone, like order
numbers); the deployment stops calling once this UTC calendar month's recorded cost
reaches ``AI_SERVER_BUDGET_USD``. Both functions commit, so no transaction stays open
while the model is called.
"""

from decimal import ROUND_HALF_UP, Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy import insert, text, update
from sqlalchemy.orm import Session

from app.ai.config import INPUT_USD_PER_TOKEN, OUTPUT_USD_PER_TOKEN, AiSettings
from app.ai.model import Usage
from app.models import BUSINESS_DAY_ROLLOVER_HOURS, AiQuestion
from app.order_numbers import RestaurantNotFoundError

Refusal = Literal["daily_limit", "budget"]
Outcome = Literal["answered", "not_supported", "unavailable"]

MICRO_USD = Decimal("0.000001")
# Two-key advisory locks: this namespace keeps AI question slots apart from other locks.
_LOCK_NAMESPACE = 65
_LOCK = text(
    "SELECT pg_advisory_xact_lock(:namespace, hashtext(CAST(:restaurant_id AS text)))"
).bindparams(namespace=_LOCK_NAMESPACE)
# PostgreSQL does the timezone arithmetic, as for order numbers (app/order_numbers.py).
# The month bounds are computed in UTC wall-clock time, so DST in the session's timezone
# never shifts them.
_STATE = text(
    f"""
    WITH today AS (
        SELECT id,
               ((now() AT TIME ZONE timezone)
                - interval '{BUSINESS_DAY_ROLLOVER_HOURS} hours')::date AS business_date
        FROM restaurants WHERE id = :restaurant_id
    ), month AS (
        SELECT date_trunc('month', now() AT TIME ZONE 'UTC') AS start
    )
    SELECT today.business_date,
           (SELECT count(*) FROM ai_questions AS q
             WHERE q.restaurant_id = today.id
               AND q.business_date = today.business_date) AS asked_today,
           (SELECT coalesce(sum(q.cost_usd), 0) FROM ai_questions AS q
             WHERE q.asked_at >= month.start AT TIME ZONE 'UTC'
               AND q.asked_at < (month.start + interval '1 month') AT TIME ZONE 'UTC'
           ) AS month_cost_usd
    FROM today, month
    """
)


def cost(usage: Usage) -> Decimal:
    """USD cost of the reported tokens, to the micro-dollar (ROUND_HALF_UP)."""
    total = usage.input_tokens * INPUT_USD_PER_TOKEN + usage.output_tokens * OUTPUT_USD_PER_TOKEN
    return total.quantize(MICRO_USD, rounding=ROUND_HALF_UP)


def reserve(session: Session, restaurant_id: UUID, settings: AiSettings) -> int | Refusal:
    """Record a pending question and return its id, or the reason no question is allowed.

    The restaurant's advisory lock serialises concurrent asks, so two cannot both take the
    last slot of the day. The budget is the deployment's, summed over every restaurant;
    pending rows cost nothing until ``finish``. Commits the session, including anything
    the caller left pending, and rolls it back on an error.
    """
    try:
        session.execute(_LOCK, {"restaurant_id": restaurant_id})
        state = session.execute(_STATE, {"restaurant_id": restaurant_id}).one_or_none()
        if state is None:
            raise RestaurantNotFoundError(restaurant_id)
        reserved: int | Refusal
        if state.asked_today >= settings.daily_questions:
            reserved = "daily_limit"
        elif state.month_cost_usd >= settings.server_budget_usd:
            reserved = "budget"
        else:
            reserved = session.execute(
                insert(AiQuestion)
                .values(
                    restaurant_id=restaurant_id,
                    business_date=state.business_date,
                    outcome="pending",
                )
                .returning(AiQuestion.id)
            ).scalar_one()
        session.commit()
    except Exception:
        session.rollback()
        raise
    return reserved


def finish(
    session: Session,
    question_id: int,
    outcome: Outcome,
    metric: str | None,
    calls: int,
    usage: Usage,
) -> None:
    """Record how a reserved question ended, with its model calls, tokens and cost; commits.

    Raises LookupError when the question is not a pending one, so a question cannot be
    finished twice.
    """
    try:
        finished = session.execute(
            update(AiQuestion)
            .where(AiQuestion.id == question_id, AiQuestion.outcome == "pending")
            .values(
                outcome=outcome,
                metric=metric,
                model_calls=calls,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cost_usd=cost(usage),
            )
            .execution_options(synchronize_session=False)
        )
        if finished.rowcount != 1:
            raise LookupError(f"AI question {question_id} is not pending.")
        session.commit()
    except Exception:
        session.rollback()
        raise
