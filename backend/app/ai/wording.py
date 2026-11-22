"""Answer wording for owner questions: redaction, placeholders, checks, fixed sentences.

ADR-0004 Rules 3 and 4. The model never writes a figure: ``model_view`` gives it facts in
which every figure, date, hour and dish name has a placeholder such as ``{{r1.net_sales}}``;
``check`` rejects a reply with an unknown placeholder or a number the server did not give;
``fill`` puts the server's text in. When the model is not used or its reply is rejected,
the fixed sentences here (Option E) answer instead, in English or Arabic (French gets
English until it is measured). Pure Python: no database, no model SDK.
"""

import json
import re
import unicodedata
from collections import Counter
from collections.abc import Collection, Mapping
from datetime import date
from typing import Literal, NamedTuple

from app.insights.periods import show
from app.schemas.ask import Language, NotSupportedReason, UnavailableReason
from app.schemas.insights import WEEKDAYS, Measure, MetricResult, MetricRow

MAX_ANSWER_LENGTH = 1000
CURRENCIES = frozenset({"USD", "LBP"})

_EMAIL = re.compile(r"[\w.%+-]+@[\w-]+(?:\.[\w-]+)+")
_DASHES = "\u2010-\u2015\u2212"  # Unicode hyphens, dashes and the minus sign
# A date such as 2026-11-13, 13/11/2026, 13/11 2026 or 13/11 is never a phone number
# (years start 1 or 2).
_YEAR = r"[12\u0661\u0662\u06f1\u06f2]\d{3}"  # also Arabic-Indic 1 and 2
_DATE_SEP = rf"[-/.{_DASHES}]"
_DATE = (
    rf"(?<!\d)(?:{_YEAR}{_DATE_SEP}\d{{1,2}}{_DATE_SEP}\d{{1,2}}"
    rf"|\d{{1,2}}{_DATE_SEP}\d{{1,2}}{_DATE_SEP}{_YEAR}"
    rf"|\d{{1,2}}/\d{{1,2}}(?:\s+{_YEAR}|(?![\d/])))(?!\d)"
)
_PHONE_SEP = rf"[\s.(){_DASHES}-]"
# The Lebanese "03/123456": one or two digits, a slash, then six or seven digits.
_SLASHED = (
    rf"(?<!\d)(?:(?:\+|00)961[/\s.(){_DASHES}-]{{0,3}})?"
    rf"\d{{1,2}}\s?/\s?(?!{_DATE})\d(?:{_PHONE_SEP}{{0,3}}\d){{5,6}}(?!\d)"
)
# Otherwise seven or more digits (any script) split only by spaces, dots, dashes or
# brackets, with an optional + or 00 in front. Shorter numbers ("top 3", "2026") and
# Arabizi ("jem3a") stay. A whole date is matched first and kept, so a phone written right
# after one stays whole.
_PHONE = re.compile(
    rf"(?P<date>{_DATE})|{_SLASHED}"
    rf"|(?<!\d)\(?(?:\+|00)?\(?(?!{_DATE})\d(?:{_PHONE_SEP}{{0,3}}(?!{_DATE})\d){{6,}}"
)
_PLACEHOLDER = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
# A whole number: digits in any script joined by a decimal, group, time or date separator.
_NUMBER_SEP = r"[.,:/\-\u066b\u066c]"
_NUMBER = re.compile(rf"\d+(?:{_NUMBER_SEP}\d+)*")
# A number standing on its own in the question, not part of a word ("jem3a", "10am").
_STANDALONE = re.compile(
    rf"(?<!\w)(?<!\d{_NUMBER_SEP})\d+(?:{_NUMBER_SEP}\d+)*(?!\w)(?!{_NUMBER_SEP}\d)"
)
_ASCII = {"\u066b": ".", "\u066c": ","}  # Arabic decimal and thousands separators
# Stands in for a placeholder while the wording is checked. It is a format character, and
# check() has already rejected text holding any of those.
_MARK = "\u2063"
# A placeholder joined to a digit or another placeholder by nothing, or by characters that
# are neither letters nor plain spaces ('.', ',', '/', a no-break space): once filled, the
# figures would run together into a number the server never gave.
_GAP = r"(?:_|[^\w \t\r\n])*"
_JOINED = re.compile(rf"[\d{_MARK}]{_GAP}{_MARK}|{_MARK}{_GAP}\d")
# A decimal or group separator right before a placeholder ('.{{r1.orders}}' shows '.2').
_LEADING = re.compile(rf"(?<!\w)[.,'\u2019\u066b\u066c]{_MARK}")
# Signs that would make a filled figure negative or signed; every dash (category Pd) too.
_SIGNS = frozenset("+\u00b1\u2212\u2213\u207a\u207b\u208a\u208b\u2795\u2796\ufe62\uff0b")

