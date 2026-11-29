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
from decimal import Decimal
from typing import Literal, NamedTuple

from app.insights.change import MIN_CHANGE_PERCENT, MIN_ORDERS, SMALL_CHANGE, TOO_FEW_ORDERS
from app.insights.periods import (
    COMPARE_DAYS_BEFORE,
    COMPARE_SAME_DAYS,
    COMPARE_SAME_TIME,
    COMPARE_SAME_WEEKDAY,
    DEFAULT_PERIOD,
    show,
)
from app.schemas.ask import (
    Language,
    MissingData,
    NotSupportedReason,
    UnavailableReason,
    is_recorded,
)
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


def _span(start: date, end: date, words: Words) -> str:
    """'Fri 13 Nov 2026' or 'Mon 9 Nov 2026 to Sun 15 Nov 2026'; Arabic uses ISO dates."""
    if words == "ar":
        if start == end:
            return f"يوم {_day(start, words)}"
        return f"الفترة من {_day(start, words)} إلى {_day(end, words)}"
    return _day(start, words) if start == end else f"{_day(start, words)} to {_day(end, words)}"


def _period(result: MetricResult, words: Words) -> str:
    return _span(
        result.interpretation.period.start_date, result.interpretation.period.end_date, words
    )


def _compared(value: str, words: Words) -> str | None:
    """sales_change's 'compared_with' filter ('2026-11-09..2026-11-15') in words."""
    start, _, end = value.partition("..")
    try:
        return _span(date.fromisoformat(start), date.fromisoformat(end or start), words)
    except ValueError:
        return None


def _head(result: MetricResult, words: Words) -> str:
    """The period, and for sales_change the period it is compared with."""
    period, compared = _period(result, words), result.interpretation.filters.get("compared_with")
    other = _compared(compared, words) if result.metric == "sales_change" and compared else None
    if other is None:
        return period
    return f"{period} مقارنةً ب{other}" if words == "ar" else f"{period} compared with {other}"


_AR_CHANGE_LABELS = {
    "total": "صافي المبيعات",
    "discounts": "الخصومات",
    "channel:dine_in": "طلبات داخل المطعم",
    "channel:takeaway": "طلبات سفري",
}


def _group(row: MetricRow) -> str:
    """A sales_change row's split: total, channel, hour, dish or discounts (never its id)."""
    return (row.key or "").split(":")[0]


def _label(metric: str, row: MetricRow, words: Words) -> str:
    """Weekday, channel and total rows are translated for Arabic; hours and dish names are
    shown as stored."""
    if words == "ar" and metric == "sales_breakdown":
        return _AR_WEEKDAYS.get(row.label.lower(), row.label)
    if words == "ar" and metric == "sales_change":
        key = (row.key or "").rpartition(":")[0]
        return _AR_CHANGE_LABELS.get(key, _AR_CHANGE_LABELS.get(_group(row), row.label))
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
    the dates); ``filters`` (server-set options such as channel, by, limit; a value holding a
    digit, such as the top-dishes limit, is given as ``value`` and ``placeholder`` too, so the
    model never writes it as a bare number); and ``rows``, each with ``label`` (placeholder),
    ``label_text`` (an hour, weekday, currency or dish name) and ``measures`` (``name``,
    ``placeholder``, ``value``, ``unit``); sales_change rows also give their ``group``
    (total, channel, hour, dish or discounts), and its ``compared_with`` filter is shown as
    dates in words. Signed figures keep their sign in the placeholder value. It never holds
    the restaurant id or name, row keys, evidence or record ids, notes, defaults or the
    period description. Placeholder
    names are ``period``, ``filter.{name}``, ``r{i}.label`` and ``r{i}.{measure}`` with rows
    numbered from 1 (unique per row, see ``_keys``); the model writes them as ``{{name}}``.
    Values are in ``language`` (Arabic: weekday names and ISO dates).
    """
    words = _words(language)
    values = {"period": _period(result, words)}
    filters: dict[str, str | dict[str, str]] = {}
    for key, value in result.interpretation.filters.items():
        if any(char.isdigit() for char in value):
            shown = (key == "compared_with" and _compared(value, words)) or value
            values[f"filter.{key}"] = shown
            filters[key] = {"value": shown, "placeholder": _wrap(f"filter.{key}")}
        else:
            filters[key] = value
    rows = []
    for number, row in enumerate(result.rows, start=1):
        label = _label(result.metric, row, words)
        values[f"r{number}.label"] = label
        group = {"group": _group(row)} if result.metric == "sales_change" else {}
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
        rows.append(
            {"label": _wrap(f"r{number}.label"), "label_text": label, **group, "measures": measures}
        )
    facts = {
        "metric": result.metric,
        "period": _wrap("period"),
        "filters": filters,
        "rows": rows,
    }
    return ModelView(json.dumps(facts, ensure_ascii=False, separators=(",", ":")), values)


def _ascii(number: str) -> str:
    """'٢٠٢٦-١١-١٣' -> '2026-11-13'; the Arabic decimal and thousands signs become '.' ','."""
    return "".join(
        str(unicodedata.decimal(char)) if char.isdecimal() else _ASCII.get(char, char)
        for char in number
    )


def _numbers(text: str) -> list[str]:
    """Every whole number (a date, time or decimal is one), as ASCII, plus signs like '½'."""
    numbers = [_ascii(number) for number in _NUMBER.findall(text)]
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


def check(text: str, placeholders: Collection[str]) -> bool:
    """True when the model's wording may be shown once filled (ADR-0004 Rule 4).

    Rejects empty text, text over ``MAX_ANSWER_LENGTH`` characters, any invisible format
    character (zero-width spaces and joiners, direction marks: they can hide what separates
    figures or reorder digits), any ``{{...}}`` not in ``placeholders``, stray braces, a
    placeholder that would run into a digit, another placeholder, a separator or a sign
    (see ``_joined``), and any number (ASCII, Arabic-Indic or other digits) outside
    placeholders. No bare number is allowed, not even a filter value such as the top-dishes
    limit (it has its own placeholder) or one the owner typed: the model could present it
    as a computed figure. Numbers written as words are not detected.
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
    return not _numbers(marked)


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


