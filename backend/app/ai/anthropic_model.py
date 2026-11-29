"""Claude API adapter for owner questions (ADR-0004 Rules 1, 2 and 5).

``AnthropicModel`` implements ``LanguageModel`` with Claude Haiku 5.5: each call is one
forced, strict tool call at low effort, at most 1,024 output tokens, with no retries. Each
call gets per-phase network limits (connect, used for TCP and again for TLS, then write,
pool and read) that add up to the caller's remaining time; httpx limits each phase, not the
whole call, and the DNS lookup is not limited. Every failure becomes ``ModelUnavailable``
with a reason the user can read. Logs carry only the error class, stop reason and request
id, never the key, headers, question or facts; once a model is built the SDK's own DEBUG
log (which prints request bodies) is held at INFO. ``anthropic`` is imported only when a
client is built or a call is made.
"""

import copy
import json
import logging
import os
import re
from typing import Any, get_args

from app.ai import instructions
from app.ai.config import (
    API_BASE_URL,
    EFFORT,
    MAX_OUTPUT_TOKENS,
    MODEL_ID,
    TIMEOUT_SECONDS,
    AiSettings,
)
from app.ai.model import Choice, ModelUnavailable, ToolSpec, Usage, Wording
from app.schemas.ask import Language, MissingData, ModelNotSupportedReason, UnavailableReason

logger = logging.getLogger(__name__)

NOT_SUPPORTED_TOOL = "not_supported"
WRITE_ANSWER_TOOL = "write_answer"
LANGUAGES: tuple[str, ...] = get_args(Language)
NOT_SUPPORTED_REASONS: tuple[str, ...] = get_args(ModelNotSupportedReason)
MISSING_DATA: tuple[str, ...] = get_args(MissingData)
LANGUAGE_NAMES = {"en": "English", "ar": "Arabic", "fr": "French"}
# Keywords strict tool use accepts. Others are dropped; limits and defaults stay readable in
# the description, and the server validates the arguments again with ``parse_query``.
_KEPT = {"type", "enum", "const", "description", "properties", "required", "$ref", "$defs"}
_DESCRIBED = (
    "default",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "multipleOf",
    "minLength",
    "maxLength",
    "pattern",
    "minItems",
    "maxItems",
)
_FORMATS = {
    "date-time",
    "time",
    "date",
    "duration",
    "email",
    "hostname",
    "uri",
    "ipv4",
    "ipv6",
    "uuid",
}
_SPEND_CAP = "enforced_spend_limit_reached"
_QUESTION_TAG = re.compile(r"</?\s*question\s*>", re.IGNORECASE)
# The SDK adds this variable's headers to every request, even over the key's header.
_CUSTOM_HEADERS = "ANTHROPIC_CUSTOM_HEADERS"
_SDK_LOGGERS = ("anthropic", "httpx2")


def strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """A copy of ``schema`` that strict tool use accepts, at every level including ``$defs``.

    Unsupported keywords are removed (limits and defaults move into the description), every
    object gets ``additionalProperties: false``, and an optional ``X or null`` property
    becomes ``X``: leaving it out already means null, and strict schemas allow few unions.
    Strict tool use also allows few optional parameters per request (24 across all tools,
    each tool with its own copy of ``$defs``), so a property with a default, or one that
    stays ``$ref or null``, is required: the model sends the default, or null for "not given".
    """
    clean: dict[str, Any] = {}
    notes = [
        f"{key} {json.dumps(schema[key])}" for key in _DESCRIBED if schema.get(key) is not None
    ]
    required = set(schema.get("required", []))
    for key, value in schema.items():
        if key == "properties":
            clean[key] = {
                name: strict_schema(sub if name in required else _without_null(sub))
                for name, sub in value.items()
            }
        elif key == "$defs":
            clean[key] = {name: strict_schema(sub) for name, sub in value.items()}
        elif key in ("anyOf", "allOf", "oneOf"):
            # oneOf is not accepted; anyOf is looser and the server validates again.
            clean["anyOf" if key == "oneOf" else key] = [strict_schema(sub) for sub in value]
        elif key == "items":
            clean[key] = strict_schema(value)
        elif key == "format" and value in _FORMATS:
            clean[key] = value
        elif key == "format":
            notes.append(f"format {json.dumps(value)}")
        elif key in _KEPT:
            clean[key] = copy.deepcopy(value)
    if notes:
        _describe(clean, f"({'; '.join(notes)})")
    if "properties" in clean:
        sent = []
        for name, sub in clean["properties"].items():
            if name in required:
                continue
            if {"type": "null"} in sub.get("anyOf", []):
                _describe(sub, "(null when not given)")
                sent.append(name)
            elif schema["properties"][name].get("default") is not None:
                sent.append(name)
        if sent:
            clean["required"] = [*clean.get("required", []), *sent]
    if clean.get("type") == "object" or "properties" in clean:
        clean["additionalProperties"] = False
    return clean


