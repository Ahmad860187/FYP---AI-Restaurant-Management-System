"""Owner questions through the ask route with a fake model (SCRUM-65 part 2, ADR-0004).

Real PostgreSQL and the Friday 13 Nov 2026 data of tests/test_insights.py. The fake model
records every argument it receives; no test builds the real client or calls the network.
"""

import json
import re
import subprocess
import sys
import threading
from datetime import date, timedelta
from decimal import Decimal
from typing import get_args
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.ai import ask as ask_module
from app.ai import instructions
from app.ai.config import MAX_CONCURRENT_QUESTIONS, TIMEOUT_SECONDS
from app.ai.model import Choice, ModelUnavailable, Usage, Wording
from app.ai.usage import cost
from app.ai.wording import future_period_answer, not_supported_answer, redact, unavailable_answer
from app.insights.metrics import METRICS
from app.insights.periods import preset_dates, show
from app.main import app
from app.models import (
    AiQuestion,
    MenuItem,
    MenuItemUnavailability,
    Order,
    OrderItem,
    Restaurant,
    StaffAudit,
    StaffUser,
)
from app.routers import ask as ask_router
from app.schemas.ask import ModelNotSupportedReason
from app.schemas.insights import WEEKDAYS
from scripts.seed import RESTAURANT_ID, run, seed_id
from tests.conftest import BACKEND_DIR
from tests.test_insights import FRIDAY, OTHER_ID
from tests.test_insights import friday as friday
from tests.test_staff_access import BASE, enroll, login
from tests.test_staff_access import staff_api as staff_api

ASK = BASE + "/insights/ask"
OTHER_ASK = f"/api/v1/restaurants/{OTHER_ID}/insights/ask"
AI_ENV = {
    "AI_ENABLED": "true",
    "AI_MODEL_API_KEY": "test-key-not-real",
    "AI_SERVER_BUDGET_USD": "15.00",
    "AI_DAILY_QUESTIONS": "50",
}
QUESTION = "What were net sales on Friday?"
WORDED = "On {{period}} net sales were {{r1.net_sales}} from {{r1.orders}} orders."
FIXED = "Fri 13 Nov 2026: 2 orders, net sales 22.25 USD, average order 11.13 USD."
CHOOSE_USAGE, WORD_USAGE = Usage(3000, 200), Usage(4000, 300)


class FakeModel:
    """A ``LanguageModel`` that records its arguments and replies (or raises) as scripted."""

    def __init__(self) -> None:
        self.choice: Choice | Exception = Choice(
            "sales_summary", {"period": FRIDAY}, "en", usage=CHOOSE_USAGE
        )
        self.wording: Wording | Exception = Wording(WORDED, WORD_USAGE)
        self.choices: list[Choice | Exception] = []  # used first, one per choose call
        self.built: list = []
        self.calls: list[tuple[str, dict]] = []

    def build(self, settings):
        self.built.append(settings)
        return self

    def choose(self, question, tools, context, timeout):
        arguments = {"question": question, "tools": tools, "context": context, "timeout": timeout}
        self.calls.append(("choose", arguments))
        return self._reply(self.choices.pop(0) if self.choices else self.choice)

    def word(self, question, language, facts, placeholders, timeout):
        arguments = {
            "question": question,
            "language": language,
            "facts": facts,
            "placeholders": placeholders,
            "timeout": timeout,
        }
        self.calls.append(("word", arguments))
        return self._reply(self.wording)

    @property
    def names(self) -> list[str]:
        return [name for name, _ in self.calls]

    @staticmethod
    def _reply(reply):
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def ai(friday, monkeypatch):
    """The Friday data, signed in as the owner, AI switched on with a dummy key and a fake."""
    for name, value in AI_ENV.items():
        monkeypatch.setenv(name, value)
    fake = FakeModel()
    # staff_api clears every override when the test ends.
    app.dependency_overrides[ask_router.get_language_model] = lambda: fake.build
    client, engine, orders = friday
    yield client, engine, orders, fake
    # The Friday data is committed; later test files (test_availability) expect the plain seed.
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE restaurants, staff_users, staff_login_limits CASCADE"))
    run(engine)


def post(client, question=QUESTION, url=ASK):
    response = client.post(url, json={"question": question})
    assert response.status_code == 200, response.text
    return response.json()


def recorded(engine) -> list[tuple]:
    with Session(engine) as session:
        rows = session.scalars(select(AiQuestion).order_by(AiQuestion.id))
        return [
            (row.outcome, row.metric, row.model_calls, row.input_tokens, row.output_tokens)
            for row in rows
        ]


def server_answer(status, text, language="en", **extra):
    """An answer worded by the server without a metric result."""
    return {
        "status": status,
        "text": text,
        "worded_by": "server",
        "language": language,
        "unavailable_reason": None,
        "not_supported_reason": None,
        "missing": None,
        "basis": None,
        "result": None,
    } | extra


def branch(engine) -> str:
    with Session(engine) as session:
        return session.scalar(select(Restaurant.name).where(Restaurant.id == RESTAURANT_ID))