def _signed(amount: str) -> str:
    """'+150.00 USD' for a rise; a fall already reads '-150.00 USD'; zero stays bare."""
    number = amount.split(" ")[0]
    return amount if number.startswith("-") or not number.strip("0.") else f"+{amount}"


# went from, comma, no single cause, main contributors, joiner, "of the change",
# moving the other way, a share above 100%
_CHANGE_TEXT: dict[Words, tuple[str, ...]] = {
    "en": (
        "net sales went from {} to {} ({})",
        ", ",
        "; the data does not show a single cause for the change",
        ". Main contributors ",
        "; ",
        " of the change",
        ", moving the other way ",
        ". A share above 100% means other parts moved the other way",
    ),
    "ar": (
        "تغيّر صافي المبيعات من {} إلى {} ({})",
        "، ",
        "، ولا تُظهر البيانات سببًا واحدًا لهذا التغيّر",
        "، وأبرز العوامل المساهمة في التغيّر ",
        "؛ ",
        " من التغيّر",
        "، وفي الاتجاه المعاكس ",
        ". النسبة التي تتجاوز 100% تعني أن أجزاء أخرى تحرّكت في الاتجاه المعاكس",
    ),
}
# Each split adds up to the whole change on its own, so shares are given per split.
_SPLITS: dict[Words, dict[str, str]] = {
    "en": {"channel": "by channel: ", "hour": "by time of day: ", "dish": "by dish: "},
    "ar": {"channel": "حسب القناة: ", "hour": "حسب الوقت: ", "dish": "حسب الطبق: "},
}


def _change(rows: list[MetricRow], words: Words) -> str:
    """One currency of sales_change: its total row, then its contributor rows per split
    (those moving with the change, then any large one moving against it), if any."""
    went, comma, no_cause, main, joiner, of_change, against, over = _CHANGE_TEXT[words]
    total, parts = rows[0], rows[1:]
    percent = [measure.value for measure in total.measures if measure.name == "change_percent"]
    moved = [_signed(_one(total, "change")), *(f"{_signed(value)}%" for value in percent)]
    text = went.format(_one(total, "before"), _one(total, "after"), comma.join(moved))
    if not parts:
        return text + no_cause
    splits: dict[str, list[list[str]]] = {}
    for row in parts:
        share = _one(row, "share_of_change_percent")
        named = (
            f"{_label('sales_change', row, words)} {_signed(_one(row, 'change'))} "
            f"({share}%{'' if splits else of_change})"
        )
        group = "dish" if _group(row) == "discounts" else _group(row)
        sides = splits.setdefault(group, [[], []])
        sides[share.startswith("-")].append(named)
    said = [
        _SPLITS[words][group] + comma.join(same) + (against + comma.join(other) if other else "")
        for group, (same, other) in splits.items()
    ]
    above = any(Decimal(_one(row, "share_of_change_percent")) > 100 for row in parts)
    return text + main + joiner.join(said) + (over if above else "")


