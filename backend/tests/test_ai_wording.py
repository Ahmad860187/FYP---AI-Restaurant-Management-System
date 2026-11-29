"""Redaction, placeholders, wording checks and fixed sentences (ADR-0004); no database."""

import json
import re
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import get_args
from uuid import uuid4

import pytest

from app.ai import wording
from app.ai.wording import (
    MAX_ANSWER_LENGTH,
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
from app.insights.change import SMALL_CHANGE, TOO_FEW_ORDERS
from app.insights.periods import COMPARE_DAYS_BEFORE, COMPARE_SAME_WEEKDAY, DEFAULT_PERIOD, show
from app.schemas.ask import MissingData, NotSupportedReason, UnavailableReason, is_recorded
from app.schemas.insights import (
    Evidence,
    Interpretation,
    Measure,
    MetricResult,
    MetricRow,
    PeriodUsed,
    Unavailable,
)

FRIDAY = date(2026, 11, 13)
RESTAURANT_ID = uuid4()
RESTAURANT_NAME = "Cedar Corner Test Bistro"
DISH_ID = uuid4()
RECORD_IDS = [str(uuid4()) for _ in range(3)]
NOTE = "Still marked sold out now: Fattoush."
ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"


def m(name: str, value: str, unit: str) -> Measure:
    return Measure(name=name, value=value, unit=unit)


def result(
    metric: str,
    rows: list[MetricRow],
    filters: dict[str, str],
    start: date = FRIDAY,
    end: date = FRIDAY,
    empty: str = "No orders were placed in this period.",
) -> MetricResult:
    starts_at = datetime(start.year, start.month, start.day, 2, tzinfo=UTC)
    return MetricResult(
        metric=metric,
        status="ok" if rows else "unavailable",
        unavailable=None if rows else Unavailable(code="no_data", message=empty),
        interpretation=Interpretation(
            restaurant_id=RESTAURANT_ID,
            restaurant_name=RESTAURANT_NAME,
            timezone="Asia/Beirut",
            period=PeriodUsed(
                start_date=start,
                end_date=end,
                starts_at=starts_at,
                ends_at=starts_at + timedelta(days=(end - start).days + 1),
                description=f"the dates asked for = {show(start)} (secret description)",
            ),
            filters=filters,
            defaults_applied=[DEFAULT_PERIOD],
            notes=[NOTE],
        ),
        rows=rows,
        evidence=Evidence(
            tables=["orders"],
            record_kind="order",
            record_count=len(RECORD_IDS),
            record_ids=RECORD_IDS,
            ids_truncated=False,
            recompute={"metric": metric, "restaurant_hint": str(RESTAURANT_ID)},
        ),
    )


@pytest.mark.parametrize(
    ("reason", "figure", "language", "expected"),
    [
        (TOO_FEW_ORDERS, "food_cost", "en", "fewer than 5 orders"),
        (TOO_FEW_ORDERS, "waiting_time", "ar", "أقل من 5"),
        (TOO_FEW_ORDERS, "waiting_time", "fr", "moins de 5 commandes"),
        (SMALL_CHANGE, "waiting_time", "en", "below 3%"),
        (SMALL_CHANGE, "food_cost", "ar", "أقل من 3٪"),
        (SMALL_CHANGE, "food_cost", "fr", "inférieure à 3 %"),
    ],
)
def test_measured_comparison_explains_the_reason_for_totals_only(
    reason, figure, language, expected
):
    totals = MetricRow(
        label="Recorded total",
        key="total",
        measures=[m("before", "10.00", "USD"), m("after", "10.10", "USD")],
    )
    comparison = result("operating_change", [totals], {"figure": figure, "explained": "no"})
    comparison.interpretation.notes.append(reason)
    assert expected in fixed_answer(comparison, language)


USD_SUMMARY = MetricRow(
    label="USD",
    key="USD",
    measures=[
        m("orders", "2", "orders"),
        m("gross_sales", "25.00", "USD"),
        m("discounts", "2.75", "USD"),
        m("net_sales", "22.25", "USD"),
        m("average_order_value", "11.13", "USD"),
    ],
)
LBP_SUMMARY = MetricRow(
    label="LBP",
    key="LBP",
    measures=[
        m("orders", "1", "orders"),
        m("gross_sales", "900000.00", "LBP"),
        m("discounts", "0.00", "LBP"),
        m("net_sales", "900000.00", "LBP"),
        m("average_order_value", "900000.00", "LBP"),
    ],
)


def summary() -> MetricResult:
    return result("sales_summary", [USD_SUMMARY, LBP_SUMMARY], {"channel": "all"})


def by_hour() -> MetricResult:
    rows = [
        MetricRow(
            label="12:00-13:00",
            key="12",
            measures=[m("orders", "2", "orders"), m("net_sales", "22.25", "USD")],
        ),
        MetricRow(
            label="19:00-20:00",
            key="19",
            measures=[m("orders", "1", "orders"), m("net_sales", "9.00", "USD")],
        ),
    ]
    return result(
        "sales_breakdown",
        rows,
        {"channel": "all", "by": "hour"},
        date(2026, 11, 9),
        date(2026, 11, 15),
    )


def by_weekday() -> MetricResult:
    row = MetricRow(
        label="Friday",
        key="5",
        measures=[
            m("orders", "2", "orders"),
            m("net_sales", "22.25", "USD"),
            m("business_days", "1", "days"),
        ],
    )
    return result("sales_breakdown", [row], {"channel": "all", "by": "weekday"})


def top() -> MetricResult:
    rows = [
        MetricRow(
            label="Chicken Shawarma",
            key=str(DISH_ID),
            measures=[
                m("quantity_sold", "3", "items"),
                m("sales", "15.00", "USD"),
                m("sales", "450000.00", "LBP"),
            ],
        ),
        MetricRow(
            label="فتوش",
            key=str(uuid4()),
            measures=[m("quantity_sold", "2", "items"), m("sales", "9.00", "USD")],
        ),
    ]
    filters = {"channel": "all", "limit": "5", "ranked_by": "quantity_sold"}
    return result("top_dishes", rows, filters)


def sold_out() -> MetricResult:
    row = MetricRow(
        label="Fattoush",
        key=str(DISH_ID),
        measures=[m("times_sold_out", "2", "periods"), m("hours_sold_out", "3.50", "hours")],
    )
    return result("sold_out_time", [row], {"reason": "sold_out"})


SAMPLES = [summary, by_hour, by_weekday, top, sold_out]
EMPTY = {
    "sales_summary": "No orders were placed in this period.",
    "sales_breakdown": "No orders were placed in this period.",
    "top_dishes": "No dishes were sold in this period.",
    "sold_out_time": "No dish was marked sold out in this period.",
}


def numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+", text))


def result_numbers(res: MetricResult) -> set[str]:
    """Every number a fixed sentence may show: figures, labels and the period's dates."""
    period = res.interpretation.period
    texts = [show(period.start_date), show(period.end_date)]
    texts += [period.start_date.isoformat(), period.end_date.isoformat()]
    for row in res.rows:
        texts.append(row.label)
        texts += [measure.value for measure in row.measures]
    return set().union(*map(numbers, texts))


# Redaction


@pytest.mark.parametrize(
    "phone",
    [
        "03 123 456",
        "03-123456",
        "+961 3 123 456",
        "00961 71 123 456",
        "71123456",
        "+44 20 7946 0958",
        "(03) 123-456",
        "03.123.456",
        "٠٣ ١٢٣ ٤٥٦",
        "۰۳۱۲۳۴۵۶",
        # The Lebanese slash form, after the area code.
        "03/123456",
        "01/234567",
        "71/123456",
        "03/123 456",
        "03 / 123 456",
        "+961 3/123456",
        "+961 03/123456",
        "00961 71/123456",
        "00961/3/123456",
        "٠٣/١٢٣٤٥٦",
        # En dash, non-breaking hyphen and minus sign between the digits.
        "03–123456",
        "03‑123456",
        "03−123456",
    ],
)
def test_redact_hides_phone_numbers(phone):
    redacted = redact(f"what did the guest on {phone} order?")
    assert redacted == "what did the guest on [phone] order?"


@pytest.mark.parametrize(
    "email", ["owner@example.com", "first.last+tag@mail.example.org", "a_b-9@sub.domain.lb"]
)
def test_redact_hides_email_addresses(email):
    assert redact(f"send it to {email} please") == "send it to [email] please"


def test_redact_handles_both_in_one_question():
    question = "Is 71123456 or chef71@example.com in the orders?"
    assert redact(question) == "Is [phone] or [email] in the orders?"


@pytest.mark.parametrize(
    ("question", "redacted"),
    [
        ("sales on 2026-11-13 71123456", "sales on 2026-11-13 [phone]"),
        ("13/11/2026 03 123 456 ordered?", "13/11/2026 [phone] ordered?"),
        ("5-71123456 and 71-123-456", "[phone] and [phone]"),
        ("guest ٠٣١٢٣٤٥٦ on 2026-11-13", "guest [phone] on 2026-11-13"),
        ("13/11 71123456", "13/11 [phone]"),
        ("Call 03/123456 on 13/11/2026", "Call [phone] on 13/11/2026"),
    ],
)
def test_redact_keeps_whole_dates_next_to_phone_numbers(question, redacted):
    assert redact(question) == redacted


@pytest.mark.parametrize(
    "question",
    [
        "top 3 dishes last 7 days",
        "sales in 2026",
        "shu kenit el mabi3at jem3a?",
        "2allet el orders 7elo, 3am ysir shi?",
        "sales on 2026-11-13",
        "between 2026-11-01 and 2026-11-13",
        "sales on 13/11/2026 and 13.11.2026",
        "2026-11-01 2026-11-13",
        "top 5 2026-11-13",
        "between 12:00 and 14:00",
        "net sales over 22.25 USD",
        "أفضل ٣ أطباق في آخر ٧ أيام",
        "2026/11/13",
        "2026–11–13",
        "13–11–2026",
        "13/11/2026–15/11/2026",
        "sales on 13/11 2026",
        "between 9/11 and 15/11 2026",
        "9/11 to 15/11/2026",
        "9/11-15/11",
        "13/11-14/11",
        "sales on 13/11 14/11 15/11",
        "sales 1/11 2/11 3/11 4/11",
        "weeks 1/2/3",
    ],
)
def test_redact_leaves_short_numbers_dates_and_arabizi(question):
    assert redact(question) == question


def test_guess_language():
    assert guess_language("شو كانت مبيعات الجمعة؟") == "ar"
    assert guess_language("sales on الجمعة") == "ar"
    assert guess_language("shu el mabi3 jem3a") == "en"
    assert guess_language("Quelles sont les ventes de vendredi ?") == "fr"
    assert guess_language("Le 15 novembre ?") == "fr"
    assert guess_language("Sales of crème brûlée last Friday?") == "en"
    assert guess_language("٣ ٧") == "en"
    assert guess_language("") == "en"


# Placeholders and checks

KNOWN = {"period": "Fri 13 Nov 2026", "r1.label": "USD", "r1.net_sales": "22.25 USD"}


def test_check_accepts_text_whose_figures_are_all_placeholders():
    text = "On {{period}} net sales were {{r1.net_sales}} in {{ r1.label }}."
    assert check(text, KNOWN)
    assert check("كانت المبيعات {{r1.net_sales}} يوم {{period}}.", KNOWN)


def test_a_filter_number_has_its_own_placeholder_and_is_never_bare():
    """The top-dishes limit is written as {{filter.limit}}; a bare '5' is rejected even when
    it equals the limit, or 'sold 5 portions' would pass with a quantity of 3.
    """
    _, values = model_view(top())
    assert values["filter.limit"] == "5"
    assert "filter.channel" not in values and "filter.ranked_by" not in values
    assert check("Your top {{filter.limit}} dishes start with {{r1.label}}.", values)
    assert not check("Your top 5 dishes start with {{r1.label}}.", values)
    assert not check("أفضل ٥ أطباق: {{r1.label}}", values)
    assert not check("On {{period}}, {{r1.label}} sold 5 portions.", values)


@pytest.mark.parametrize(
    "text",
    [
        # Echoes of a figure the owner typed ("why did sales fall to 500?").
        "Sales were 500.",
        "Net sales on {{period}} were 500 USD.",
        "Net sales fell to 500, at {{r1.net_sales}}.",
        "كانت المبيعات ٥٠٠ دولار يوم {{period}}.",
        "كانت المبيعات ۵۰۰ دولار.",
        "Sales in 2026: {{r1.net_sales}}.",
        "On 2026-11-13 you sold {{r1.net_sales}}.",
        "Between 12:00 and 14:00: {{r1.net_sales}}",
        "Top 3: {{r1.label}}",
        # Numbers the model made up.
        "Net sales were 22.25 USD.",
        "Net sales were {{r1.net_sales}}, about 20 more than usual.",
        "كانت المبيعات ٢٢ دولارًا.",
        "Sales were {{r1.net_sales}} from 4 orders.",
        "Up ½ on {{period}}.",
        "Net sales were ١٢٫١٣ USD.",
        "The guest 03123456 ordered twice.",
        "The guest 03/123456 ordered twice.",
    ],
)
def test_check_rejects_every_number_the_server_did_not_set(text):
    assert not check(text, KNOWN)


JOINED = KNOWN | {"r1.orders": "2", "r2.orders": "1"}


@pytest.mark.parametrize(
    ("text", "question"),
    [
        ("On {{period}} you had {{r1.orders}}{{r1.orders}} orders.", "sales"),
        ("{{r1.orders}}.{{r1.orders}}", "sales"),
        ("{{r1.orders}}٫{{r2.orders}}", "sales"),
        ("{{r1.orders}}'{{r2.orders}}", "sales"),
        ("{{r1.orders}} {{r2.orders}}", "sales"),  # a no-break space groups digits
        ("{{r1.orders}}{{r1.net_sales}}", "sales"),
        ("Top {{r1.orders}}5", "top 5"),
        ("You had {{r1.orders}}.5 orders.", "top 5 dishes"),
        ("Net sales were 1{{r1.net_sales}}.", "top 1 dish on friday?"),
        ("1.{{r1.orders}}", "top 1"),
        ("٥{{r1.orders}}", "top ٥"),
        ("Sales were .{{r1.orders}}", "sales"),
        ("Net change -{{r1.net_sales}}", "sales"),
        ("Net change: – {{r1.net_sales}}", "sales"),
        ("Net change −{{r1.net_sales}}", "sales"),
        ("{{r1.orders}} - {{r2.orders}}", "sales"),
    ],
)
def test_check_rejects_a_placeholder_joined_to_a_figure_or_sign(text, question):
    """Filled in, these would show '22', '2.2', '25' or '-22.25 USD': numbers never given."""
    assert not check(text, JOINED)


@pytest.mark.parametrize("hidden", ["​", "⁠", "­", "‍", "‏", "‮", "﻿"])
def test_check_rejects_invisible_format_characters(hidden):
    """Zero-width spaces and joiners hide what separates figures; direction marks reorder."""
    assert not check(f"{{{{r1.orders}}}}{hidden}{{{{r2.orders}}}}", JOINED)
    assert not check(f"Net sales{hidden} were {{{{r1.net_sales}}}}.", JOINED)


@pytest.mark.parametrize(
    "text",
    [
        "{{r1.label}} ({{r1.orders}}), {{r2.label}} ({{r2.orders}}).",
        "في {{period}}، {{r1.label}}: {{r1.net_sales}}.",
        "{{r1.label}} و{{r2.label}}",
        "{{r1.label}}: {{r1.orders}}",
        "Les ventes d'{{r1.label}} : {{r1.net_sales}}.",
    ],
)
def test_check_accepts_placeholders_separated_by_words_or_punctuation(text):
    assert check(text, JOINED | {"r2.label": "LBP"})


@pytest.mark.parametrize(
    "text",
    [
        "Sales were {{r9.net_sales}}.",
        "Sales were {{restaurant_name}}.",
        "Sales were {r1.net_sales}.",
        "Sales were {{{r1.net_sales}}}.",
        "Sales were {{r1.net_sales}",
        "",
        "   ",
        "x" * (MAX_ANSWER_LENGTH + 1),
    ],
)
def test_check_rejects_unknown_placeholders_stray_braces_empty_and_long_text(text):
    assert not check(text, KNOWN)


def test_check_accepts_text_at_the_length_limit():
    assert check("x" * MAX_ANSWER_LENGTH, KNOWN)


def test_fill_replaces_placeholders_once():
    values = {"r1.label": "{{r2.label}}", "r2.label": "Fattoush", "period": "Fri 13 Nov 2026"}
    text = "{{r1.label}} and {{ r2.label }} on {{period}}; {{unknown}} stays."
    assert fill(text, values) == "{{r2.label}} and Fattoush on Fri 13 Nov 2026; {{unknown}} stays."


# What the model sees


@pytest.mark.parametrize("sample", SAMPLES)
def test_model_view_never_holds_restaurant_records_or_free_text(sample):
    res = sample()
    for language in ("en", "ar", "fr"):
        facts, values = model_view(res, language)
        sent = facts + json.dumps(values, ensure_ascii=False)
        assert str(RESTAURANT_ID) not in sent
        assert RESTAURANT_NAME not in sent
        assert "secret description" not in sent
        assert NOTE not in sent and DEFAULT_PERIOD not in sent
        assert not any(record_id in sent for record_id in RECORD_IDS)
        assert not any(row.key and len(row.key) > 5 and row.key in sent for row in res.rows)
        assert "Asia/Beirut" not in sent
        parsed = json.loads(facts)
        assert set(parsed) == {"metric", "period", "filters", "rows"}
        assert parsed["period"] == "{{period}}"
        for name, value in res.interpretation.filters.items():
            if any(char.isdigit() for char in value):
                placeholder = {"value": value, "placeholder": "{{filter." + name + "}}"}
                assert parsed["filters"][name] == placeholder
                assert values[f"filter.{name}"] == value
            else:
                assert parsed["filters"][name] == value
        for row in parsed["rows"]:
            assert set(row) == {"label", "label_text", "measures"}
            for measure in row["measures"]:
                assert set(measure) == {"name", "placeholder", "value", "unit"}


@pytest.mark.parametrize("sample", SAMPLES)
def test_model_view_placeholders_match_the_facts_and_are_unique(sample):
    facts, values = model_view(sample())
    written = re.findall(r"\{\{([^{}]+)\}\}", facts)
    assert len(written) == len(set(written))
    assert set(written) == set(values)


def test_model_view_values_carry_server_figures_with_currency():
    facts, values = model_view(summary())
    assert values["period"] == "Fri 13 Nov 2026"
    assert values["r1.label"] == "USD"
    assert values["r1.orders"] == "2"
    assert values["r1.net_sales"] == "22.25 USD"
    assert values["r2.average_order_value"] == "900000.00 LBP"
    assert json.loads(facts)["rows"][0]["measures"][3] == {
        "name": "net_sales",
        "placeholder": "{{r1.net_sales}}",
        "value": "22.25",
        "unit": "USD",
    }


def test_model_view_suffixes_a_measure_repeated_per_currency():
    _, values = model_view(top())
    assert values["r1.quantity_sold"] == "3"
    assert values["r1.sales_usd"] == "15.00 USD"
    assert values["r1.sales_lbp"] == "450000.00 LBP"
    assert "r1.sales" not in values
    assert values["r2.sales"] == "9.00 USD"
    assert values["r2.label"] == "فتوش"


def test_model_view_period_range_and_hours():
    _, values = model_view(sold_out())
    assert values["r1.hours_sold_out"] == "3.50"
    _, values = model_view(by_hour())
    assert values["period"] == "Mon 9 Nov 2026 to Sun 15 Nov 2026"
    assert values["r1.label"] == "12:00-13:00"


def test_model_view_in_arabic_uses_arabic_weekdays_and_iso_dates():
    _, values = model_view(by_weekday(), "ar")
    assert values["period"] == "يوم الجمعة 2026-11-13"
    assert values["r1.label"] == "الجمعة"
    _, values = model_view(by_hour(), "ar")
    assert values["period"] == "الفترة من الاثنين 2026-11-09 إلى الأحد 2026-11-15"


def test_model_view_in_french_uses_french_dates_and_weekday_labels():
    _, values = model_view(by_weekday(), "fr")
    assert values["period"] == "vendredi 13 novembre 2026"
    assert values["r1.label"] == "vendredi"
    _, values = model_view(by_hour(), "fr")
    assert values["period"] == "du lundi 9 novembre 2026 au dimanche 15 novembre 2026"


def test_model_view_of_an_empty_result_has_only_the_period():
    facts, values = model_view(result("sales_summary", [], {"channel": "all"}))
    assert values == {"period": "Fri 13 Nov 2026"}
    assert json.loads(facts)["rows"] == []


def test_filled_model_wording_shows_server_figures():
    facts, values = model_view(summary())
    text = "On {{period}} you had {{r1.orders}} orders and net sales of {{r1.net_sales}}."
    assert check(text, values)
    assert fill(text, values) == "On Fri 13 Nov 2026 you had 2 orders and net sales of 22.25 USD."


# Fixed sentences


def test_fixed_sales_summary_in_english():
    res = result("sales_summary", [USD_SUMMARY], {"channel": "all"})
    assert fixed_answer(res, "en") == (
        "Fri 13 Nov 2026: 2 orders, net sales 22.25 USD, average order 11.13 USD."
    )
    assert fixed_answer(summary(), "en") == (
        "Fri 13 Nov 2026: 2 orders, net sales 22.25 USD, average order 11.13 USD; "
        "1 order, net sales 900000.00 LBP, average order 900000.00 LBP."
    )


def test_fixed_sales_summary_in_arabic():
    res = result("sales_summary", [USD_SUMMARY], {"channel": "all"})
    assert fixed_answer(res, "ar") == (
        "يوم الجمعة 2026-11-13: عدد الطلبات 2، صافي المبيعات 22.25 USD، متوسط قيمة الطلب 11.13 USD."
    )


def test_fixed_sales_summary_uses_the_french_singular_for_zero():
    row = MetricRow(
        label="USD",
        key="USD",
        measures=[
            m("orders", "0", "orders"),
            m("net_sales", "0.00", "USD"),
            m("average_order_value", "0.00", "USD"),
        ],
    )
    res = result("sales_summary", [row], {"channel": "all"})
    assert "0 commande, " in fixed_answer(res, "fr")
    assert "0 orders, " in fixed_answer(res, "en")


def test_fixed_breakdowns():
    assert fixed_answer(by_hour(), "en") == (
        "Mon 9 Nov 2026 to Sun 15 Nov 2026, sales by hour: "
        "12:00-13:00 (2 orders, net sales 22.25 USD); 19:00-20:00 (1 order, net sales 9.00 USD)."
    )
    assert fixed_answer(by_hour(), "ar") == (
        "الفترة من الاثنين 2026-11-09 إلى الأحد 2026-11-15، المبيعات حسب الساعة: "
        "12:00-13:00 (عدد الطلبات 2، صافي المبيعات 22.25 USD)؛ "
        "19:00-20:00 (عدد الطلبات 1، صافي المبيعات 9.00 USD)."
    )
    assert fixed_answer(by_weekday(), "en") == (
        "Fri 13 Nov 2026, sales by weekday: Friday (2 orders, net sales 22.25 USD)."
    )
    assert fixed_answer(by_weekday(), "ar") == (
        "يوم الجمعة 2026-11-13، المبيعات حسب يوم الأسبوع: "
        "الجمعة (عدد الطلبات 2، صافي المبيعات 22.25 USD)."
    )


def test_fixed_top_dishes():
    assert fixed_answer(top(), "en") == (
        "Fri 13 Nov 2026, top dishes by quantity sold: "
        "Chicken Shawarma (3 sold, sales 15.00 USD and 450000.00 LBP); "
        "فتوش (2 sold, sales 9.00 USD)."
    )
    assert fixed_answer(top(), "ar") == (
        "يوم الجمعة 2026-11-13، الأطباق الأكثر مبيعًا من حيث الكمية: "
        "Chicken Shawarma (الكمية المباعة 3، المبيعات 15.00 USD و450000.00 LBP)؛ "
        "فتوش (الكمية المباعة 2، المبيعات 9.00 USD)."
    )


def test_fixed_sold_out_time():
    assert fixed_answer(sold_out(), "en") == (
        "Fri 13 Nov 2026, time dishes were sold out: Fattoush (sold out 2 times, "
        "3.50 hours in total)."
    )
    assert fixed_answer(sold_out(), "ar") == (
        "يوم الجمعة 2026-11-13، مدة نفاد الأطباق: "
        "Fattoush (عدد مرات النفاد 2، مجموع ساعات النفاد 3.50)."
    )


@pytest.mark.parametrize("sample", SAMPLES)
@pytest.mark.parametrize("language", ["en", "ar", "fr"])
def test_fixed_answers_show_only_the_results_numbers(sample, language):
    res = sample()
    text = fixed_answer(res, language)
    assert numbers(text) <= result_numbers(res)
    for row in res.rows:
        net = [x for x in row.measures if x.name in ("net_sales", "hours_sold_out")]
        assert all(x.value in text for x in net)
    assert not set(text) & set(ARABIC_DIGITS)
    assert RESTAURANT_NAME not in text and str(RESTAURANT_ID) not in text


@pytest.mark.parametrize(
    ("sample", "phrase"),
    [
        (summary, "2 commandes, ventes nettes de 22.25 USD"),
        (by_hour, "ventes par heure"),
        (by_weekday, "ventes par jour de la semaine"),
        (top, "plats les plus vendus"),
        (sold_out, "durée des ruptures de stock"),
    ],
)
def test_fixed_answers_use_french_sentences(sample, phrase):
    assert phrase in fixed_answer(sample(), "fr")


@pytest.mark.parametrize("metric", sorted(EMPTY))
def test_fixed_answer_for_an_unavailable_result(metric):
    res = result(metric, [], {}, date(2026, 11, 9), date(2026, 11, 15), EMPTY[metric])
    assert res.status == "unavailable"
    english = fixed_answer(res, "en")
    assert english == f"Mon 9 Nov 2026 to Sun 15 Nov 2026: {EMPTY[metric]}"
    arabic = fixed_answer(res, "ar")
    assert arabic.startswith("الفترة من الاثنين 2026-11-09 إلى الأحد 2026-11-15: لم يتم ")
    assert arabic.endswith("في هذه الفترة.")
    assert numbers(arabic) == {"2026", "11", "09", "15"}
    assert "0" not in numbers(english) | numbers(arabic)


def test_fixed_answer_for_an_unknown_metric_lists_its_measures():
    row = MetricRow(label="USD", key=None, measures=[m("tips", "4.00", "USD")])
    res = result("tips_summary", [row], {})
    assert fixed_answer(res, "en") == "Fri 13 Nov 2026: USD (tips 4.00 USD)."


@pytest.mark.parametrize("reason", get_args(NotSupportedReason))
def test_not_supported_answers(reason):
    english = not_supported_answer(reason, "en")
    arabic = not_supported_answer(reason, "ar")
    french = not_supported_answer(reason, "fr")
    assert "Vous pouvez poser des questions sur les ventes" in french
    assert not numbers(french)
    assert english.endswith(
        "You can ask about sales totals and averages, sales by hour or weekday, top dishes, "
        "how long dishes were sold out, or why sales changed."
    )
    assert arabic.endswith("ومدة نفاد الأطباق، وسبب تغيّر المبيعات.")
    assert "الأطباق الأكثر مبيعًا" in arabic and "يمكنك السؤال عن" in arabic
    assert not numbers(english + arabic)


def test_not_supported_answers_give_each_reason():
    for language in ("en", "ar", "fr"):
        answers = {not_supported_answer(r, language) for r in get_args(NotSupportedReason)}
        assert len(answers) == len(get_args(NotSupportedReason))
    assert "personal data" in not_supported_answer("personal_data", "en")
    assert "another restaurant" in not_supported_answer("other_restaurant", "en")
    assert "by a person on the normal screen" in not_supported_answer("change_request", "en")
    assert "البيانات الشخصية" in not_supported_answer("personal_data", "ar")
    assert "مطعم آخر" in not_supported_answer("other_restaurant", "ar")


NAMED = {
    "food_cost": ("food costs", "تكاليف الطعام"),
    "stock": ("stock levels", "المخزون"),
    "payments": ("payment methods and tips", "طرق الدفع والإكراميات"),
    "discount_reasons": ("discounts by reason", "حسب السبب"),
    "kitchen_times": ("kitchen preparation times", "أوقات التحضير"),
    "guest_feedback": ("guest reviews or complaints", "تقييمات الزبائن"),
    "reservations": ("reservation records", "الحجوزات"),
    "labour": ("labour cost", "تكلفة العمالة"),
    "delivery_platforms": ("delivery-app", "تطبيقات التوصيل"),
    "weather_events": ("weather", "الطقس"),
    "competitor_prices": ("competitors' prices", "أسعار المنافسين"),
    "marketing": ("marketing campaigns", "الحملات التسويقية"),
}


def test_every_named_kind_of_missing_data_has_a_sentence():
    assert set(NAMED) == set(get_args(MissingData)) - {"other"}


@pytest.mark.parametrize("kind", NAMED)
def test_not_in_catalog_names_the_missing_data(kind):
    """SCRUM-66 AC3: the sentence says what is missing and gives no figure."""
    english = not_supported_answer("not_in_catalog", "en", kind)
    arabic = not_supported_answer("not_in_catalog", "ar", kind)
    named_en, named_ar = NAMED[kind]

    assert english.startswith("That needs ") and named_en in english
    assert arabic.startswith("يتطلب ذلك ") and named_ar in arabic
    french = not_supported_answer("not_in_catalog", "fr", kind)
    assert french.startswith("Pour y répondre, il faut des données sur ")
    assert not numbers(french)
    assert ("Le système les enregistre" in french) == is_recorded(kind)
    if is_recorded(kind):
        assert "the system records them, but I can't answer questions about them yet" in english
        assert "يسجّلها النظام، لكن" in arabic
    else:
        assert "which the system does not record" in english
        assert "لا يسجّلها النظام" in arabic
    assert english.endswith(
        " You can ask about sales totals and averages, sales by hour or "
        "weekday, top dishes, how long dishes were sold out, or why sales changed."
    )
    assert "يمكنك السؤال عن" in arabic
    assert not numbers(english + arabic)


def test_missing_data_sentences_are_distinct_and_other_keeps_the_general_one():
    for language in ("en", "ar", "fr"):
        general = not_supported_answer("not_in_catalog", language)
        named = {not_supported_answer("not_in_catalog", language, kind) for kind in NAMED}
        assert len(named) == len(NAMED) and general not in named
        assert not_supported_answer("not_in_catalog", language, "other") == general
        # A kind means nothing for the other reasons.
        assert not_supported_answer("personal_data", language, "labour") == (
            not_supported_answer("personal_data", language)
        )


def test_recorded_kinds_match_the_tables_that_exist():
    recorded = {kind for kind in get_args(MissingData) if is_recorded(kind)}
    assert recorded == {"food_cost", "stock", "payments", "discount_reasons", "kitchen_times"}


@pytest.mark.parametrize("reason", get_args(UnavailableReason))
def test_unavailable_answers(reason):
    english = unavailable_answer(reason, "en")
    assert english.startswith("AI answers are unavailable right now: ")
    french = unavailable_answer(reason, "fr")
    assert french.startswith("Les réponses de l’assistant sont momentanément indisponibles")
    assert not numbers(french)
    assert unavailable_answer(reason, "ar").startswith("إجابات الذكاء الاصطناعي غير متاحة الآن: ")
    assert not numbers(english + unavailable_answer(reason, "ar"))


def test_unavailable_answers_name_the_reason():
    assert unavailable_answer("daily_limit", "en").endswith(
        "today's question limit has been reached."
    )
    assert unavailable_answer("budget", "en").endswith("this month's AI budget is used up.")
    assert unavailable_answer("disabled", "en").endswith("they are switched off.")
    for reason in ("timeout", "no_connection"):
        assert unavailable_answer(reason, "en").endswith("no connection to the AI service.")
        assert "لا يوجد اتصال" in unavailable_answer(reason, "ar")
    for reason in ("rate_limited", "service_error", "refused"):
        assert unavailable_answer(reason, "en").endswith("the AI service could not answer.")
    assert "الحد الأقصى للأسئلة" in unavailable_answer("daily_limit", "ar")
    assert "ميزانية" in unavailable_answer("budget", "ar")


def test_future_period_answer():
    assert future_period_answer("en").startswith("That period has not started yet")
    assert future_period_answer("fr").startswith("Cette période n’a pas encore commencé.")
    assert future_period_answer("ar").startswith("هذه الفترة لم تبدأ بعد")


def test_wording_module_needs_no_database_or_model_sdk():
    code = (
        "import sys, app.ai.wording; "
        "print(sorted(n for n in sys.modules if n.split('.')[0] in ('sqlalchemy', 'anthropic')))"
    )
    backend = Path(wording.__file__).resolve().parents[2]
    run = subprocess.run(
        [sys.executable, "-c", code], cwd=backend, capture_output=True, text=True, check=True
    )
    assert run.stdout.strip() == "[]"


# What every answer covers (SCRUM-65 AC1 and AC2)


def test_basis_states_branch_period_filters_and_defaults():
    english = basis(top(), "en")
    assert english == (
        f"Based on {RESTAURANT_NAME}, the dates asked for = Fri 13 Nov 2026 (secret description); "
        f"filters: channel all, limit 5, ranked_by quantity_sold. {DEFAULT_PERIOD}"
    )
    french = basis(top(), "fr")
    assert RESTAURANT_NAME in french and "vendredi 13 novembre 2026" in french
    assert "limite : 5, classement par : quantité vendue" in french
    assert "les 7 derniers jours d’activité complets" in french
    arabic = basis(summary(), "ar")
    assert arabic.startswith(f"الفرع: {RESTAURANT_NAME}؛ الفترة: يوم الجمعة 2026-11-13")
    assert "Asia/Beirut" in arabic and "المرشحات: channel all" in arabic
    assert arabic.endswith("آخر 7 أيام عمل كاملة.")


@pytest.mark.parametrize(
    ("figure", "french_figure"),
    [
        ("food_cost", "coût des ingrédients"),
        ("waiting_time", "temps d’attente"),
        ("waste", "gaspillage"),
    ],
)
def test_french_basis_names_operating_change_figures(figure, french_figure):
    comparison = result("operating_change", [], {"figure": figure, "explained": "no"})
    assert f"filtres : indicateur : {french_figure}, cause identifiée : non" in basis(
        comparison, "fr"
    )


def test_arabic_basis_names_only_the_defaults_used():
    """A comparison default is never read as 'no period was given' (SCRUM-143 review)."""
    asked = summary()
    asked.interpretation.defaults_applied = [COMPARE_DAYS_BEFORE]
    arabic = basis(asked, "ar")
    assert "فترة للمقارنة" in arabic and "العدد نفسه من أيام العمل" in arabic
    assert "آخر 7 أيام عمل كاملة" not in arabic
    asked.interpretation.defaults_applied = [DEFAULT_PERIOD, COMPARE_SAME_WEEKDAY]
    both = basis(asked, "ar")
    assert "آخر 7 أيام عمل كاملة" in both and "اليوم نفسه من الأسبوع السابق" in both


def test_basis_without_filters_or_defaults():
    res = result("sold_out_time", [], {})
    res.interpretation.defaults_applied.clear()
    assert basis(res, "en").endswith("; no filters.")
    assert basis(res, "ar").endswith("؛ بدون مرشحات.")


def test_future_basis_names_the_dates_asked_and_today():
    start, today = date(2099, 1, 1), date(2026, 11, 24)
    assert future_basis("Branch", start, start, today, {"channel": "dine_in"}, "en") == (
        "Asked about Thu 1 Jan 2099 for Branch; today's business date is Tue 24 Nov 2026; "
        "filters: channel dine_in."
    )
    arabic = future_basis("Branch", start, start + timedelta(days=2), today, {}, "ar")
    assert arabic.startswith("الفرع: Branch؛ الفترة المطلوبة: الخميس 2099-01-01 - السبت 2099-01-03")
    assert arabic.endswith("بدون مرشحات.")


# Why net sales changed (SCRUM-143)


def change_row(key, label, change, share, unit="USD", before="400.00", after="300.00"):
    return MetricRow(
        label=label,
        key=f"{key}:{unit}",
        measures=[
            m("before", before, unit),
            m("after", after, unit),
            m("change", change, unit),
            m("share_of_change_percent", share, "percent"),
            m("points", "-8.33", "points"),
        ],
    )


def change_total(before, after, change, percent, unit="USD"):
    measures = [m("before", before, unit), m("after", after, unit), m("change", change, unit)]
    if percent is not None:
        measures.append(m("change_percent", percent, "percent"))
    return MetricRow(label="Net sales", key=f"total:{unit}", measures=measures)


def sales_change(rows=None, explained="yes", start=date(2026, 11, 16), end=date(2026, 11, 22)):
    if rows is None:
        rows = [
            change_total("1200.00", "1050.00", "-150.00", "-12.50"),
            change_row("channel:takeaway", "Takeaway", "-100.00", "66.67"),
            change_row("hour:20", "20:00-22:00", "-80.00", "53.33"),
            change_row(f"dish:{DISH_ID}", "Burger", "-60.00", "40.00"),
        ]
    filters = {
        "channel": "all",
        "compared_with": f"{start - timedelta(days=7)}..{end - timedelta(days=7)}",
        "explained": explained,
        "limit": "2",
    }
    return result("sales_change", rows, filters, start, end)


def test_fixed_sales_change_names_the_main_contributors():
    assert fixed_answer(sales_change(), "en") == (
        "Mon 16 Nov 2026 to Sun 22 Nov 2026 compared with Mon 9 Nov 2026 to Sun 15 Nov 2026: "
        "net sales went from 1200.00 USD to 1050.00 USD (-150.00 USD, -12.50%). "
        "Main contributors by channel: Takeaway -100.00 USD (66.67% of the change); "
        "by time of day: 20:00-22:00 -80.00 USD (53.33%); by dish: Burger -60.00 USD (40.00%)."
    )
    assert fixed_answer(sales_change(), "ar") == (
        "الفترة من الاثنين 2026-11-16 إلى الأحد 2026-11-22 مقارنةً بالفترة من الاثنين "
        "2026-11-09 إلى الأحد 2026-11-15: تغيّر صافي المبيعات من 1200.00 USD إلى 1050.00 USD "
        "(-150.00 USD، -12.50%)، وأبرز العوامل المساهمة في التغيّر حسب القناة: طلبات سفري "
        "-100.00 USD (66.67% من التغيّر)؛ حسب الوقت: 20:00-22:00 -80.00 USD (53.33%)؛ "
        "حسب الطبق: Burger -60.00 USD (40.00%)."
    )
    french = fixed_answer(sales_change(), "fr")
    assert (
        "au dimanche 15 novembre 2026 : les ventes nettes sont passées de 1200.00 USD à 1050.00 USD"
        in french
    )
    assert "Principales contributions par canal : à emporter -100.00 USD" in french
    assert "par plat : Burger -60.00 USD" in french


def test_fixed_sales_change_names_what_moved_the_other_way():
    """A contributor moving against the total is named apart, and a share above 100% is
    explained (reviews of #61)."""
    rows = [
        change_total("200.00", "220.00", "20.00", "10.00"),
        change_row("channel:takeaway", "Takeaway", "100.00", "500.00"),
        change_row("channel:dine_in", "Dine-in", "-80.00", "-400.00"),
    ]
    assert fixed_answer(sales_change(rows), "en").endswith(
        "Main contributors by channel: Takeaway +100.00 USD (500.00% of the change), "
        "moving the other way Dine-in -80.00 USD (-400.00%). "
        "A share above 100% means other parts moved the other way."
    )
    arabic = fixed_answer(sales_change(rows), "ar")
    assert "وفي الاتجاه المعاكس طلبات داخل المطعم -80.00 USD (-400.00%)" in arabic
    assert "النسبة التي تتجاوز 100%" in arabic


def test_fixed_sales_change_without_a_cause_never_invents_one():
    tuesday = date(2026, 11, 17)
    rows = [
        change_total("1000.00", "1030.00", "30.00", "3.00"),
        change_total("0.00", "900000.00", "900000.00", None, "LBP"),
    ]
    res = sales_change(rows, "no", tuesday, tuesday)
    assert fixed_answer(res, "en") == (
        "Tue 17 Nov 2026 compared with Tue 10 Nov 2026: net sales went from 1000.00 USD to "
        "1030.00 USD (+30.00 USD, +3.00%); the data does not show a single cause for the "
        "change. Net sales went from 0.00 LBP to 900000.00 LBP (+900000.00 LBP); the data "
        "does not show a single cause for the change."
    )
    assert fixed_answer(res, "ar") == (
        "يوم الثلاثاء 2026-11-17 مقارنةً بيوم الثلاثاء 2026-11-10: تغيّر صافي المبيعات من "
        "1000.00 USD إلى 1030.00 USD (+30.00 USD، +3.00%)، ولا تُظهر البيانات سببًا واحدًا "
        "لهذا التغيّر. تغيّر صافي المبيعات من 0.00 LBP إلى 900000.00 LBP (+900000.00 LBP)، "
        "ولا تُظهر البيانات سببًا واحدًا لهذا التغيّر."
    )
    french = fixed_answer(res, "fr")
    assert "les ventes nettes sont passées de 1000.00 USD à 1030.00 USD" in french
    assert french.count("les données ne permettent pas d’identifier une cause unique") == 2
    assert "Principales contributions" not in french
    empty = sales_change([], "no", tuesday, tuesday)
    assert fixed_answer(empty, "ar") == (
        "يوم الثلاثاء 2026-11-17 مقارنةً بيوم الثلاثاء 2026-11-10: "
        "لم يتم تسجيل أي طلب في أيٍّ من الفترتين."
    )


def test_sales_change_placeholders_carry_the_sign_and_the_comparison_dates():
    res = sales_change()
    facts, values = model_view(res)
    assert values["r1.change"] == "-150.00 USD"
    assert values["r1.change_percent"] == "-12.50"
    assert values["r2.share_of_change_percent"] == "66.67"
    assert values["filter.compared_with"] == "Mon 9 Nov 2026 to Sun 15 Nov 2026"
    parsed = json.loads(facts)
    assert [row["group"] for row in parsed["rows"]] == ["total", "channel", "hour", "dish"]
    assert str(DISH_ID) not in facts + json.dumps(values)
    assert parsed["filters"]["explained"] == "yes"
    _, arabic = model_view(res, "ar")
    assert (arabic["r1.label"], arabic["r2.label"]) == ("صافي المبيعات", "طلبات سفري")
    assert arabic["filter.compared_with"] == "الفترة من الاثنين 2026-11-09 إلى الأحد 2026-11-15"

    typical = (
        "Compared with {{filter.compared_with}}, net sales over {{period}} changed by "
        "{{r1.change}} ({{r1.change_percent}}%). {{r2.label}} explains "
        "{{r2.share_of_change_percent}}% of the change, {{r3.label}} "
        "{{r3.share_of_change_percent}}%."
    )
    assert check(typical, values)
    assert fill(typical, values) == (
        "Compared with Mon 9 Nov 2026 to Sun 15 Nov 2026, net sales over Mon 16 Nov 2026 to "
        "Sun 22 Nov 2026 changed by -150.00 USD (-12.50%). Takeaway explains 66.67% of the "
        "change, 20:00-22:00 53.33%."
    )
    for bare in (
        "Net sales on {{period}} fell 12.5%.",
        "Net sales on {{period}} fell by 150 USD, mostly {{r2.label}}.",
        "Net sales on {{period}} changed by -{{r1.change}}.",
        "Net sales on {{period}} changed by +{{r1.change}}.",
    ):
        assert not check(bare, values)