Words = Literal["en", "ar"]
_AR_WEEKDAYS = dict(
    zip(
        WEEKDAYS,
        ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"),
        strict=True,
    )
)


def redact(question: str) -> str:
    """Replace email addresses with ``[email]`` and phone numbers with ``[phone]``.

    Long amounts written as one run of seven or more digits are hidden too: privacy first.
    """
    without_emails = _EMAIL.sub("[email]", question)
    return _PHONE.sub(lambda match: match["date"] or "[phone]", without_emails)


def guess_language(text: str) -> Language:
    """``ar`` when the text has an Arabic-script letter, else ``en`` (before the model chose)."""
    for char in text:
        if char.isalpha() and unicodedata.name(char, "").startswith("ARABIC"):
            return "ar"
    return "en"


def _words(language: Language) -> Words:
    return "ar" if language == "ar" else "en"


def _day(value: date, words: Words) -> str:
    if words == "ar":
        return f"{_AR_WEEKDAYS[WEEKDAYS[value.weekday()]]} {value.isoformat()}"
    return show(value)


def _period(result: MetricResult, words: Words) -> str:
    """'Fri 13 Nov 2026' or 'Mon 9 Nov 2026 to Sun 15 Nov 2026'; Arabic uses ISO dates."""
    start, end = result.interpretation.period.start_date, result.interpretation.period.end_date
    if words == "ar":
        if start == end:
            return f"يوم {_day(start, words)}"
        return f"الفترة من {_day(start, words)} إلى {_day(end, words)}"
    return _day(start, words) if start == end else f"{_day(start, words)} to {_day(end, words)}"


def _label(metric: str, row: MetricRow, words: Words) -> str:
    """Weekday rows are translated for Arabic; hours and dish names are shown as stored."""
    if words == "ar" and metric == "sales_breakdown":
        return _AR_WEEKDAYS.get(row.label.lower(), row.label)
    return row.label


def _amount(measure: Measure) -> str:
    """'22.25 USD' for money, the bare value ('2', '3.50') for counts and hours."""
    return f"{measure.value} {measure.unit}" if measure.unit in CURRENCIES else measure.value


def _keys(row: MetricRow) -> list[str]:
    """Measure names made unique within a row.

    A name used twice in one row (``sales`` in USD and in LBP) gets the lower-case unit as a
    suffix: ``sales_usd`` and ``sales_lbp``. A name used once keeps its own name.
    """
    counts = Counter(measure.name for measure in row.measures)
    keys: list[str] = []
    for measure in row.measures:
        base = measure.name
        if counts[base] > 1:
            base = f"{base}_{measure.unit.lower()}"
        key, number = base, 2
        while key in keys:
            key, number = f"{base}_{number}", number + 1
        keys.append(key)
    return keys


def _wrap(name: str) -> str:
    return "{{" + name + "}}"


class ModelView(NamedTuple):
    """``facts``: the JSON the model sees; ``placeholders``: name -> text the server fills in."""

    facts: str
    placeholders: dict[str, str]