def _changes(result: MetricResult, head: str, words: Words) -> str:
    """sales_change in fixed sentences, one per currency (never added together)."""
    groups: list[list[MetricRow]] = []
    for row in result.rows:
        if _group(row) == "total" or not groups:
            groups.append([])
        groups[-1].append(row)
    sentences = [_change(rows, words) for rows in groups]
    if words == "en":
        sentences[1:] = [text[0].upper() + text[1:] for text in sentences[1:]]
    return f"{head}: {'. '.join(sentences)}."


_MEASURED_TOPICS = {
    "food_cost": (
        "Ingredient cost of sold dishes",
        "تكلفة مكوّنات الأطباق المباعة",
        "Coût des ingrédients des plats vendus",
    ),
    "waiting_time": (
        "Average wait from ordering to service",
        "متوسط الانتظار من الطلب حتى التقديم",
        "Attente moyenne entre la commande et le service",
    ),
    "waste": (
        "Food waste is not recorded yet.",
        "لم يبدأ تسجيل هدر الطعام بعد.",
        "Le gaspillage alimentaire n’est pas encore enregistré.",
    ),
}


_MEASURED_REASONS = {
    TOO_FEW_ORDERS: (
        f"One of the periods has fewer than {MIN_ORDERS} orders in the recorded data.",
        f"تحتوي إحدى الفترتين على أقل من {MIN_ORDERS} طلبات في البيانات المسجلة.",
        f"L'une des périodes compte moins de {MIN_ORDERS} commandes dans les données enregistrées.",
    ),
    SMALL_CHANGE: (
        f"The change is below {MIN_CHANGE_PERCENT}%.",
        f"التغيّر أقل من {MIN_CHANGE_PERCENT}٪.",
        f"La variation est inférieure à {MIN_CHANGE_PERCENT} %.",
    ),
    "no earlier ingredient cost to compare with": (
        "The earlier period has no ingredient cost to compare with.",
        "لا توجد تكلفة مكوّنات في الفترة السابقة لإجراء المقارنة.",
        "La période précédente ne présente aucun coût d'ingrédients à comparer.",
    ),
    "the change rounds to zero minutes": (
        "The change rounds to zero minutes.",
        "التغيّر بعد التقريب يساوي صفر دقيقة.",
        "La variation arrondie est de zéro minute.",
    ),
}