def test_model_words_the_answer_and_the_server_fills_every_figure(ai):
    client, engine, orders, fake = ai
    answer = post(client)

    assert (answer["status"], answer["worded_by"], answer["language"]) == (
        "answered",
        "model",
        "en",
    )
    assert answer["text"] == "On Fri 13 Nov 2026 net sales were 22.25 USD from 2 orders."
    result = answer["result"]
    assert result["interpretation"]["restaurant_id"] == str(RESTAURANT_ID)
    assert result["interpretation"]["period"]["start_date"] == "2026-11-13"
    assert sorted(result["evidence"]["record_ids"]) == sorted([orders["dinner"], orders["late"]])
    assert answer["basis"] == (
        f"Based on {branch(engine)}, {result['interpretation']['period']['description']}; "
        "filters: channel all."
    )
    assert "Fri 13 Nov 2026" in answer["basis"] and "Asia/Beirut" in answer["basis"]

    assert fake.names == ["choose", "word"]
    (_, choose), (_, word) = fake.calls
    today = date.fromisoformat(client.get(BASE + "/insights/metrics").json()["today"])
    weekday = WEEKDAYS[today.weekday()].title()
    assert choose["context"] == (
        f"Today's business date: {today.isoformat()} ({weekday}). "
        "Timezone: Asia/Beirut. Currency: USD. "
        f"Period presets on this date: {preset_dates(today)}."
    )
    assert f"last_7_days {(today - timedelta(days=7)).isoformat()} to " in choose["context"]
    assert [tool.name for tool in choose["tools"]] == list(METRICS)
    assert all("restaurant_id" not in tool.parameters["properties"] for tool in choose["tools"])
    assert 0 < word["timeout"] <= choose["timeout"] <= TIMEOUT_SECONDS
    assert word["language"] == "en"
    assert {"period", "r1.label", "r1.net_sales", "r1.orders"} <= set(word["placeholders"])
    assert json.loads(word["facts"])["rows"][0]["label_text"] == "USD"

    assert recorded(engine) == [("answered", "sales_summary", 2, 7000, 500)]
    with Session(engine) as session:
        row = session.scalar(select(AiQuestion))
        assert row.cost_usd == cost(Usage(7000, 500)) == Decimal("0.000950")
        assert row.business_date == today
        audit = session.scalar(select(StaffAudit).where(StaffAudit.target == "ask"))
        owner = session.scalar(select(StaffUser.id).where(StaffUser.login == "test.owner"))
        assert (audit.action, audit.outcome, audit.restaurant_id, audit.actor_id) == (
            "reports.read",
            "allowed",
            RESTAURANT_ID,
            owner,
        )


def test_arabic_answers_get_arabic_dates_and_the_same_server_figures(ai):
    client, _, _, fake = ai
    fake.choice = Choice("sales_summary", {"period": FRIDAY}, "ar")
    fake.wording = Wording("صافي المبيعات {{period}} كان {{r1.net_sales}}.")
    answer = post(client, "قديش كانت المبيعات يوم الجمعة؟")

    assert (answer["status"], answer["worded_by"], answer["language"]) == (
        "answered",
        "model",
        "ar",
    )
    assert answer["text"] == "صافي المبيعات يوم الجمعة 2026-11-13 كان 22.25 USD."
    assert fake.calls[1][1]["language"] == "ar"


def test_the_limit_the_server_set_is_filled_from_its_placeholder(ai):
    client, _, _, fake = ai
    fake.choice = Choice("top_dishes", {"period": FRIDAY, "limit": 3}, "en")
    fake.wording = Wording(
        "Your top {{filter.limit}} dishes on {{period}} start with {{r1.label}} "
        "({{r1.quantity_sold}} sold)."
    )
    answer = post(client, "What were my top 3 dishes on Friday?")

    assert answer["worded_by"] == "model"
    assert answer["text"] == (
        "Your top 3 dishes on Fri 13 Nov 2026 start with Hummus & warm pita (3 sold)."
    )
    assert "limit 3" in answer["basis"]
    assert "filter.limit" in fake.calls[1][1]["placeholders"]


def test_a_bare_limit_number_is_never_shown_as_a_figure(ai):
    """'5' equals the default limit, but here it would stand for a quantity the server
    computed as 3: the server's fixed sentence is shown instead.
    """
    client, _, _, fake = ai
    fake.choice = Choice("top_dishes", {"period": FRIDAY}, "en")
    fake.wording = Wording("On {{period}}, {{r1.label}} sold 5 portions.")
    answer = post(client, "What was my best dish on Friday?")

    assert answer["worded_by"] == "server"
    assert "sold 5 portions" not in answer["text"]