def _describe(schema: dict[str, Any], note: str) -> None:
    schema["description"] = f"{schema['description']} {note}" if "description" in schema else note


def _without_null(schema: dict[str, Any]) -> dict[str, Any]:
    options = schema.get("anyOf")
    if not isinstance(options, list) or len(options) != 2 or {"type": "null"} not in options:
        return schema
    (other,) = [option for option in options if option != {"type": "null"}]
    if "$ref" in other:
        return schema
    rest = {key: value for key, value in schema.items() if key != "anyOf"}
    return {**other, **rest}


def _language_property() -> dict[str, Any]:
    return {"type": "string", "enum": list(LANGUAGES), "description": instructions.ANSWER_LANGUAGE}


def metric_tool(spec: ToolSpec) -> dict[str, Any]:
    """One catalog metric as a strict tool, with the required ``answer_language`` added."""
    parameters = spec.parameters
    if spec.name == "operating_change":
        # Requiring one nullable date keeps this catalog within the provider-wide optional
        # parameter limit. The HTTP query still allows omission as well as explicit null.
        parameters = copy.deepcopy(parameters)
        period = parameters["$defs"]["Period"]
        period["required"] = [*period.get("required", []), "end_date"]
        _describe(period["properties"]["end_date"], "(null when not given)")
    schema = strict_schema(parameters)
    schema["type"] = "object"
    schema["properties"] = {**schema.get("properties", {}), "answer_language": _language_property()}
    schema["required"] = [*schema.get("required", []), "answer_language"]
    schema["additionalProperties"] = False
    return {
        "name": spec.name,
        "description": spec.description,
        "input_schema": schema,
        "strict": True,
    }


def not_supported_tool() -> dict[str, Any]:
    reason = {
        "type": "string",
        "enum": list(NOT_SUPPORTED_REASONS),
        "description": instructions.NOT_SUPPORTED_REASON,
    }
    missing = {
        "type": "string",
        "enum": list(MISSING_DATA),
        "description": instructions.NOT_SUPPORTED_MISSING,
    }
    schema = {
        "type": "object",
        "properties": {
            "reason": reason,
            "missing": missing,
            "answer_language": _language_property(),
        },
        "required": ["reason", "answer_language"],
        "additionalProperties": False,
    }
    return {
        "name": NOT_SUPPORTED_TOOL,
        "description": instructions.NOT_SUPPORTED,
        "input_schema": schema,
        "strict": True,
    }


def write_answer_tool() -> dict[str, Any]:
    schema = {
        "type": "object",
        "properties": {"text": {"type": "string", "description": instructions.ANSWER_TEXT}},
        "required": ["text"],
        "additionalProperties": False,
    }
    return {
        "name": WRITE_ANSWER_TOOL,
        "description": instructions.WRITE_ANSWER,
        "input_schema": schema,
        "strict": True,
    }


