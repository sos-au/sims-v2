"""Calendar dates explicitly identified by dated EOI availability prompts."""

import calendar
import re
from datetime import date

_MONTHS = {name.casefold(): i for i, name in enumerate(calendar.month_name) if i}
_MONTH = "|".join(_MONTHS)
_DATE_OR_PERIOD = re.compile(
    rf"(?:(?P<weekday>Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+)?"
    rf"(?P<first>[0-9]{{1,2}})\s*(?P<first_month>{_MONTH})?"
    rf"(?:\s*[–—-]\s*(?P<last>[0-9]{{1,2}})\s*(?P<last_month>{_MONTH}))?"
    r"\s+(?P<year>[0-9]{4})",
    re.IGNORECASE,
)
_QUESTION = re.compile(r"^are you available (?:on|for)\s+(.+?)\s*\?$", re.I)
_WEEK = re.compile(r"^tour week\s*[-–—:]\s*", re.I)
_DATE_HINT = re.compile(
    rf"\b(?:{_MONTH}|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|tour week|"
    r"\d{4})\b",
    re.I,
)


def date_period(label: str) -> tuple[date, date] | None:
    value = _WEEK.sub("", label.strip()).strip()
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            day = date.fromisoformat(value)
            return day, day
        match = _DATE_OR_PERIOD.fullmatch(value)
        if not match:
            return None
        month = match["first_month"] or match["last_month"]
        if not month:
            return None
        year = int(match["year"])
        first = date(year, _MONTHS[month.casefold()], int(match["first"]))
        end = (
            date(year, _MONTHS[match["last_month"].casefold()], int(match["last"]))
            if match["last"]
            else first
        )
        if first > end or (
            match["weekday"]
            and calendar.day_name[first.weekday()].lower() != match["weekday"].lower()
        ):
            return None
        return first, end
    except ValueError:
        return None


def question_label(prompt: str) -> str | None:
    match = _QUESTION.fullmatch(prompt.strip())
    return match.group(1) if match and _DATE_HINT.search(match.group(1)) else None