@pytest.mark.parametrize(
    ("question", "text"),
    [
        ("Why did sales fall to 500 on Friday?", "Net sales fell to 500 on {{period}}."),
        ("Why did sales fall to 500 on Friday?", "On {{period}} sales were 500, {{r1.net_sales}}."),
        ("ليش نزلت المبيعات لـ ٥٠٠ يوم الجمعة؟", "نزلت المبيعات إلى ٥٠٠ {{period}}."),
        ("ليش نزلت المبيعات لـ 500 يوم الجمعة؟", "نزلت المبيعات إلى ٥٠٠ {{period}}."),
        ("Sales on 2026-11-13?", "On 2026-11-13 net sales were {{r1.net_sales}}."),
    ],
    ids=["echo", "echo-beside-figure", "arabic-indic", "arabic-indic-from-ascii", "date"],
)
def test_a_number_from_the_question_is_never_shown_as_a_figure(ai, question, text):
    """ADR-0004: every figure comes from the server, so the owner's own number is no source."""
    client, _, _, fake = ai
    fake.wording = Wording(text)
    answer = post(client, question)

    assert (answer["worded_by"], answer["text"]) == ("server", FIXED)
    assert answer["basis"].startswith("Based on ")


@pytest.mark.parametrize(
    "text",
    [
        "Net sales were {{r1.net_sales}}, about 22 dollars.",
        "Net sales were {{r1.net_sales}} from ٢ orders.",
        "Net sales were {{r1.net_sales}} from ۲ orders.",
        "Net sales were {{r1.tips}}.",
        "The other branch made {{r2.net_sales}}.",
        "",
        "{{r1.net_sales}} " * 100,
        "Net sales were {{r1.net_sales}} from {{r1.orders}}{{r1.orders}} orders.",
        "Net sales were {{r1.net_sales}} from {{r1.orders}}​{{r1.orders}} orders.",
    ],
    ids=[
        "digit",
        "arabic-indic",
        "extended-arabic-indic",
        "unknown",
        "no-row",
        "empty",
        "long",
        "joined",
        "zero-width",
    ],
)
def test_a_rejected_wording_falls_back_to_the_server_sentence(ai, text):
    client, engine, _, fake = ai
    fake.wording = Wording(text, WORD_USAGE)
    answer = post(client)

    assert (answer["status"], answer["worded_by"], answer["text"]) == ("answered", "server", FIXED)
    assert answer["result"]["rows"][0]["label"] == "USD"
    assert answer["basis"].startswith(f"Based on {branch(engine)}, ")
    assert recorded(engine) == [("answered", "sales_summary", 2, 7000, 500)]


@pytest.mark.parametrize(
    ("wording", "worded_by", "text"),
    [
        (
            "بعنا 3 طلبات بقيمة {{r1.net_sales}}",
            "server",
            "يوم الجمعة 2026-11-13: عدد الطلبات 2، صافي المبيعات 22.25 USD، "
            "متوسط قيمة الطلب 11.13 USD.",
        ),
        (
            "بعنا بقيمة {{r1.net_sales}} {{period}}.",
            "model",
            "بعنا بقيمة 22.25 USD يوم الجمعة 2026-11-13.",
        ),
    ],
    ids=["letter-digit-as-count", "placeholders-only"],
)
def test_arabizi_letter_digits_are_never_numbers_the_owner_gave(ai, wording, worded_by, text):
    """The 3 of "ba3na" is a letter: a reply saying "3 orders" gets the server's sentence."""
    client, _, _, fake = ai
    fake.choice = Choice("sales_summary", {"period": FRIDAY}, "ar")
    fake.wording = Wording(wording)
    answer = post(client, "2addeh ba3na jem3a?")

    assert (answer["status"], answer["worded_by"], answer["language"]) == (
        "answered",
        worded_by,
        "ar",
    )
    assert answer["text"] == text


@pytest.mark.parametrize("reason", get_args(ModelNotSupportedReason))
def test_a_question_the_model_declines_gets_the_reason(ai, reason):
    client, engine, _, fake = ai
    fake.choice = Choice(None, {}, "ar", reason, Usage(900, 40))
    answer = post(client, "شو رقم تلفون الشيف؟")

    # Without a kind, not_in_catalog still says what is missing: "other", the general sentence.
    missing = {"kind": "other", "recorded": False} if reason == "not_in_catalog" else None
    assert answer == server_answer(
        "not_supported",
        not_supported_answer(reason, "ar"),
        language="ar",
        not_supported_reason=reason,
        missing=missing,
    )
    assert fake.names == ["choose"]
    assert recorded(engine) == [("not_supported", None, 1, 900, 40)]


@pytest.mark.parametrize(
    ("kind", "is_recorded", "language", "question"),
    [
        ("guest_feedback", False, "en", "How many complaints did we get last week?"),
        ("food_cost", True, "en", "What was our food cost percentage on Friday?"),
        ("reservations", False, "ar", "كم حجزًا كان عندنا يوم الجمعة؟"),
        ("kitchen_times", True, "fr", "Combien de temps pour préparer un plat vendredi?"),
    ],
)
def test_a_question_the_data_cannot_answer_names_what_is_missing(
    ai, kind, is_recorded, language, question
):
    """SCRUM-66 AC3: no number, and the answer says which data is missing."""
    client, engine, _, fake = ai
    fake.choice = Choice(None, {}, language, "not_in_catalog", Usage(900, 40), kind)
    answer = post(client, question)

    assert answer == server_answer(
        "not_supported",
        not_supported_answer("not_in_catalog", language, kind),
        language=language,
        not_supported_reason="not_in_catalog",
        missing={"kind": kind, "recorded": is_recorded},
    )
    assert answer["text"] != not_supported_answer("not_in_catalog", language)
    assert not re.search(r"\d", answer["text"])
    assert fake.names == ["choose"]
    assert recorded(engine) == [("not_supported", None, 1, 900, 40)]