def unavailable_reason(error: Exception) -> UnavailableReason:
    """The reason shown for a failed call (ADR-0004 Rule 2). Nothing is retried."""
    import anthropic

    if isinstance(error, anthropic.APITimeoutError):
        return "timeout"
    if isinstance(error, anthropic.APIConnectionError):
        return "no_connection"
    if isinstance(error, anthropic.RateLimitError):
        return "budget" if getattr(error, "error_code", None) == _SPEND_CAP else "rate_limited"
    if isinstance(error, anthropic.APIStatusError):
        if error.status_code == 402 or getattr(error, "type", None) == "billing_error":
            return "budget"
        if error.status_code == 529 or getattr(error, "type", None) == "overloaded_error":
            return "rate_limited"
    return "service_error"


def _missing(reason: str, arguments: dict[str, Any]) -> MissingData | None:
    """The data a ``not_in_catalog`` question needs: a known kind, else ``other``.

    Only an enum value is kept, never the model's text; other reasons carry no kind.
    """
    if reason != "not_in_catalog":
        return None
    missing = arguments.get("missing")
    return missing if missing in MISSING_DATA else "other"


def _framed(question: str) -> str:
    return instructions.QUESTION.format(question=_QUESTION_TAG.sub("", question))


def _placeholder(name: str) -> str:
    return name if name.startswith("{{") else f"{{{{{name}}}}}"


def _usage(response: Any) -> Usage:
    usage = getattr(response, "usage", None)
    return Usage(
        int(getattr(usage, "input_tokens", 0) or 0), int(getattr(usage, "output_tokens", 0) or 0)
    )


def _unusable(response: Any, usage: Usage, reason: UnavailableReason) -> ModelUnavailable:
    """Log the stop reason, refusal category and request id only; never the reply's text."""
    details = getattr(response, "stop_details", None)
    logger.warning(
        "AI model reply unusable: stop %s, category %s (request id %s)",
        getattr(response, "stop_reason", None),
        getattr(details, "category", None),
        getattr(response, "_request_id", None),
    )
    return ModelUnavailable(reason, usage)


def _tool_call(response: Any) -> tuple[Any, Usage]:
    """The reply's first tool call; a refusal, a cut-off or a reply without one is unavailable."""
    usage = _usage(response)
    stop = getattr(response, "stop_reason", None)
    blocks = getattr(response, "content", None) or []
    call = next((block for block in blocks if getattr(block, "type", None) == "tool_use"), None)
    if stop == "refusal":
        raise _unusable(response, usage, "refused")
    if stop == "max_tokens" or call is None or not isinstance(getattr(call, "input", None), dict):
        raise _unusable(response, usage, "service_error")
    return call, usage


def _quiet_sdk_logs() -> None:
    """At DEBUG the SDK logs whole request bodies (question and facts): keep it at INFO.

    Run after ``import anthropic``: the import turns DEBUG on when ``ANTHROPIC_LOG=debug``.
    """
    for name in _SDK_LOGGERS:
        sdk_logger = logging.getLogger(name)
        if sdk_logger.getEffectiveLevel() < logging.INFO:
            sdk_logger.setLevel(logging.INFO)


def phase_limits(timeout: float) -> Any:
    """Network limits for one call whose phases add up to ``timeout`` seconds.

    httpx applies a single number to each phase separately, so one call could take several
    times ``timeout``. Connect is counted twice (TCP, then TLS); the read, which waits for
    the whole reply, gets what is left.
    """
    import anthropic

    connect = min(3.0, timeout * 0.15)
    write = pool = min(1.0, timeout * 0.05)
    read = timeout - 2 * connect - write - pool
    return anthropic.Timeout(read, connect=connect, write=write, pool=pool)


