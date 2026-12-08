"""Permission-scoped, read-only data for the event's availability review workbook."""

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from fastapi import HTTPException
from sqlmodel import Session, col, select

from app.core.config import Settings
from app.core.time import centre_today
from app.models.family import Family, FamilySangat
from app.models.sangat import Sangat
from app.models.seva_area import Event
from app.models.sevadar import Sevadar
from app.models.tour_eoi import TourEoiQuestion, TourEoiSubmission
from app.services import tour_allocation as plans
from app.services.auth import EffectiveAccess
from app.services.tour_allocation_candidates import Destination, current_source_filter
from app.services.tour_eoi_calendar import date_period, question_label

FormKey = tuple[str, str, str]
QuestionDays = dict[str, list[date]]


@dataclass
class AvailabilityRow:
    allocation_id: str
    version: int
    locked: tuple[str, ...]
    days: dict[date, bool | None]
    reviewed: dict[str, bool] | None
    area_id: str
    tour_available: bool | None
    comments: str = ""


@dataclass
class AvailabilityRoster:
    dates: list[date]
    rows: list[AvailabilityRow]
    areas: dict[str, str]


def _window(event: Event) -> tuple[date, date] | None:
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


def _question_days(
    questions: Iterable[TourEoiQuestion], forms: set[FormKey], window: tuple[date, date]
) -> dict[FormKey, QuestionDays]:
    start, end = window
    results: dict[FormKey, QuestionDays] = defaultdict(dict)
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


def _source_days(sub: TourEoiSubmission, questions: QuestionDays) -> dict[date, bool | None]:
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


def _profile_columns(db: Session, ids: list[str], access: EffectiveAccess):
    profiles: dict[str, tuple[str, str, str, str]] = {}
    years: dict[str | None, int] = {}
    national = "sevadar.read" in access.national_permissions
    readable = [cid for cid in access.centre_ids if "sevadar.read" in access.permissions_for(cid)]
    if not (national or readable):
        return profiles
    for i in range(0, len(ids), 500):
        query = (
            select(  # type: ignore[call-overload]  # sqlmodel stubs only cover four columns
                Sevadar.id,
                Sangat.centre_id,
                Sevadar.email,
                Sevadar.birth_year,
                Sangat.gender,
                Family.suburb,
            )
            .select_from(Sevadar)
            .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
            .outerjoin(FamilySangat, col(FamilySangat.sangat_id) == col(Sangat.id))
            .outerjoin(
                Family,
                (col(Family.id) == col(FamilySangat.family_id))
                & (col(Family.centre_id) == col(Sangat.centre_id)),
            )
            .where(col(Sevadar.id).in_(ids[i : i + 500]))
        )
        if not national:
            query = query.where(col(Sangat.centre_id).in_(readable))
        for sid, cid, email, birth_year, gender, suburb in db.exec(query):
            if "sevadar.read" not in access.permissions_for(cid):
                continue
            if cid not in years:
                years[cid] = centre_today(db, cid).year
            age = years[cid] - birth_year if birth_year else None
            profiles[sid] = (
                email or "",
                str(age) if age is not None and age >= 0 else "",
                gender.value.title() if gender else "",
                suburb or "",
            )
    return profiles