def model_view(result: MetricResult, language: Language = "en") -> ModelView:
    """What the wording call may see of a result (ADR-0004 Rule 3), and the placeholder values.

    The facts JSON holds exactly: ``metric``; ``period`` (the placeholder ``{{period}}``, not
    the dates); ``filters`` (server-set options such as channel, by, limit); and ``rows``, each
    with ``label`` (placeholder), ``label_text`` (an hour, weekday, currency or dish name) and
    ``measures`` (``name``, ``placeholder``, ``value``, ``unit``). It never holds the
    restaurant id or name, row keys, evidence or record ids, notes, defaults or the period
    description. Placeholder names are ``period``, ``r{i}.label`` and ``r{i}.{measure}`` with
    rows numbered from 1 (unique per row, see ``_keys``); the model writes them as
    ``{{name}}``. Values are in ``language`` (Arabic: weekday names and ISO dates).
    """
    words = _words(language)
    values = {"period": _period(result, words)}
    rows = []
    for number, row in enumerate(result.rows, start=1):
        label = _label(result.metric, row, words)
        values[f"r{number}.label"] = label
        measures = []
        for key, measure in zip(_keys(row), row.measures, strict=True):
            name = f"r{number}.{key}"
            values[name] = _amount(measure)
            measures.append(
                {
                    "name": measure.name,
                    "placeholder": _wrap(name),
                    "value": measure.value,
                    "unit": measure.unit,
                }
            )
        rows.append({"label": _wrap(f"r{number}.label"), "label_text": label, "measures": measures})
    facts = {
        "metric": result.metric,
        "period": _wrap("period"),
        "filters": dict(result.interpretation.filters),
        "rows": rows,
    }
    return ModelView(json.dumps(facts, ensure_ascii=False, separators=(",", ":")), values)


def _ascii(number: str) -> str:
    """'٢٠٢٦-١١-١٣' -> '2026-11-13'; the Arabic decimal and thousands signs become '.' ','."""
    return "".join(
        str(unicodedata.decimal(char)) if char.isdecimal() else _ASCII.get(char, char)
        for char in number
    )


def _numbers(text: str, pattern: re.Pattern[str] = _NUMBER) -> list[str]:
    """Every whole number (a date, time or decimal is one), as ASCII, plus signs like '½'."""
    numbers = [_ascii(number) for number in pattern.findall(text)]
    return numbers + [char for char in text if unicodedata.category(char) in ("No", "Nl")]


def _is_sign(char: str) -> bool:
    return bool(char) and (char in _SIGNS or unicodedata.category(char) == "Pd")


def _joined(marked: str) -> bool:
    """True when a placeholder (``_MARK``) would run into something once filled.

    '{{r1.orders}}{{r1.orders}}' would show '22', '.{{r1.orders}}' '.2' and
    '-{{r1.net_sales}}' a negative figure. A sign or dash counts even with spaces between.
    """
    if _JOINED.search(marked) or _LEADING.search(marked):
        return True
    return any(_is_sign(part.rstrip()[-1:]) for part in marked.split(_MARK)[:-1])


def check(text: str, question: str, placeholders: Collection[str]) -> bool:
    """True when the model's wording may be shown once filled (ADR-0004 Rule 4).

    Rejects empty text, text over ``MAX_ANSWER_LENGTH`` characters, any invisible format
    character (zero-width spaces and joiners, direction marks: they can hide what separates
    figures or reorder digits), any ``{{...}}`` not in ``placeholders``, stray braces, a
    placeholder that would run into a digit, another placeholder, a separator or a sign
    (see ``_joined``), and any number (ASCII, Arabic-Indic or other digits) outside
    placeholders unless the same whole number stands on its own in the redacted question.
    Numbers are compared whole, so '13' is not allowed by '2026-11-13', and digits inside a
    word ('jem3a', '10am') allow nothing. Numbers written as words are not detected.
    """
    if not text.strip() or len(text) > MAX_ANSWER_LENGTH:
        return False
    if any(unicodedata.category(char) == "Cf" for char in text):
        return False
    if any(name not in placeholders for name in _PLACEHOLDER.findall(text)):
        return False
    marked = _PLACEHOLDER.sub(_MARK, text)
    if "{" in marked or "}" in marked or _joined(marked):
        return False
    allowed = set(_numbers(redact(question), _STANDALONE))
    return all(number in allowed for number in _numbers(marked))


def fill(text: str, values: Mapping[str, str]) -> str:
    """Replace each ``{{name}}`` with its value in one pass; unknown names stay as written."""
    return _PLACEHOLDER.sub(lambda match: values.get(match.group(1), match.group(0)), text)


# Fixed sentences (ADR-0004 Option E). Figures come only from the result's rows.


def _values(row: MetricRow, name: str) -> list[str]:
    found = [_amount(measure) for measure in row.measures if measure.name == name]
    if not found:
        raise KeyError(name)
    return found