def test_a_missing_kind_is_dropped_for_other_reasons(ai):
    client, engine, _, fake = ai
    fake.choice = Choice(None, {}, "en", "personal_data", Usage(900, 40), "labour")
    answer = post(client, "How many hours did our chef work this week?")

    assert answer == server_answer(
        "not_supported",
        not_supported_answer("personal_data", "en"),
        not_supported_reason="personal_data",
    )
    assert recorded(engine) == [("not_supported", None, 1, 900, 40)]


@pytest.mark.parametrize(
    ("metric", "arguments", "reason"),
    [
        ("sales_summary", {"period": FRIDAY, "restaurant_id": str(OTHER_ID)}, "other_restaurant"),
        ("sales_summary", {"period": FRIDAY, "branch": "Hamra"}, "other_restaurant"),
        ("sales_summary", {"period": {"weekday": "jem3a"}}, "not_understood"),
        ("sales_breakdown", {"period": FRIDAY}, "not_understood"),
        ("run_sql", {"sql": "SELECT * FROM orders"}, "not_understood"),
        ("x" * 60, {}, "not_understood"),
    ],
    ids=[
        "restaurant-argument",
        "branch-argument",
        "bad-weekday",
        "missing-by",
        "unknown-metric",
        "long-name",
    ],
)
def test_arguments_the_catalog_rejects_are_not_supported(ai, metric, arguments, reason):
    """Never this restaurant's figures for another branch, never 'outside the data'."""
    client, engine, _, fake = ai
    fake.choice = Choice(metric, arguments, "en")
    answer = post(client, "How much did Other Restaurant sell on Friday?")

    assert answer == server_answer(
        "not_supported", not_supported_answer(reason, "en"), not_supported_reason=reason
    )
    assert "700" not in json.dumps(answer)
    # Another restaurant is never asked again; a choice the catalog rejects is, once.
    calls = 1 if reason == "other_restaurant" else 2
    assert fake.names == ["choose"] * calls
    assert recorded(engine) == [("not_supported", None, calls, 0, 0)]
    if calls == 2:
        assert fake.calls[1][1]["context"].endswith(instructions.RETRY)
        assert instructions.RETRY not in fake.calls[0][1]["context"]


def test_a_rejected_choice_is_asked_again_once_and_then_answered(ai):
    """The model's half period ("end_date" alone) gets one more try with a fixed note."""
    client, engine, _, fake = ai
    fake.choices = [Choice("sales_summary", {"period": {"end_date": "2026-11-13"}}, "en")]
    answer = post(client)

    assert answer["status"] == "answered" and answer["worded_by"] == "model"
    assert fake.names == ["choose", "choose", "word"]
    retry = fake.calls[1][1]
    assert retry["context"] == fake.calls[0][1]["context"] + "\n\n" + instructions.RETRY
    assert "end_date" not in retry["question"]  # the question is the owner's, unchanged
    assert 0 < retry["timeout"] <= fake.calls[0][1]["timeout"]
    assert recorded(engine)[0][:3] == ("answered", "sales_summary", 3)


def test_a_failed_retry_is_not_understood_never_unavailable(ai):
    client, engine, _, fake = ai
    fake.choices = [
        Choice("sales_summary", {"period": {"end_date": "2026-11-13"}}, "en"),
        ModelUnavailable("timeout"),
    ]
    answer = post(client)

    assert answer == server_answer(
        "not_supported",
        not_supported_answer("not_understood", "en"),
        not_supported_reason="not_understood",
    )
    assert fake.names == ["choose", "choose"]
    assert recorded(engine)[0][:3] == ("not_supported", None, 2)


def test_the_restaurant_always_comes_from_the_session(ai):
    client, _, orders, fake = ai
    login(client, "other.owner")
    theirs = post(client, url=OTHER_ASK)

    assert theirs["result"]["interpretation"]["restaurant_id"] == str(OTHER_ID)
    assert theirs["result"]["evidence"]["record_ids"] == orders["other"]["order"]
    assert "700.00 USD" in theirs["text"]
    response = client.post(ASK, json={"question": QUESTION})
    assert (response.status_code, response.json()["code"]) == (404, "not_found")
    assert fake.names == ["choose", "word"]


