"""Resolve explicit EOI answers to calendar days. Unknown evidence is not availability."""

import calendar
import re
from collections.abc import Iterable
from datetime import date

from app.models.tour_eoi import TourEoiQuestion, TourEoiSubmission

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


def _period(label: str) -> tuple[date, date] | None:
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


def day_exclusions(
    submission: TourEoiSubmission, questions: Iterable[TourEoiQuestion], dates: list[date]
) -> dict[date, str]:
    """Only current date questions for this exact form/source are supplied by the caller."""
    yes: set[date] = set()
    no: set[date] = set()
    catalogue: set[date] = set()
    has_dated_questions = False
    labels = [(label, False) for label in submission.unavailable_dates or []]
    for question in questions:
        m = _QUESTION.fullmatch(question.prompt.strip())
        if not m or not _DATE_HINT.search(m.group(1)):
            continue
        has_dated_questions = True
        if period := _period(m.group(1)):
            catalogue.update(d for d in dates if period[0] <= d <= period[1])
        answer = (submission.answers or {}).get(question.remote_id)
        if answer is True or answer is False or answer in ("Yes", "No", "yes", "no"):
            labels.append((m.group(1), answer is True or str(answer).casefold() == "yes"))
    for label, available in labels:
        period = _period(label)
        if period is None:
            if not available:
                return dict.fromkeys(
                    dates, "Unavailable dates could not be interpreted; review the EOI."
                )
            continue
        (yes if available else no).update(d for d in dates if period[0] <= d <= period[1])
    result = {}
    for day in dates:
        if day in no:
            result[day] = "The applicant marked this date unavailable."
        elif has_dated_questions and day not in catalogue and submission.availability == "yes":
            result[day] = "This date is not among the dates on this EOI form."
        elif submission.availability != "yes" and day not in yes:
            result[day] = "No confirmed availability for this date."
    return result