def _one(row: MetricRow, name: str) -> str:
    return _values(row, name)[0]


def _count(value: str, noun: str) -> str:
    return f"{value} {noun}" if value == "1" else f"{value} {noun}s"


def _summary(row: MetricRow, label: str, words: Words) -> str:
    orders, net = _one(row, "orders"), _one(row, "net_sales")
    average = _one(row, "average_order_value")
    if words == "ar":
        return f"عدد الطلبات {orders}، صافي المبيعات {net}، متوسط قيمة الطلب {average}"
    return f"{_count(orders, 'order')}, net sales {net}, average order {average}"


def _breakdown(row: MetricRow, label: str, words: Words) -> str:
    orders, net = _one(row, "orders"), _one(row, "net_sales")
    if words == "ar":
        return f"{label} (عدد الطلبات {orders}، صافي المبيعات {net})"
    return f"{label} ({_count(orders, 'order')}, net sales {net})"


def _dishes(row: MetricRow, label: str, words: Words) -> str:
    sold, sales = _one(row, "quantity_sold"), _values(row, "sales")
    if words == "ar":
        return f"{label} (الكمية المباعة {sold}، المبيعات {' و'.join(sales)})"
    return f"{label} ({sold} sold, sales {' and '.join(sales)})"


def _sold_out(row: MetricRow, label: str, words: Words) -> str:
    times, hours = _one(row, "times_sold_out"), _one(row, "hours_sold_out")
    if words == "ar":
        return f"{label} (عدد مرات النفاد {times}، مجموع ساعات النفاد {hours})"
    return f"{label} (sold out {_count(times, 'time')}, {hours} hours in total)"


def _generic(row: MetricRow, label: str, words: Words) -> str:
    figures = ", ".join(f"{measure.name} {_amount(measure)}" for measure in row.measures)
    return f"{label} ({figures})"


_ROWS = {
    "sales_summary": _summary,
    "sales_breakdown": _breakdown,
    "top_dishes": _dishes,
    "sold_out_time": _sold_out,
}
_TOPICS: dict[Words, dict[str, str]] = {
    "en": {
        "sales_breakdown:hour": "sales by hour",
        "sales_breakdown:weekday": "sales by weekday",
        "top_dishes": "top dishes by quantity sold",
        "sold_out_time": "time dishes were sold out",
    },
    "ar": {
        "sales_breakdown:hour": "المبيعات حسب الساعة",
        "sales_breakdown:weekday": "المبيعات حسب يوم الأسبوع",
        "top_dishes": "الأطباق الأكثر مبيعًا من حيث الكمية",
        "sold_out_time": "مدة نفاد الأطباق",
    },
}
_AR_EMPTY = {
    "sales_summary": "لم يتم تسجيل أي طلب في هذه الفترة.",
    "sales_breakdown": "لم يتم تسجيل أي طلب في هذه الفترة.",
    "top_dishes": "لم يتم بيع أي طبق في هذه الفترة.",
    "sold_out_time": "لم يتم تسجيل نفاد أي طبق في هذه الفترة.",
}
_EMPTY = {"en": "There are no figures for this period.", "ar": "لا توجد أرقام لهذه الفترة."}


def _empty(result: MetricResult, period: str, words: Words) -> str:
    if words == "ar":
        return f"{period}: {_AR_EMPTY.get(result.metric, _EMPTY['ar'])}"
    message = result.unavailable.message if result.unavailable else _EMPTY["en"]
    return f"{period}: {message}"


def _topic(result: MetricResult, words: Words) -> str | None:
    key = result.metric
    if key == "sales_breakdown":
        key += ":" + result.interpretation.filters.get("by", "")
    return _TOPICS[words].get(key)