@pytest.mark.parametrize(
    "reason",
    ["timeout", "no_connection", "rate_limited", "refused", "service_error", "budget", "disabled"],
)
def test_model_unavailable_on_the_first_call(ai, reason):
    client, engine, _, fake = ai
    fake.choice = ModelUnavailable(reason, Usage(500, 20))
    answer = post(client, "كم كانت المبيعات يوم الجمعة؟")

    assert answer == server_answer(
        "unavailable",
        unavailable_answer(reason, "ar"),
        language="ar",
        unavailable_reason=reason,
    )
    assert fake.names == ["choose"]
    assert recorded(engine) == [("unavailable", None, 1, 500, 20)]


def test_model_unavailable_on_the_second_call_keeps_the_server_answer(ai):
    client, engine, _, fake = ai
    fake.wording = ModelUnavailable("timeout", Usage(100, 0))
    answer = post(client)

    assert (answer["status"], answer["worded_by"], answer["text"]) == ("answered", "server", FIXED)
    assert answer["result"]["status"] == "ok"
    assert recorded(engine) == [("answered", "sales_summary", 2, 3100, 200)]


def test_no_second_call_once_the_time_is_up(ai, monkeypatch):
    client, engine, _, fake = ai
    now = [1000.0]
    monkeypatch.setattr(ask_module, "monotonic", lambda: now[0])
    choose = fake.choose

    def slow_choose(**arguments):
        now[0] += TIMEOUT_SECONDS + 1
        return choose(**arguments)

    fake.choose = slow_choose
    answer = post(client)

    assert (answer["worded_by"], answer["text"]) == ("server", FIXED)
    assert fake.names == ["choose"]
    assert fake.calls[0][1]["timeout"] == TIMEOUT_SECONDS
    assert recorded(engine) == [("answered", "sales_summary", 1, 3000, 200)]


def test_a_period_in_the_future_gets_a_fixed_sentence(ai):
    client, engine, _, fake = ai
    fake.choice = Choice("sales_summary", {"period": {"start_date": "2099-01-01"}}, "en")
    answer = post(client, "What will sales be next year?")

    today = date.fromisoformat(client.get(BASE + "/insights/metrics").json()["today"])
    assert answer == server_answer(
        "answered",
        future_period_answer("en"),
        basis=f"Asked about Thu 1 Jan 2099 for {branch(engine)}; today's business date is "
        f"{show(today)}; no filters.",
    )
    assert fake.names == ["choose"]
    assert recorded(engine) == [("answered", "sales_summary", 1, 0, 0)]


def test_an_unexplained_change_keeps_the_servers_no_cause_sentence(ai):
    """SCRUM-143 AC3 through the ask flow: Friday (22.25 USD) against Thursday (9.00 USD, one
    order) has too few orders to point at a cause, so only the totals are given and the model
    never words the answer: a valid placeholder beside an invented cause would pass ``check``.
    """
    client, engine, orders, fake = ai
    fake.choice = Choice("sales_change", {"period": FRIDAY}, "en")
    no_cause = (
        "Fri 13 Nov 2026 compared with Thu 12 Nov 2026: net sales went from 9.00 USD to "
        "22.25 USD (+13.25 USD, +147.22%); the data does not show a single cause for the "
        "change."
    )
    for wording in (
        "Sales changed by {{r1.change}} because rain kept customers away.",
        "On {{period}} net sales changed by {{r1.change}}; the data does not show a cause.",
    ):
        fake.calls.clear()
        fake.wording = Wording(wording)
        answer = post(client, "Why were sales different on Friday than the day before?")
        assert (answer["status"], answer["worded_by"], answer["text"]) == (
            "answered",
            "server",
            no_cause,
        )
        assert "rain" not in answer["text"]
        assert fake.names == ["choose"]  # the wording call is never made

    result = answer["result"]
    assert [row["key"] for row in result["rows"]] == ["total:USD"]
    filters = result["interpretation"]["filters"]
    assert (filters["compared_with"], filters["explained"]) == ("2026-11-12..2026-11-12", "no")
    assert sorted(result["evidence"]["record_ids"]) == sorted(
        [orders["thursday"], orders["dinner"], orders["late"]]
    )
    assert "same number of business days just before" in answer["basis"]
    assert recorded(engine)[-1][:3] == ("answered", "sales_change", 1)


def test_an_explained_change_is_worded_by_the_model_without_any_ids(ai):
    """With a cause found (takeaway orders lost), the model words the answer from the rows,
    and no order, dish or restaurant id reaches it (review of #61)."""
    from tests.test_sales_change import BODY, SCENARIOS, plant

    client, engine, _, fake = ai
    placed = plant(engine, SCENARIOS[0])
    arguments = {key: BODY[key] for key in ("period", "compare_to", "limit")}
    fake.choice = Choice("sales_change", arguments, "en")
    fake.wording = Wording(
        "Net sales changed by {{r1.change}}; {{r2.label}} explains "
        "{{r2.share_of_change_percent}}% of it."
    )
    answer = post(client, "Why did sales fall on Tuesday?")

    assert (answer["status"], answer["worded_by"]) == ("answered", "model")
    assert answer["text"].startswith("Net sales changed by -")
    assert "Takeaway explains" in answer["text"]
    assert answer["result"]["interpretation"]["filters"]["explained"] == "yes"
    assert fake.names == ["choose", "word"]
    sent = json.dumps(fake.calls, default=repr, ensure_ascii=False)
    menu = [str(seed_id(f"menu:{key}")) for key in ("hummus", "chicken", "fries", "lemonade")]
    private = [*map(str, placed), *menu, str(RESTAURANT_ID), RESTAURANT_ID.hex]
    assert [value for value in private if value in sent] == []


