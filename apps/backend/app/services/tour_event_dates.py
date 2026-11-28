"""Resolve explicit EOI answers to calendar days. Unknown evidence is not availability."""

from collections.abc import Iterable
from datetime import date

from app.models.tour_eoi import TourEoiQuestion, TourEoiSubmission
from app.services.tour_eoi_calendar import date_period, question_label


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
        label = question_label(question.prompt)
        if label is None:
            continue
        has_dated_questions = True
        if period := date_period(label):
            catalogue.update(d for d in dates if period[0] <= d <= period[1])
        answer = (submission.answers or {}).get(question.remote_id)
        if answer is True or answer is False or answer in ("Yes", "No", "yes", "no"):
            labels.append((label, answer is True or str(answer).casefold() == "yes"))
    for label, available in labels:
        period = date_period(label)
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