def _real_client(settings: AiSettings) -> Any:
    """The SDK client, or None when the environment could change what every request sends.

    The key and the host are passed explicitly, so neither comes from a developer's
    environment (another login, or ANTHROPIC_BASE_URL). Headers from ANTHROPIC_CUSTOM_HEADERS
    would be added to every request, even over the key's header, and cannot be removed, so
    with that variable set no client is built. The log names the variable, never its value.
    """
    if _CUSTOM_HEADERS in os.environ:
        logger.warning("AI client not built: %s is set in the backend environment", _CUSTOM_HEADERS)
        return None
    import anthropic

    return anthropic.Anthropic(
        api_key=settings.api_key,
        base_url=API_BASE_URL,
        max_retries=0,
        timeout=TIMEOUT_SECONDS,
        open_telemetry=False,  # trace spans could carry the question and the facts
    )


class AnthropicModel:
    """``LanguageModel`` on the Claude API. Pass ``client`` in tests; it is never the network.

    Without a ready setting (``AI_ENABLED`` and a key), or with ANTHROPIC_CUSTOM_HEADERS set,
    no client is built, so the SDK can never fall back to another login or send another
    header, and every call is unavailable with reason ``disabled``.
    """

    def __init__(self, settings: AiSettings, client: Any | None = None) -> None:
        if client is None and settings.ready:
            client = _real_client(settings)
        elif client is not None:
            client = client.with_options(max_retries=0)  # no retries, even on a passed-in client
        _quiet_sdk_logs()
        self._client = client

    def choose(self, question: str, tools: list[ToolSpec], context: str, timeout: float) -> Choice:
        response = self._create(
            timeout,
            system=instructions.CHOOSE,
            tools=[*map(metric_tool, tools), not_supported_tool()],
            tool_choice={"type": "any", "disable_parallel_tool_use": True},
            messages=[{"role": "user", "content": f"{context}\n\n{_framed(question)}"}],
        )
        call, usage = _tool_call(response)
        arguments = dict(call.input)
        language = arguments.pop("answer_language", None)
        if language not in LANGUAGES:
            raise _unusable(response, usage, "service_error")
        if call.name == NOT_SUPPORTED_TOOL:
            reason = arguments.get("reason")
            if reason not in NOT_SUPPORTED_REASONS:
                raise _unusable(response, usage, "service_error")
            return Choice(None, {}, language, reason, usage, _missing(reason, arguments))
        if call.name not in {tool.name for tool in tools}:
            raise _unusable(response, usage, "service_error")
        return Choice(call.name, arguments, language, usage=usage)

    def word(
        self, question: str, language: Language, facts: str, placeholders: list[str], timeout: float
    ) -> Wording:
        allowed = ", ".join(map(_placeholder, placeholders))
        content = (
            f"Answer language: {language} ({LANGUAGE_NAMES.get(language, language)})\n"
            f"Placeholders you may use: {allowed}\n"
            f"Facts (JSON):\n{facts}\n\n{_framed(question)}"
        )
        response = self._create(
            timeout,
            system=instructions.WORD,
            tools=[write_answer_tool()],
            tool_choice={"type": "tool", "name": WRITE_ANSWER_TOOL},
            messages=[{"role": "user", "content": content}],
        )
        call, usage = _tool_call(response)
        text = call.input.get("text")
        if call.name != WRITE_ANSWER_TOOL or not isinstance(text, str):
            raise _unusable(response, usage, "service_error")
        return Wording(text, usage)

    def _create(self, timeout: float, **request: Any) -> Any:
        if self._client is None:
            raise ModelUnavailable("disabled")
        if timeout <= 0:
            raise ModelUnavailable("timeout")
        try:
            # The client is not copied per call: a copy would read the environment again.
            return self._client.messages.create(
                model=MODEL_ID,
                max_tokens=MAX_OUTPUT_TOKENS,
                output_config={"effort": EFFORT},
                timeout=phase_limits(timeout),
                **request,
            )
        except Exception as error:
            reason = unavailable_reason(error)
            request_id = getattr(error, "request_id", None)
            logger.warning(
                "AI model call failed: %s (request id %s)", type(error).__name__, request_id
            )
            raise ModelUnavailable(reason) from None