def test_a_bad_comparison_period_is_answered_not_raised(ai):
    client, engine, _, fake = ai
    fake.choice = Choice(
        "sales_change", {"period": FRIDAY, "compare_to": {"start_date": "2099-01-01"}}, "en"
    )
    future = post(client, "Why are sales lower than next year?")
    assert (future["text"], future["worded_by"]) == (future_period_answer("en"), "server")
    assert future["basis"].startswith(f"Asked about Thu 1 Jan 2099 for {branch(engine)};")

    fake.choice = Choice("sales_change", {"period": FRIDAY, "compare_to": FRIDAY}, "en")
    overlap = post(client, "Why did Friday change compared to Friday?")
    assert (overlap["status"], overlap["not_supported_reason"]) == (
        "not_supported",
        "not_understood",
    )
    assert fake.names.count("word") == 0


@pytest.mark.parametrize(
    ("wording", "worded_by", "expected_text"),
    [
        (
            Wording("Ventes nettes {{period}} : {{r1.net_sales}}."),
            "model",
            "Ventes nettes vendredi 13 novembre 2026 : 22.25 USD.",
        ),
        (
            Wording("Ventes nettes {{period}} : 500 USD."),
            "server",
            "vendredi 13 novembre 2026 : 2 commandes, ventes nettes de 22.25 USD, "
            "panier moyen de 11.13 USD.",
        ),
        (
            ModelUnavailable("timeout"),
            "server",
            "vendredi 13 novembre 2026 : 2 commandes, ventes nettes de 22.25 USD, "
            "panier moyen de 11.13 USD.",
        ),
    ],
    ids=["model", "rejected-wording", "unavailable-wording"],
)
def test_french_questions_keep_the_answer_in_french(ai, wording, worded_by, expected_text):
    client, _, _, fake = ai
    fake.choice = Choice("sales_summary", {"period": FRIDAY}, "fr")
    fake.wording = wording
    answer = post(client, "Quelles étaient les ventes de vendredi ?")

    assert (answer["worded_by"], answer["language"], answer["text"]) == (
        worded_by,
        "fr",
        expected_text,
    )
    assert answer["basis"].startswith("Établissement : ")
    assert "vendredi 13 novembre 2026" in answer["basis"]


@pytest.mark.parametrize("fail_before_choice", ["disabled", "no_connection"])
def test_french_unavailable_answer_before_the_model_identifies_language(
    ai, monkeypatch, fail_before_choice
):
    client, _, _, fake = ai
    if fail_before_choice == "disabled":
        monkeypatch.setenv("AI_ENABLED", "false")
    else:
        fake.choice = ModelUnavailable(fail_before_choice)

    # An unaccented question still has distinctive French words.
    answer = post(client, "Combien de commandes avons-nous vendredi ?")

    assert (answer["status"], answer["language"], answer["unavailable_reason"]) == (
        "unavailable",
        "fr",
        fail_before_choice,
    )
    assert answer["text"].startswith("Les réponses de l’assistant")
    assert fake.names == ([] if fail_before_choice == "disabled" else ["choose"])


@pytest.mark.parametrize(
    ("date", "text", "has_result"),
    [
        ("2099-01-01", "Cette période n’a pas encore commencé.", False),
        ("2026-11-10", "Aucune commande enregistrée sur cette période.", True),
    ],
    ids=["future", "no-data"],
)
def test_french_questions_without_figures_get_a_french_fixed_sentence(ai, date, text, has_result):
    client, _, _, fake = ai
    fake.choice = Choice("sales_summary", {"period": {"start_date": date}}, "fr")

    answer = post(client, "Quelles étaient les ventes ?")

    assert (answer["status"], answer["worded_by"], answer["language"]) == (
        "answered",
        "server",
        "fr",
    )
    assert text in answer["text"]
    assert (answer["result"] is not None) == has_result
    assert fake.names == ["choose"]


def test_no_data_is_answered_by_the_server_without_a_second_call(ai):
    client, _, _, fake = ai
    fake.choice = Choice("sales_summary", {"period": {"start_date": "2026-11-10"}}, "en")
    answer = post(client, "Sales on Tuesday 10 November?")

    assert (answer["status"], answer["worded_by"]) == ("answered", "server")
    assert answer["text"] == "Tue 10 Nov 2026: No orders were placed in this period."
    assert answer["result"]["status"] == "unavailable"
    assert fake.names == ["choose"]


