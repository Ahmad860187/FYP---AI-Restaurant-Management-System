"""Answer an owner's question with the runtime model (SCRUM-65 part 2, ADR-0004).

A question costs at most two model calls: ``choose`` picks a catalog metric (or says the
question is not supported) and ``word`` words the server's result through placeholders.
The restaurant is the caller's, from the staff session; the server runs the metric, fills
in every figure and uses its fixed sentences when the wording is rejected or the second
call fails. Disabled settings, limits, the budget and model failures give an
``unavailable`` answer, never an error. Every question that gets past the limits is
recorded by ``app.ai.usage``, and no database transaction stays open during a model call.
At most ``MAX_CONCURRENT_QUESTIONS`` questions are answered at once in this process (the
server runs one); another is refused at once as ``rate_limited``, unrecorded, so a slow or
unreachable provider cannot hold the request workers that ordering, kitchen and sign-in use.
The caller passes the model factory, so this module never loads the provider's SDK.
"""

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from time import monotonic
from typing import Literal
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import instructions, usage
from app.ai.config import (
    MAX_CALLS,
    MAX_CONCURRENT_QUESTIONS,
    TIMEOUT_SECONDS,
    AiSettings,
    load_settings,
)
from app.ai.model import LanguageModel, ModelUnavailable, ToolSpec, Usage
from app.ai.wording import (
    basis,
    check,
    fill,
    fixed_answer,
    future_basis,
    future_period_answer,
    guess_language,
    model_view,
    not_supported_answer,
    redact,
    unavailable_answer,
)
from app.errors import ApiError
from app.insights import metrics
from app.insights.periods import preset_dates
from app.models import Restaurant
from app.schemas.ask import (
    AskAnswer,
    Language,
    MissingData,
    MissingDataInfo,
    NotSupportedReason,
    UnavailableReason,
    is_recorded,
)
from app.schemas.insights import WEEKDAYS, MetricCatalog, MetricResult

logger = logging.getLogger(__name__)

# Argument names that would point at another restaurant; the catalog has none of them.
_OTHER_RESTAURANT_ARGUMENTS = {
    "restaurant",
    "restaurant_id",
    "restaurant_name",
    "branch",
    "branch_id",
}

# One more choose call when the catalog rejects the first choice; the last call is kept for
# the wording, so choose calls plus the wording never exceed MAX_CALLS.
CHOOSE_RETRIES = MAX_CALLS - 2

# Builds the model from ready settings; called only once the question has a slot.
ModelFactory = Callable[[AiSettings], LanguageModel]
# Per process: with several server workers the cap would apply to each of them.
_IN_FLIGHT = threading.BoundedSemaphore(MAX_CONCURRENT_QUESTIONS)


@dataclass
class _Tally:
    """What one question used, recorded by ``usage.finish``."""

    calls: int = 0
    used: Usage = field(default_factory=Usage)
    metric: str | None = None


def ask(
    session: Session,
    restaurant_id: UUID,
    question: str,
    model_factory: ModelFactory,
    settings_loader: Callable[[], AiSettings] = load_settings,
) -> AskAnswer:
    """Answer ``question`` for ``restaurant_id``, which the caller takes from the session.

    Commits the session (``usage.reserve`` and ``usage.finish`` do). An unexpected error
    still records the question as unavailable, then propagates.
    """
    language = guess_language(question)
    try:
        settings = settings_loader()
    except ValueError as error:
        logger.warning("AI answers are disabled: %s", error)
        return _unavailable("disabled", language)
    if not settings.ready:
        return _unavailable("disabled", language)
    if not _IN_FLIGHT.acquire(blocking=False):
        return _unavailable("rate_limited", language)
    try:
        reserved = usage.reserve(session, restaurant_id, settings)
        if not isinstance(reserved, int):
            return _unavailable(reserved, language)
        tally = _Tally()
        try:
            answer = _answer(session, restaurant_id, question, model_factory(settings), tally)
        except Exception:
            session.rollback()
            usage.finish(session, reserved, "unavailable", tally.metric, tally.calls, tally.used)
            raise
        usage.finish(session, reserved, answer.status, tally.metric, tally.calls, tally.used)
        return answer
    finally:
        _IN_FLIGHT.release()