def _measured_comparison(result: MetricResult, language: Language) -> str:
    """Use recorded amounts and stable wording for operational comparisons."""
    index = ("en", "ar", "fr").index(language)
    interpretation = result.interpretation
    figure = interpretation.filters["figure"]
    topic = _MEASURED_TOPICS[figure][index]
    period = interpretation.period
    previous = interpretation.filters.get("compared_with", "")
    compared = ("compared with", "مقارنةً بـ", "par rapport à")[index]
    head = f"{period.start_date}–{period.end_date} {compared} {previous.replace('..', '–')}"
    if not result.rows:
        if figure == "waste":
            return f"{head}. {topic}"
        missing = (
            "The recorded data is insufficient to compare both periods.",
            "البيانات المسجّلة غير كافية لمقارنة الفترتين.",
            "Les données enregistrées sont insuffisantes pour comparer les deux périodes.",
        )[index]
        return f"{head}. {topic}. {missing}"

    minutes = ("min", "دقيقة", "min")[index]

    def change_amount(row: MetricRow, name: str) -> str:
        measure = next(measure for measure in row.measures if measure.name == name)
        return f"{measure.value} {minutes if measure.unit == 'minutes' else measure.unit}"

    totals = [
        f"{change_amount(row, 'before')} → {change_amount(row, 'after')}"
        for row in result.rows
        if _group(row) == "total"
    ]
    amounts = [
        f"{row.label} ({change_amount(row, 'change')})"
        for row in result.rows
        if _group(row) != "total"
    ]
    text = f"{head}. {topic} — {', '.join(totals)}."
    if amounts:
        contributors = ("Main contributors", "أبرز العوامل", "Principaux contributeurs")[index]
        return f"{text} {contributors} — {', '.join(amounts)}."
    for note in interpretation.notes:
        if note in _MEASURED_REASONS:
            return f"{text} {_MEASURED_REASONS[note][index]}"
    unclear = (
        "The data does not identify a clear contributor.",
        "البيانات لا تحدّد عاملاً واضحاً.",
        "Les données ne font ressortir aucun contributeur clair.",
    )[index]
    return f"{text} {unclear}"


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
        "sales_change": "change in net sales",
    },
    "ar": {
        "sales_breakdown:hour": "المبيعات حسب الساعة",
        "sales_breakdown:weekday": "المبيعات حسب يوم الأسبوع",
        "top_dishes": "الأطباق الأكثر مبيعًا من حيث الكمية",
        "sold_out_time": "مدة نفاد الأطباق",
        "sales_change": "تغيّر صافي المبيعات",
    },
}
_AR_EMPTY = {
    "sales_summary": "لم يتم تسجيل أي طلب في هذه الفترة.",
    "sales_breakdown": "لم يتم تسجيل أي طلب في هذه الفترة.",
    "top_dishes": "لم يتم بيع أي طبق في هذه الفترة.",
    "sold_out_time": "لم يتم تسجيل نفاد أي طبق في هذه الفترة.",
    "sales_change": "لم يتم تسجيل أي طلب في أيٍّ من الفترتين.",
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
    if result.metric == "operating_change":
        return _measured_comparison(result, language)
    words = _words(language)
    period = _head(result, words)
    if result.status == "unavailable" or not result.rows:
        return _empty(result, period, words)
    if result.metric == "sales_change":
        try:
            return _changes(result, period, words)
        except KeyError:  # rows without the expected measures: listed generically below
            pass
    phrase = _ROWS.get(result.metric, _generic)
    try:
        items = [phrase(row, _label(result.metric, row, words), words) for row in result.rows]
    except KeyError:  # a row without the expected measures: list what it has
        items = [_generic(row, _label(result.metric, row, words), words) for row in result.rows]
    comma, joiner = ("، ", "؛ ") if words == "ar" else (", ", "; ")
    topic = _topic(result, words)
    head = f"{period}{comma}{topic}" if topic else period
    return f"{head}: {joiner.join(items)}."


def _filters(filters: Mapping[str, str], words: Words) -> str:
    listed = ", ".join(f"{name} {value}" for name, value in filters.items())
    if words == "ar":
        return f"المرشحات: {listed}" if listed else "بدون مرشحات"
    return f"filters: {listed}" if listed else "no filters"


_AR_DEFAULT_PERIOD = "لم تُحدَّد فترة، فاستُخدمت آخر 7 أيام عمل كاملة."
# Each default the server can apply, in Arabic; a default without one is shown as written.
_AR_DEFAULTS = {
    DEFAULT_PERIOD: _AR_DEFAULT_PERIOD,
    COMPARE_SAME_WEEKDAY: "لم تُحدَّد فترة للمقارنة، فاستُخدم اليوم نفسه من الأسبوع السابق.",
    COMPARE_DAYS_BEFORE: "لم تُحدَّد فترة للمقارنة، فاستُخدم العدد نفسه من أيام العمل "
    "السابقة لها مباشرةً.",
    COMPARE_SAME_TIME: "اليوم لم ينتهِ بعد، لذا احتُسبت الفترتان للمدة نفسها حتى الآن.",
    COMPARE_SAME_DAYS: "الشهران مختلفان في عدد الأيام، لذا احتُسب كلاهما للعدد نفسه من "
    "الأيام بدءًا من اليوم الأول.",
}


def basis(result: MetricResult, language: Language) -> str:
    """What an answer covers, from the server's interpretation (SCRUM-65 AC1 and AC2):
    the branch, the period as dates with how it was read, the filters and any default used.
    Added to every answered response whoever worded the text; never sent to the model.
    """
    words, meaning = _words(language), result.interpretation
    if words == "ar":
        text = (
            f"الفرع: {meaning.restaurant_name}؛ الفترة: {_period(result, words)} (يوم العمل من "
            f"04:00 إلى 04:00 بتوقيت {meaning.timezone})؛ {_filters(meaning.filters, words)}."
        )
        said = [_AR_DEFAULTS.get(default, default) for default in meaning.defaults_applied]
        return " ".join([text, *said])
    text = (
        f"Based on {meaning.restaurant_name}, {meaning.period.description}; "
        f"{_filters(meaning.filters, words)}."
    )
    return " ".join([text, *meaning.defaults_applied])


def future_basis(
    branch: str,
    start: date,
    end: date,
    today: date,
    filters: Mapping[str, str],
    language: Language,
) -> str:
    """``basis`` for a period that starts after today: what was asked, for which branch."""
    words = _words(language)
    asked = _day(start, words) if start == end else f"{_day(start, words)} - {_day(end, words)}"
    if words == "ar":
        return (
            f"الفرع: {branch}؛ الفترة المطلوبة: {asked}؛ تاريخ يوم العمل اليوم: "
            f"{_day(today, words)}؛ {_filters(filters, words)}."
        )
    return (
        f"Asked about {asked} for {branch}; today's business date is {_day(today, words)}; "
        f"{_filters(filters, words)}."
    )


_CAN_ASK = {
    "en": "You can ask about sales totals and averages, sales by hour or weekday, top dishes, "
    "how long dishes were sold out, or why sales changed.",
    "ar": "يمكنك السؤال عن إجمالي المبيعات ومتوسط قيمة الطلب، والمبيعات حسب الساعة أو يوم "
    "الأسبوع، والأطباق الأكثر مبيعًا، ومدة نفاد الأطباق، وسبب تغيّر المبيعات.",
}
_NOT_SUPPORTED: dict[Words, dict[str, str]] = {
    "en": {
        "not_in_catalog": "That question is outside what the restaurant's data covers.",
        "personal_data": "I can't share personal data about staff or guests.",
        "other_restaurant": "I can only answer questions about your own restaurant, "
        "not another restaurant's data.",
        "change_request": "I can't change anything: changes must be made by a person "
        "on the normal screen.",
        "not_understood": "I couldn't work out which figures you mean. Try naming the "
        "figure and the period.",
    },
    "ar": {
        "not_in_catalog": "هذا السؤال خارج نطاق ما تغطيه بيانات المطعم.",
        "personal_data": "لا يمكنني مشاركة البيانات الشخصية للموظفين أو الزبائن.",
        "other_restaurant": "يمكنني الإجابة عن بيانات مطعمك فقط، لا عن بيانات مطعم آخر.",
        "change_request": "لا يمكنني إجراء أي تغيير، فالتغييرات يجريها شخص مخوَّل "
        "من الشاشة المعتادة.",
        "not_understood": "لم أتمكن من تحديد الأرقام التي تقصدها. حاول ذكر الرقم والفترة.",
    },
}


# What a not_in_catalog question needs (SCRUM-66 AC3); `other` keeps the general sentence.
_MISSING: dict[Words, dict[str, str]] = {
    "en": {
        "food_cost": "food costs",
        "stock": "stock levels and movements",
        "payments": "payment methods and tips",
        "discount_reasons": "discounts by reason",
        "kitchen_times": "kitchen preparation times",
        "guest_feedback": "guest reviews or complaints",
        "reservations": "reservation records",
        "labour": "staff hours, labour cost or payroll",
        "delivery_platforms": "delivery-app orders, fees or commissions",
        "weather_events": "weather or local event data",
        "competitor_prices": "competitors' prices",
        "marketing": "marketing campaigns",
    },
    "ar": {
        "food_cost": "تكاليف الطعام والمكوّنات",
        "stock": "مستويات المخزون وحركته",
        "payments": "طرق الدفع والإكراميات",
        "discount_reasons": "الخصومات موزّعة حسب السبب",
        "kitchen_times": "أوقات التحضير في المطبخ",
        "guest_feedback": "تقييمات الزبائن أو شكاواهم",
        "reservations": "سجلّات الحجوزات",
        "labour": "ساعات عمل الموظفين أو تكلفة العمالة أو الرواتب",
        "delivery_platforms": "طلبات تطبيقات التوصيل أو رسومها أو عمولاتها",
        "weather_events": "معلومات عن الطقس أو المناسبات المحلية",
        "competitor_prices": "أسعار المنافسين",
        "marketing": "الحملات التسويقية",
    },
}
_MISSING_SENTENCE: dict[Words, dict[bool, str]] = {
    "en": {
        True: "That needs {data}: the system records them, but I can't answer questions "
        "about them yet.",
        False: "That needs {data}, which the system does not record.",
    },
    "ar": {
        True: "يتطلب ذلك {data}، وهي بيانات يسجّلها النظام، لكن لا يمكنني الإجابة عن "
        "الأسئلة المتعلقة بها حتى الآن.",
        False: "يتطلب ذلك {data}، وهي بيانات لا يسجّلها النظام.",
    },
}


def not_supported_answer(
    reason: NotSupportedReason, language: Language, missing: MissingData | None = None
) -> str:
    """Why the question cannot be answered, then what can be asked. With ``not_in_catalog``
    and a ``missing`` kind other than ``other``, the reason names the data that is missing.
    """
    words = _words(language)
    head = _NOT_SUPPORTED[words][reason]
    if reason == "not_in_catalog" and missing in _MISSING[words]:
        sentence = _MISSING_SENTENCE[words][is_recorded(missing)]
        head = sentence.format(data=_MISSING[words][missing])
    return f"{head} {_CAN_ASK[words]}"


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