@pytest.mark.parametrize(
    "env",
    [
        {"AI_ENABLED": None},
        {"AI_ENABLED": "false"},
        {"AI_MODEL_API_KEY": None},
        {"AI_MODEL_API_KEY": "   "},
        {"AI_SERVER_BUDGET_USD": "fifteen"},
        {"AI_DAILY_QUESTIONS": "-1"},
    ],
    ids=["unset", "off", "no-key", "blank-key", "bad-budget", "bad-limit"],
)
def test_disabled_ai_never_builds_or_calls_the_model(ai, monkeypatch, env):
    client, engine, _, fake = ai
    for name, value in env.items():
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    answer = post(client)

    assert answer == server_answer(
        "unavailable", unavailable_answer("disabled", "en"), unavailable_reason="disabled"
    )
    assert (fake.built, fake.calls, recorded(engine)) == ([], [], [])


def test_daily_question_limit(ai, monkeypatch):
    client, engine, _, fake = ai
    monkeypatch.setenv("AI_DAILY_QUESTIONS", "1")
    assert post(client)["status"] == "answered"
    second = post(client)

    assert (second["status"], second["unavailable_reason"]) == ("unavailable", "daily_limit")
    assert second["text"] == unavailable_answer("daily_limit", "en")
    assert fake.names == ["choose", "word"]
    assert [row[0] for row in recorded(engine)] == ["answered"]


def test_too_many_questions_at_once_are_refused_without_a_slot(ai):
    client, engine, _, fake = ai
    held = 0
    try:
        while ask_module._IN_FLIGHT.acquire(blocking=False):
            held += 1
        refused = post(client)
    finally:
        for _ in range(held):
            ask_module._IN_FLIGHT.release()

    assert held == MAX_CONCURRENT_QUESTIONS
    assert refused == server_answer(
        "unavailable", unavailable_answer("rate_limited", "en"), unavailable_reason="rate_limited"
    )
    assert (fake.built, fake.calls, recorded(engine)) == ([], [], [])
    assert post(client)["status"] == "answered"  # the places come back as questions end


@pytest.mark.parametrize(
    ("budget", "answered"), [("0", 0), ("0.000950", 1)], ids=["zero", "one-question"]
)
def test_server_budget(ai, monkeypatch, budget, answered):
    client, engine, _, fake = ai
    monkeypatch.setenv("AI_SERVER_BUDGET_USD", budget)
    statuses = [post(client)["status"] for _ in range(answered)]
    refused = post(client)

    assert statuses == ["answered"] * answered
    assert (refused["status"], refused["unavailable_reason"]) == ("unavailable", "budget")
    assert len(fake.calls) == 2 * answered
    assert len(recorded(engine)) == answered


@pytest.mark.parametrize(
    ("metric", "arguments"),
    [
        ("sales_summary", {"period": FRIDAY}),
        ("sales_breakdown", {"by": "hour", "period": FRIDAY}),
        ("top_dishes", {"period": FRIDAY}),
        ("sold_out_time", {"period": FRIDAY}),
        ("sales_change", {"period": FRIDAY}),
    ],
)
def test_only_the_redacted_question_and_aggregates_reach_the_model(ai, metric, arguments):
    client, engine, _, fake = ai
    question = "Friday figures? Call +961 3 123 456 or 03-123456, or mail owner.test@example.com"
    fake.choice = Choice(metric, arguments, "en")
    fake.wording = Wording("On {{period}}: {{r1.label}}.")
    answer = post(client, question)

    # A change with no cause found keeps the server's sentence (no wording call).
    filters = answer["result"]["interpretation"]["filters"]
    no_cause = metric == "sales_change" and filters.get("explained") != "yes"
    worded_by, calls = ("server", 1) if no_cause else ("model", 2)
    assert (answer["status"], answer["worded_by"]) == ("answered", worded_by)
    redacted = redact(question)
    assert redacted == "Friday figures? Call [phone] or [phone], or mail [email]"
    assert [call["question"] for _, call in fake.calls] == [redacted] * calls
    sent = json.dumps(fake.calls, default=repr, ensure_ascii=False)
    with Session(engine) as session:
        ids = [
            str(value)
            for model in (Restaurant, StaffUser, Order, OrderItem, MenuItem, MenuItemUnavailability)
            for value in session.scalars(select(model.id))
        ]
        names = [
            *session.scalars(select(Restaurant.name)),
            *session.scalars(select(StaffUser.login)),
        ]
    private = [*ids, *names, RESTAURANT_ID.hex, "123 456", "123456", "owner.test", "example.com"]
    assert len(ids) > 10
    assert [value for value in private if value in sent] == []
    assert answer["result"]["evidence"]["record_ids"]  # the page still gets the evidence


@pytest.mark.parametrize(
    ("language", "message"),
    [("en", "Food waste"), ("ar", "هدر الطعام"), ("fr", "gaspillage alimentaire")],
)
def test_ask_explains_missing_waste_without_a_number_or_wording_call(ai, language, message):
    client, _, _, fake = ai
    fake.choice = Choice("operating_change", {"period": FRIDAY, "figure": "waste"}, language)
    answer = post(client, "How did food waste change on Friday?")
    assert (answer["status"], answer["worded_by"], answer["language"]) == (
        "answered",
        "server",
        language,
    )
    assert message in answer["text"]
    assert answer["result"]["status"] == "unavailable"
    assert answer["result"]["rows"] == []
    assert fake.names == ["choose"]