def _answer(
    session: Session, restaurant_id: UUID, question: str, model: LanguageModel, tally: _Tally
) -> AskAnswer:
    redacted = redact(question)
    catalog = metrics.catalog(session, restaurant_id)
    tools = [ToolSpec(spec.name, spec.description, spec.parameters) for spec in catalog.metrics]
    branch, context = _context(session, restaurant_id, catalog)
    session.commit()  # ends the read: no transaction stays open during a model call
    deadline = monotonic() + TIMEOUT_SECONDS

    # A choice the catalog rejects (for example end_date without start_date) is asked once
    # more with a fixed note, never with the validation message, which may echo the model.
    # The retry keeps one of MAX_CALLS for the wording and stays inside the same deadline.
    language = guess_language(question)  # until a choice reports the question's language
    for attempt in range(1 + CHOOSE_RETRIES):
        tally.calls += 1
        note = f"{context}\n\n{instructions.RETRY}" if attempt else context
        try:
            choice = model.choose(
                question=redacted, tools=tools, context=note, timeout=deadline - monotonic()
            )
        except ModelUnavailable as error:
            tally.used += error.usage
            if attempt:
                return _not_supported("not_understood", language)
            return _unavailable(error.reason, language)
        tally.used += choice.usage
        language = choice.language
        if choice.metric is None:
            return _not_supported(
                choice.not_supported or "not_in_catalog", language, choice.missing
            )
        if _OTHER_RESTAURANT_ARGUMENTS & set(choice.arguments):
            return _not_supported("other_restaurant", language)
        try:
            query = metrics.parse_query(choice.metric, choice.arguments)
            break
        except (ApiError, ValidationError) as error:
            # The type only: a validation message may echo what the model wrote.
            logger.info("AI choice rejected by the catalog: %s", type(error).__name__)
            if attempt == CHOOSE_RETRIES or deadline - monotonic() <= 0:
                return _not_supported("not_understood", language)
    tally.metric = query.metric
    try:
        result = metrics.run(session, restaurant_id, query)
    except ApiError as error:
        if error.code in ("compare_overlaps", "compare_after_period", "compare_length_differs"):
            return _not_supported("not_understood", language)
        if error.code != "period_in_future":
            raise
        # The period asked about, or sales_change's comparison period: only explicit dates
        # can start after today.
        asked = [query.period, getattr(query, "compare_to", None)]
        start, end = next(
            (period.start_date, period.end_date or period.start_date)
            for period in asked
            if period and period.start_date and period.start_date > catalog.today
        )
        filters = {
            name: str(value)
            for name, value in query.model_dump(mode="json", exclude_none=True).items()
            if name not in ("metric", "period", "compare_to")
        }
        return AskAnswer(
            status="answered",
            text=future_period_answer(language),
            worded_by="server",
            language=language,
            basis=future_basis(branch, start, end, catalog.today, filters, language),
        )
    session.commit()  # ends the read before the second call
    fixed = _answered(result, fixed_answer(result, language), "server", language)
    remaining = deadline - monotonic()
    if (
        result.status != "ok"
        or remaining <= 0
        or result.metric == "operating_change"
        or _no_cause(result)
    ):
        return fixed

    view = model_view(result, language)
    tally.calls += 1
    try:
        wording = model.word(
            question=redacted,
            language=language,
            facts=view.facts,
            placeholders=list(view.placeholders),
            timeout=remaining,
        )
    except ModelUnavailable as error:
        tally.used += error.usage
        return fixed
    tally.used += wording.usage
    if not check(wording.text, view.placeholders):
        logger.info("AI wording rejected; the server's fixed sentence is shown instead.")
        return fixed
    return _answered(result, fill(wording.text, view.placeholders), "model", language)


def _no_cause(result: MetricResult) -> bool:
    """A sales_change the data does not fully explain keeps the server's own sentence.

    The model never words it: a valid figure placeholder next to an invented cause ("because
    of the rain") would pass ``check``, and SCRUM-143 AC3 says no cause may be invented. Only
    a change explained in every currency (``explained: "yes"``) is worded by the model.
    """
    return (
        result.metric == "sales_change" and result.interpretation.filters.get("explained") != "yes"
    )


def _context(session: Session, restaurant_id: UUID, catalog: MetricCatalog) -> tuple[str, str]:
    """The branch name (for the screen only) and the model's context line: today's business
    date, timezone and currency, never the restaurant's name or id.
    """
    branch, currency = session.execute(
        select(Restaurant.name, Restaurant.menu_currency).where(Restaurant.id == restaurant_id)
    ).one()
    today, weekday = catalog.today, WEEKDAYS[catalog.today.weekday()].title()
    return branch, (
        f"Today's business date: {today.isoformat()} ({weekday}). "
        f"Timezone: {catalog.timezone}. Currency: {currency}. "
        f"Period presets on this date: {preset_dates(today)}."
    )


def _answered(
    result: MetricResult, text: str, worded_by: Literal["model", "server"], language: Language
) -> AskAnswer:
    return AskAnswer(
        status="answered",
        text=text,
        worded_by=worded_by,
        language=language,
        basis=basis(result, language),
        result=result,
    )


def _not_supported(
    reason: NotSupportedReason, language: Language, missing: MissingData | None = None
) -> AskAnswer:
    """``missing`` is kept with ``not_in_catalog`` only, as ``other`` when not given."""
    kind = (missing or "other") if reason == "not_in_catalog" else None
    return AskAnswer(
        status="not_supported",
        text=not_supported_answer(reason, language, kind),
        worded_by="server",
        language=language,
        not_supported_reason=reason,
        missing=MissingDataInfo(kind=kind, recorded=is_recorded(kind)) if kind else None,
    )


def _unavailable(reason: UnavailableReason, language: Language) -> AskAnswer:
    return AskAnswer(
        status="unavailable",
        text=unavailable_answer(reason, language),
        worded_by="server",
        language=language,
        unavailable_reason=reason,
    )