def get_roster(
    db: Session, destination: Destination, event: Event, config: Settings, access: EffectiveAccess
) -> AvailabilityRoster:
    if not access.can_plan_tour_for(event.centre_id):
        raise HTTPException(403, "Tour allocation permission is required for this host.")
    work = plans.workspace(db, destination, event.id, access=access)
    if not any(e.id == event.id and not e.archived for e in work.events):
        raise HTTPException(409, "An active Master Tour event is required.")
    areas = {target.id: target.label for target in work.targets}
    candidates = {p.submission_id: p for p in work.candidates}
    # Do not use the historical display-name fallback for withdrawn, ambiguous,
    # replaced or conflicting applicants. Their saved drafts are not changed.
    drafts = [
        d
        for d in work.assignments
        if d.eligible
        and d.submission_id in candidates
        and d.sevadar_id == candidates[d.submission_id].sevadar_id
    ]
    drafts.sort(key=lambda d: (d.target_label.casefold(), d.display_name.casefold(), d.id))
    window = _window(event)
    if not window:
        if drafts:
            raise HTTPException(
                409, "Set dates or a single tour year on this event to match its EOI dates."
            )
        # An empty plan does not require guessing which year's questions apply.
        return AvailabilityRoster([], [], areas)
    ids = sorted(candidates)
    keys: set[FormKey] = set()
    for i in range(0, len(ids), 500):
        keys.update(
            db.exec(
                select(
                    TourEoiSubmission.centre_id,
                    TourEoiSubmission.location_slug,
                    TourEoiSubmission.form_id,
                ).where(
                    col(TourEoiSubmission.id).in_(ids[i : i + 500]),
                    current_source_filter(config),
                    col(TourEoiSubmission.access_active).is_(True),
                )
            ).all()
        )
    slugs = {slug for _, slug, _ in keys}
    questions = _question_days(
        db.exec(
            select(TourEoiQuestion).where(
                col(TourEoiQuestion.location_slug).in_(slugs),
                col(TourEoiQuestion.active).is_(True),
                TourEoiQuestion.question_type == "yes_no",
            )
        ),
        keys,
        window,
    )
    dates = sorted({d for form in questions.values() for days in form.values() for d in days})
    profiles = _profile_columns(db, sorted({d.sevadar_id for d in drafts if d.sevadar_id}), access)
    subs = {}
    planned_ids = sorted({d.submission_id for d in drafts})
    for i in range(0, len(planned_ids), 500):
        subs.update(
            {
                s.id: s
                for s in db.exec(
                    select(TourEoiSubmission).where(
                        col(TourEoiSubmission.id).in_(planned_ids[i : i + 500]),
                        current_source_filter(config),
                        col(TourEoiSubmission.access_active).is_(True),
                    )
                )
            }
        )
    rows: list[AvailabilityRow] = []
    role_labels = {
        "HEAD_SEVADAR": "Head Incharge",
        "SECONDARY_BEFORE": "Secondary (Before)",
        "SECONDARY_AFTER": "Secondary (After)",
    }
    if destination == "melbourne":
        role_labels.update(THIRD_INCHARGE="Third IC", SECONDARY="Secondary Sevadar")
    for draft in drafts:
        sub = subs.get(draft.submission_id)
        if not sub or not sub.location_slug:
            continue
        c = candidates[draft.submission_id]
        if sub.location_slug != c.source_location_slug or sub.identity_mode != c.identity_mode:
            continue
        # Never guess structured names from an applicant's text. For a guest
        # keep the supplied single name intact if no imported name is present.
        first, last = c.first_name or "", c.last_name or ""
        if not first and not last and c.identity_mode == "guest":
            first = c.display_name
        days = _source_days(sub, questions.get((sub.centre_id, sub.location_slug, sub.form_id), {}))
        role = role_labels.get(draft.role, draft.role.value.replace("_", " ").title())
        locked = (
            str(len(rows) + 1),
            draft.target_label,
            c.source_centre_name,
            first,
            last,
            role,
            c.phone_number or "",
            *profiles.get(draft.sevadar_id or "", ("", "", "", "")),
        )
        rows.append(
            # The original EOI per-date answers are not a later planner confirmation.
            AvailabilityRow(
                draft.id,
                draft.version,
                locked,
                days,
                draft.reviewed_availability,
                draft.target_id,
                draft.reviewed_tour_available,
                draft.reviewed_comment or "",
            )
        )
    if rows and not dates:
        raise HTTPException(
            409,
            "No dated availability questions match this event. "
            "Check the event dates and the current EOI forms.",
        )
    return AvailabilityRoster(dates, rows, areas)