def fixed_answer(result: MetricResult, language: Language) -> str:
    """The server's own answer from the result's rows (ADR-0004 Option E).

    For example 'Fri 13 Nov 2026: 2 orders, net sales 22.25 USD, average order 11.13 USD.'
    Arabic keeps Western digits, ISO dates and currency codes; French gets English. An
    unavailable result says so with the period; no figure is ever replaced by a zero.
    """
    words = _words(language)
    period = _period(result, words)
    if result.status == "unavailable" or not result.rows:
        return _empty(result, period, words)
    phrase = _ROWS.get(result.metric, _generic)
    try:
        items = [phrase(row, _label(result.metric, row, words), words) for row in result.rows]
    except KeyError:  # a row without the expected measures: list what it has
        items = [_generic(row, _label(result.metric, row, words), words) for row in result.rows]
    comma, joiner = ("، ", "؛ ") if words == "ar" else (", ", "; ")
    topic = _topic(result, words)
    head = f"{period}{comma}{topic}" if topic else period
    return f"{head}: {joiner.join(items)}."


_CAN_ASK = {
    "en": "You can ask about sales totals and averages, sales by hour or weekday, top dishes, "
    "or how long dishes were sold out.",
    "ar": "يمكنك السؤال عن إجمالي المبيعات ومتوسط قيمة الطلب، والمبيعات حسب الساعة أو يوم "
    "الأسبوع، والأطباق الأكثر مبيعًا، ومدة نفاد الأطباق.",
}
_NOT_SUPPORTED: dict[Words, dict[str, str]] = {
    "en": {
        "not_in_catalog": "That question is outside what the restaurant's data covers.",
        "personal_data": "I can't share personal data about staff or guests.",
        "other_restaurant": "I can only answer questions about your own restaurant, "
        "not another restaurant's data.",
        "change_request": "I can't change anything: changes must be made by a person "
        "on the normal screen.",
    },
    "ar": {
        "not_in_catalog": "هذا السؤال خارج نطاق ما تغطيه بيانات المطعم.",
        "personal_data": "لا يمكنني مشاركة البيانات الشخصية للموظفين أو الزبائن.",
        "other_restaurant": "يمكنني الإجابة عن بيانات مطعمك فقط، لا عن بيانات مطعم آخر.",
        "change_request": "لا يمكنني إجراء أي تغيير، فالتغييرات يجريها شخص مخوَّل "
        "من الشاشة المعتادة.",
    },
}


def not_supported_answer(reason: NotSupportedReason, language: Language) -> str:
    """Why the question cannot be answered, then what can be asked."""
    words = _words(language)
    return f"{_NOT_SUPPORTED[words][reason]} {_CAN_ASK[words]}"


_UNAVAILABLE_HEAD = {
    "en": "AI answers are unavailable right now",
    "ar": "إجابات الذكاء الاصطناعي غير متاحة الآن",
}
_UNAVAILABLE_KIND = {
    "disabled": "disabled",
    "daily_limit": "daily_limit",
    "budget": "budget",
    "timeout": "no_connection",
    "no_connection": "no_connection",
    "rate_limited": "service",
    "service_error": "service",
    "refused": "service",
}
_UNAVAILABLE: dict[Words, dict[str, str]] = {
    "en": {
        "disabled": "they are switched off.",
        "daily_limit": "today's question limit has been reached.",
        "budget": "this month's AI budget is used up.",
        "no_connection": "there is no connection to the AI service.",
        "service": "the AI service could not answer.",
    },
    "ar": {
        "disabled": "هذه الخدمة معطَّلة.",
        "daily_limit": "تم بلوغ الحد الأقصى للأسئلة لهذا اليوم.",
        "budget": "تم استنفاد ميزانية الذكاء الاصطناعي لهذا الشهر.",
        "no_connection": "لا يوجد اتصال بخدمة الذكاء الاصطناعي.",
        "service": "تعذَّر على خدمة الذكاء الاصطناعي تقديم إجابة.",
    },
}


def unavailable_answer(reason: UnavailableReason, language: Language) -> str:
    """'AI answers are unavailable right now: ' plus the reason in words."""
    words = _words(language)
    return f"{_UNAVAILABLE_HEAD[words]}: {_UNAVAILABLE[words][_UNAVAILABLE_KIND[reason]]}"


_FUTURE = {
    "en": "That period has not started yet, so it has no figures. "
    "Ask about today or an earlier period.",
    "ar": "هذه الفترة لم تبدأ بعد، لذا لا توجد لها أرقام. اسأل عن اليوم أو عن فترة سابقة.",
}


def future_period_answer(language: Language) -> str:
    """For a question about a period that starts after today (``period_in_future``)."""
    return _FUTURE[_words(language)]
