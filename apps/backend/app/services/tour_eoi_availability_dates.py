"""Dated EOI availability shared by the allocation roster and its review workbook."""

import re
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy.orm import load_only
from sqlmodel import Session, col, select

from app.core.config import Settings
from app.models.seva_area import Event
from app.models.tour_allocation import TourAllocationCandidate
from app.models.tour_eoi import TourEoiQuestion, TourEoiSubmission
from app.services.tour_allocation_candidates import current_source_filter
from app.services.tour_eoi_calendar import date_period, question_label

FormKey = tuple[str, str, str]
QuestionDays = dict[str, list[date]]


def event_window(event: Event) -> tuple[date, date] | None:
    start, end = event.start_date, event.end_date
    if start:
        return start, end or date(start.year, 12, 31)
    if end:
        return date(end.year, 1, 1), end
    years = set(re.findall(r"\b(?:19|20)\d{2}\b", event.name))
    if len(years) != 1:
        return None
    year = int(years.pop())
    return date(year, 1, 1), date(year, 12, 31)


def form_question_days(
    db: Session, forms: set[FormKey], window: tuple[date, date]
) -> dict[FormKey, QuestionDays]:
    if not forms:
        return {}
    start, end = window
    results: dict[FormKey, QuestionDays] = defaultdict(dict)
    questions = db.exec(
        select(TourEoiQuestion).where(
            col(TourEoiQuestion.location_slug).in_({slug for _, slug, _ in forms}),
            col(TourEoiQuestion.active).is_(True),
            TourEoiQuestion.question_type == "yes_no",
        )
    )
    for q in questions:
        if not q.location_slug:
            continue
        key = (q.centre_id, q.location_slug, q.form_id)
        if key not in forms or not (label := question_label(q.prompt)):
            continue
        if not (period := date_period(label)):
            continue
        lo, hi = max(start, period[0]), min(end, period[1])
        if lo <= hi:
            results[key][q.remote_id] = [lo + timedelta(days=i) for i in range((hi - lo).days + 1)]
    return results


def offered_dates(questions: dict[FormKey, QuestionDays]) -> list[date]:
    return sorted({d for form in questions.values() for dates in form.values() for d in dates})


def source_days(sub: TourEoiSubmission, questions: QuestionDays) -> dict[date, bool | None]:
    days: dict[date, bool | None] = {}
    for question, dates in questions.items():
        answer = (sub.answers or {}).get(question)
        flag = answer.strip().casefold() if isinstance(answer, str) else ""
        yes = answer is True or flag == "yes"
        no = answer is False or flag == "no"
        for day in dates:
            # All-dates EOIs deliberately omit the conditional per-day questionnaire.
            days.setdefault(day, True if sub.availability == "yes" else None)
            if no:
                days[day] = False
            elif yes and days[day] is not False:
                days[day] = True
    # A recorded unavailability always overrides a yes. An unrecognised exclusion
    # prevents positive assumptions, but never turns an unknown date into "No".
    for label in sub.unavailable_dates or []:
        period = date_period(label)
        for day in days:
            if period and period[0] <= day <= period[1]:
                days[day] = False
            elif not period and days[day] is True:
                days[day] = None
    return days


def enrich_candidate_dates(
    db: Session, people: list[TourAllocationCandidate], event: Event, config: Settings
) -> list[date]:
    """Resolve only the EOI identities already visible in this host's workspace."""
    window = event_window(event)
    if not people or not window:
        return []
    submissions: list[tuple[TourAllocationCandidate, TourEoiSubmission, FormKey]] = []
    sub = TourEoiSubmission
    for i in range(0, len(people), 500):
        batch = {p.submission_id: p for p in people[i : i + 500]}
        for s in db.exec(
            select(sub)
            .options(
                load_only(
                    col(sub.id),
                    col(sub.centre_id),
                    col(sub.location_slug),
                    col(sub.form_id),
                    col(sub.identity_mode),
                    col(sub.availability),
                    col(sub.answers),
                    col(sub.unavailable_dates),
                )
            )
            .where(
                col(sub.id).in_(batch),
                current_source_filter(config),
                col(sub.access_active).is_(True),
                col(sub.availability).in_(("yes", "partial")),
            )
        ):
            person = batch[s.id]
            if s.location_slug and (s.location_slug, s.identity_mode) == (
                person.source_location_slug,
                person.identity_mode,
            ):
                submissions.append((person, s, (s.centre_id, s.location_slug, s.form_id)))
    questions = form_question_days(db, {key for _, _, key in submissions}, window)
    for person, s, key in submissions:
        days = source_days(s, questions.get(key, {}))
        person.available_dates = sorted(day for day, available in days.items() if available)
    return offered_dates(questions)