def test_only_staff_with_reports_read_may_ask(ai):
    client, engine, _, fake = ai
    for question in ("", "   ", "x" * 501):
        refused = client.post(ASK, json={"question": question})
        assert (refused.status_code, refused.json()["code"]) == (422, "validation_error")
    token = client.headers.pop("X-CSRF-Token")
    assert client.post(ASK, json={"question": QUESTION}).status_code == 403
    client.headers["X-CSRF-Token"] = token

    enroll(client)
    login(client, "test.waiter")
    denied = client.post(ASK, json={"question": QUESTION})
    assert (denied.status_code, denied.json()["code"]) == (403, "permission_denied")
    client.cookies.clear()
    assert client.post(ASK, json={"question": QUESTION}).status_code == 401
    assert (fake.built, fake.calls, recorded(engine)) == ([], [], [])


def _loaded_after(imports: str, report: str) -> str:
    code = f"import sys\nimport {imports}\nprint({report})"
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        check=True,
        timeout=300,
    )
    return done.stdout.strip()


def test_ordering_kitchen_payments_and_sign_in_never_load_the_ai_code():
    ai_modules = (
        "sorted(m for m in sys.modules"
        " if m == 'app.ai' or m.startswith('app.ai.') or m.split('.')[0] == 'anthropic')"
    )
    core = (
        "app.routers.orders, app.routers.kitchen, app.routers.kitchen_events, app.routers.bills,"
        " app.routers.staff, app.routers.menu, app.ordering, app.payments, app.staff_auth"
    )
    assert _loaded_after(core, ai_modules) == "[]"
    # The app loads the ask route, but the provider's SDK only when a real model is built.
    loaded = "('app.ai.ask' in sys.modules, 'anthropic' in sys.modules)"
    assert _loaded_after("app.main", loaded) == "(True, False)"


@pytest.mark.parametrize(
    ("broken", "rows"),
    [
        ("dependency", []),
        ("factory", [("unavailable", None, 0, 0, 0)]),
        ("service", []),
    ],
)
def test_ordering_and_kitchen_work_while_the_ai_layer_is_broken(ai, monkeypatch, broken, rows):
    client, engine, _, _ = ai

    def fail(*args, **kwargs):
        raise RuntimeError("AI layer broken on purpose")

    if broken == "dependency":
        app.dependency_overrides[ask_router.get_language_model] = lambda: fail()
    elif broken == "factory":  # fails inside ask(), after the question took a slot
        app.dependency_overrides[ask_router.get_language_model] = lambda: fail
    else:
        monkeypatch.setattr(ask_router, "ask", fail)
    with pytest.raises(RuntimeError, match="broken on purpose"):
        client.post(ASK, json={"question": QUESTION})
    assert recorded(engine) == rows
    assert_ordering_and_kitchen_work(client)


def assert_ordering_and_kitchen_work(client) -> None:
    order = client.post(
        BASE + "/orders",
        headers={"Idempotency-Key": str(uuid4())},
        json={
            "channel": "takeaway",
            "lines": [{"menu_item_id": str(seed_id("menu:hummus")), "quantity": 1}],
        },
    )
    assert order.status_code == 201, order.text
    line_id = order.json()["lines"][0]["id"]
    preparing = client.patch(BASE + f"/order-lines/{line_id}", json={"status": "preparing"})
    assert preparing.status_code == 200, preparing.text


def test_ordering_and_kitchen_work_while_questions_hang(ai):
    """A provider that never answers holds at most MAX_CONCURRENT_QUESTIONS request workers.

    The next question is refused at once, and ordering and the kitchen carry on.
    """
    client, engine, _, fake = ai
    release, reached = threading.Event(), threading.Semaphore(0)
    choose = fake.choose

    def hanging_choose(**arguments):
        reached.release()
        release.wait(timeout=60)
        return choose(**arguments)

    fake.choose = hanging_choose
    answers = []
    askers = [
        threading.Thread(target=lambda: answers.append(post(client)), daemon=True)
        for _ in range(MAX_CONCURRENT_QUESTIONS)
    ]
    try:
        for asker in askers:
            asker.start()
        for _ in askers:
            assert reached.acquire(timeout=60), "a question did not reach the model"
        refused = post(client)
        assert (refused["status"], refused["unavailable_reason"]) == ("unavailable", "rate_limited")
        assert_ordering_and_kitchen_work(client)
    finally:
        release.set()
        for asker in askers:
            asker.join(timeout=60)

    assert [answer["status"] for answer in answers] == ["answered"] * MAX_CONCURRENT_QUESTIONS
    assert [row[0] for row in recorded(engine)] == ["answered"] * MAX_CONCURRENT_QUESTIONS
