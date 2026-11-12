"""Tour EOI endpoints (read-only mirror of the tour-eoi service, Decision 038).

GET  /tour-eoi/sevadars — every active sevadar of the EOI centre + every EOI, filterable
GET  /tour-eoi/export   — CSV export of the filtered sevadar list (tour_eoi.read)
GET  /tour-eoi/coverage — Satsang-area completion + filter catalog
GET  /tour-eoi/status   — sync status only (tour_eoi.read)
POST /tour-eoi/sync     — refresh now, synchronously (tour_eoi.sync)

All endpoints require the appropriate dedicated Tour EOI permission, held for
the EOI centre (``TOUR_EOI_CENTRE_CODE``, Melbourne by default).

Datetimes are UTC and serialised with a trailing ``Z``.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import String, func, literal_column, or_, type_coerce
from sqlalchemy import select as sa_select
from sqlmodel import Session, col, select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_permission,
    require_permission,
)
from app.core.config import MANUAL_COOLDOWN_SECONDS, settings
from app.core.sql import iso_weekday_expr
from app.core.time import centre_today, utc_now
from app.models.attendance import SevadarAttendance
from app.models.centre import Centre
from app.models.sangat import GenderEnum, Sangat, SangatStatus
from app.models.seva import Seva, SevaStatus
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE, Event, EventType, SevaArea
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.tour_eoi import (
    TourEoiAnswerRead,
    TourEoiAreaCoverageRead,
    TourEoiCentreRead,
    TourEoiCoverageResponse,
    TourEoiExistingSevaRead,
    TourEoiLastTourSevaRead,
    TourEoiQuestion,
    TourEoiQuestionRead,
    TourEoiRowSubmissionRead,
    TourEoiRunRead,
    TourEoiSevaAreaOptionRead,
    TourEoiSevadarCountsRead,
    TourEoiSevadarListResponse,
    TourEoiSevadarRowRead,
    TourEoiSevaSubAreaOptionRead,
    TourEoiStatusRead,
    TourEoiSubmission,
    TourEoiSyncRun,
    TourEoiSyncTrigger,
)
from app.services import tour_eoi_sync
from app.services.auth import EffectiveAccess
from app.services.tour_eoi_schedule import next_due_at

router = APIRouter(prefix="/tour-eoi", tags=["tour-eoi"])

MatchStatusFilter = Literal[
    "MATCHED", "CHECK_INITIALS", "NOT_FOUND", "AMBIGUOUS", "INVALID_REFERENCE"
]
AvailabilityFilter = Literal["yes", "partial", "no", "unknown"]
AttendanceDay = Literal["all", "saturday", "sunday"]
SevaCategoryFilter = Literal["Satsang", "Property"]
EoiFilter = Literal["all", "submitted", "not_submitted"]
SortKey = Literal["name", "attendance", "submitted"]
AgeBand = Literal["under_18", "18_50", "over_50"]
GenderFilter = Literal["M", "F"]
# Inclusive (min, max) age per band; None = unbounded.
_AGE_BANDS: dict[str, tuple[int | None, int | None]] = {
    "under_18": (None, 17),
    "18_50": (18, 50),
    "over_50": (51, None),
}
# ISO weekday (Monday = 1 … Sunday = 7) of the centre-local business day.
_ISO_WEEKDAY = {"saturday": 6, "sunday": 7}
_GENDER_CODES = {GenderEnum.MALE.value: "M", GenderEnum.FEMALE.value: "F"}
# Attendance Register is admin noise; Pool is a real Property team and is listed.
EXCLUDED_SEVA_AREA_NAMES = {"attendance register"}
TOUR_EOI_SEVA_CATEGORIES = ("Satsang", "Property")
_YEAR_IN_NAME = re.compile(r"\b(?:19|20)\d{2}\b")
_ATTENDANCE_WINDOW_DAYS = 365
# Sorts rows without an EOI after every submission date.
_NO_SUBMISSION = datetime.min.replace(tzinfo=UTC)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _eoi_centre_for(db: Session, access: EffectiveAccess, permission: str) -> Centre:
    """The EOI centre, after checking *permission* is held for it specifically."""
    centre = tour_eoi_sync.eoi_centre(db)
    if centre is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=tour_eoi_sync.centre_not_found_message(),
        )
    assert_centre_permission(access, permission, centre.id)
    return centre


def _centre_read(centre: Centre) -> TourEoiCentreRead:
    return TourEoiCentreRead(id=centre.id, name=centre.name)


def _run_read(run: TourEoiSyncRun) -> TourEoiRunRead:
    return TourEoiRunRead(
        id=run.id,
        trigger=run.trigger,
        status=run.status,
        started_at=run.started_at,
        finished_at=run.finished_at,
        fetched=run.fetched,
        created=run.created,
        updated=run.updated,
        removed=run.removed,
        warning=run.warning,
        error=run.error,
    )


def _status(db: Session) -> TourEoiStatusRead:
    now = utc_now()
    history = tour_eoi_sync.sync_history(db)
    configured = settings.tour_eoi_configured
    enabled = settings.tour_eoi_sync_enabled
    interval = settings.tour_eoi_interval_minutes
    if history.last_success_at is None:
        stale = configured
    else:
        stale = now - history.last_success_at > timedelta(minutes=2 * interval)
    return TourEoiStatusRead(
        configured=configured,
        enabled=enabled,
        interval_minutes=interval,
        running=tour_eoi_sync.is_running(),
        last_run=_run_read(history.last_run) if history.last_run else None,
        last_success_at=history.last_success_at,
        consecutive_failures=history.consecutive_failures,
        stale=stale,
        next_due_at=(
            next_due_at(
                now,
                history.last_success_at,
                history.last_attempt_at,
                history.consecutive_failures,
                interval,
            )
            if enabled and configured
            else None
        ),
    )


def _display_name(first_name: str | None, last_name: str | None) -> str | None:
    name = " ".join(p.strip() for p in (first_name, last_name) if p and p.strip())
    return name or None


@dataclass(frozen=True)
class _SevaAreaPath:
    category: str | None
    area: str | None
    sub_area: str | None
    excluded: bool


def _seva_area_paths(db: Session) -> dict[str, _SevaAreaPath]:
    """Resolve every taxonomy node to its category/area/sub-area path."""
    rows = db.exec(select(SevaArea.id, SevaArea.parent_id, SevaArea.name, SevaArea.depth)).all()
    areas = {area_id: (parent_id, name, depth) for area_id, parent_id, name, depth in rows}
    paths: dict[str, _SevaAreaPath] = {}
    for leaf_id in areas:
        names: dict[int, str] = {}
        area_id: str | None = leaf_id
        visited: set[str] = set()
        while area_id and area_id not in visited:
            visited.add(area_id)
            node = areas.get(area_id)
            if node is None:
                break
            parent_id, name, depth = node
            names[depth] = name
            area_id = parent_id
        path_names = {name.casefold() for name in names.values()}
        paths[leaf_id] = _SevaAreaPath(
            category=names.get(0),
            area=names.get(1),
            sub_area=names.get(2),
            excluded=bool(path_names & EXCLUDED_SEVA_AREA_NAMES),
        )
    return paths


def _name_key(name: str | None) -> str:
    """Area/category names compare case- and whitespace-insensitively, everywhere."""
    return " ".join((name or "").split()).casefold()


def _matching_seva_area_ids(
    paths: dict[str, _SevaAreaPath],
    category: SevaCategoryFilter | None,
    area: str | None,
    sub_area: str | None = None,
) -> set[str] | None:
    """Taxonomy node IDs matching a logical category/area filter.

    Names are used deliberately: the taxonomy can contain an equivalent area
    node under more than one event type, but operational reporting should treat
    those as one area.
    """
    if category is None and area is None and sub_area is None:
        return None
    category_key = _name_key(category) if category else None
    area_key = _name_key(area) if area else None
    sub_area_key = _name_key(sub_area) if sub_area else None
    return {
        area_id
        for area_id, path in paths.items()
        if not path.excluded
        and (category_key is None or _name_key(path.category) == category_key)
        and (area_key is None or _name_key(path.area) == area_key)
        and (sub_area_key is None or _name_key(path.sub_area) == sub_area_key)
    }


def _active_seva_filters(today: date) -> list[Any]:
    return [
        Seva.status == SevaStatus.ACTIVE,
        Seva.deleted_at.is_(None),
        or_(Seva.end_date.is_(None), Seva.end_date >= today),
    ]


def _attendance_12m_by_sevadar(
    db: Session, sevadar_ids: set[str], day: AttendanceDay, today: date
) -> dict[str, int]:
    """Distinct business days attended in the trailing 12 months.

    ``business_day`` is already the centre-local calendar day; *day* narrows the
    count to Saturdays or Sundays."""
    if not sevadar_ids:
        return {}
    day_filters: list[Any] = []
    if day != "all":
        weekday_sql = iso_weekday_expr("sevadar_attendance.business_day", db)
        day_filters.append(literal_column(weekday_sql) == _ISO_WEEKDAY[day])
    attended_days = func.count(func.distinct(SevadarAttendance.business_day))
    rows = db.exec(
        select(SevadarAttendance.sevadar_id, attended_days)
        .where(
            SevadarAttendance.sevadar_id.in_(sevadar_ids),
            SevadarAttendance.deleted_at.is_(None),
            SevadarAttendance.business_day.is_not(None),
            SevadarAttendance.business_day >= today - timedelta(days=_ATTENDANCE_WINDOW_DAYS),
            *day_filters,
        )
        .group_by(SevadarAttendance.sevadar_id)
    ).all()
    return {sevadar_id: int(count or 0) for sevadar_id, count in rows}


def _existing_seva_by_sevadar(
    db: Session, sevadar_ids: set[str], paths: dict[str, _SevaAreaPath], today: date
) -> dict[str, list[TourEoiExistingSevaRead]]:
    """Active assignments, excluding Attendance Register anywhere in the area path."""
    if not sevadar_ids:
        return {}

    assignments = db.exec(
        select(Seva.sevadar_id, Seva.seva_area_id, type_coerce(Seva.role, String))
        .where(Seva.sevadar_id.in_(sevadar_ids), *_active_seva_filters(today))
        .order_by(Seva.start_date.desc(), Seva.id)
    ).all()
    result: dict[str, list[TourEoiExistingSevaRead]] = {}
    seen: dict[str, set[tuple[str | None, str | None, str | None, str]]] = {}

    for sevadar_id, area_id, role in assignments:
        path = paths.get(area_id)
        if path is None or path.excluded:
            continue
        key = (path.category, path.area, path.sub_area, role)
        assignment_seen = seen.setdefault(sevadar_id, set())
        if key in assignment_seen:
            continue
        assignment_seen.add(key)
        result.setdefault(sevadar_id, []).append(
            TourEoiExistingSevaRead(
                category=path.category,
                area=path.area,
                sub_area=path.sub_area,
                role=role,
            )
        )
    return result


# ---------------------------------------------------------------------------
# Combined list: every active sevadar of the EOI centre + every EOI
# ---------------------------------------------------------------------------


@dataclass
class _ListRow:
    key: str
    sevadar_id: str | None
    legacy_sevadar_id: int | None
    first_name: str | None
    last_name: str | None
    # SIMS details (name, attendance, seva) may be shown to the caller.
    visible: bool
    eligible: bool
    sevadar_status: str | None
    submission: TourEoiSubmission | None
    gender: str | None = None
    birth_year: int | None = None


@dataclass(frozen=True)
class _AnswerFilter:
    question_id: str
    kind: Literal["yes", "no", "answered", "unanswered", "option"]
    option: str | None = None


def _parse_answer_filters(raw: list[str]) -> list[_AnswerFilter]:
    """``<question id>:<yes|no|answered|unanswered|option:<text>>`` -> filters."""
    filters = []
    for value in raw:
        question_id, sep, token = value.partition(":")
        question_id = question_id.strip()
        if not sep or not question_id or len(question_id) > 36:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid answer filter: {value[:60]}",
            )
        if token == "yes":
            filters.append(_AnswerFilter(question_id, "yes"))
        elif token == "no":
            filters.append(_AnswerFilter(question_id, "no"))
        elif token == "answered":
            filters.append(_AnswerFilter(question_id, "answered"))
        elif token == "unanswered":
            filters.append(_AnswerFilter(question_id, "unanswered"))
        elif token.startswith("option:") and token[len("option:") :]:
            filters.append(_AnswerFilter(question_id, "option", token[len("option:") :]))
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid answer filter: {value[:60]}",
            )
    return filters


def _answer_matches(answers: dict[str, Any] | None, flt: _AnswerFilter) -> bool:
    if answers is None:  # answers not mirrored: unknown, never matches
        return False
    value = answers.get(flt.question_id)
    if flt.kind == "unanswered":
        return value is None
    if flt.kind == "answered":
        return value is not None
    if flt.kind == "yes":
        return value is True
    if flt.kind == "no":
        return value is False
    if isinstance(value, list):
        return flt.option in value
    return value == flt.option


def _age(birth_year: int | None, this_year: int) -> int | None:
    """Age this year from the birth year (SIMS keeps no full date of birth). Shown
    as recorded, legacy placeholder years (1900, 2020, 2025) included."""
    return None if birth_year is None else this_year - birth_year


def _gender(value: str | None) -> str | None:
    return _GENDER_CODES.get(value or "")


def _active_areas_by_sevadar(
    db: Session, sevadar_ids: set[str], today: date
) -> dict[str, set[str]]:
    if not sevadar_ids:
        return {}
    rows = db.exec(
        select(Seva.sevadar_id, Seva.seva_area_id).where(
            Seva.sevadar_id.in_(sevadar_ids), *_active_seva_filters(today)
        )
    ).all()
    result: dict[str, set[str]] = {}
    for sevadar_id, area_id in rows:
        result.setdefault(sevadar_id, set()).add(area_id)
    return result


def _tour_date(start: date | None, end: date | None, name: str | None) -> date | None:
    """When a tour took place: its event dates, else the year in its name
    ("Master Tour Melbourne 2026"); None when neither is recorded."""
    if start or end:
        return start or end
    years = _YEAR_IN_NAME.findall(name or "")
    return date(int(years[-1]), 1, 1) if years else None


def _last_tour_seva_by_sevadar(
    db: Session, sevadar_ids: set[str], paths: dict[str, _SevaAreaPath]
) -> dict[str, TourEoiLastTourSevaRead]:
    """Each sevadar's seva on the most recent master tour they served (any status:
    tour seva is history). Tours are ordered by the tour's own date first, so an
    undated seva on the newer tour still beats a dated one on an older tour."""
    if not sevadar_ids:
        return {}
    rows = db.execute(
        sa_select(
            col(Seva.sevadar_id),
            col(Seva.seva_area_id),
            type_coerce(Seva.role, String),
            col(Seva.start_date),
            col(Event.name),
            col(Event.start_date),
            col(Event.end_date),
        )
        .join(Event, Event.id == Seva.event_id)
        .join(EventType, EventType.id == Event.event_type_id)
        .where(
            EventType.code == MASTER_TOUR_EVENT_TYPE_CODE,
            Seva.sevadar_id.in_(sevadar_ids),
            Seva.deleted_at.is_(None),
        )
    ).all()
    latest: dict[str, tuple[Any, ...]] = {}
    for sevadar_id, area_id, role, seva_start, event_name, event_start, event_end in rows:
        tour = _tour_date(event_start, event_end, event_name) or seva_start
        rank = (tour or date.min, seva_start or date.min, event_name or "", area_id or "")
        current = latest.get(sevadar_id)
        if current is None or rank > current[0]:
            latest[sevadar_id] = (rank, area_id, role, event_name, seva_start or tour)
    result = {}
    for sevadar_id, (_, area_id, role, event_name, when) in latest.items():
        path = paths.get(area_id) or _SevaAreaPath(None, None, None, False)
        result[sevadar_id] = TourEoiLastTourSevaRead(
            event=event_name,
            year=when.year if when else None,
            category=path.category,
            area=path.area,
            sub_area=path.sub_area,
            role=str(role),
        )
    return result


def _ordered_answers(
    answers: dict[str, Any] | None, positions: dict[str, tuple[int, str]]
) -> list[TourEoiAnswerRead] | None:
    if answers is None:
        return None
    unknown = (1 << 30, "")
    return [
        TourEoiAnswerRead(question_id=question_id, value=value)
        for question_id, value in sorted(
            answers.items(), key=lambda kv: (positions.get(kv[0], unknown), kv[0])
        )
    ]


def _eligible_filters(centre_id: str) -> list[Any]:
    """An active sevadar of the EOI centre: active person and active sevadar."""
    return [
        Sangat.centre_id == centre_id,
        Sangat.status == SangatStatus.ACTIVE,
        Sevadar.status == SevadarStatus.ACTIVE,
    ]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get(
    "/sevadars",
    response_model=TourEoiSevadarListResponse,
    dependencies=[
        Depends(require_permission("tour_eoi.read")),
    ],
)
def list_tour_eoi_sevadars(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    search: str | None = Query(default=None, max_length=100),
    eoi: EoiFilter = Query(default="all"),
    match_status: MatchStatusFilter | None = Query(default=None),
    availability: AvailabilityFilter | None = Query(default=None),
    seva_category: SevaCategoryFilter | None = Query(default=None),
    seva_area: str | None = Query(default=None, max_length=100),
    seva_sub_area: str | None = Query(default=None, max_length=100),
    attendance_day: AttendanceDay = Query(default="all"),
    attendance_min: int | None = Query(default=None, ge=0, le=1000),
    attendance_max: int | None = Query(default=None, ge=0, le=1000),
    last_tour: str | None = Query(default=None, max_length=100),
    age_band: AgeBand | None = Query(default=None),
    gender: GenderFilter | None = Query(default=None),
    answer: list[str] = Query(default=[], max_length=20),
    sort: SortKey = Query(default="name"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
) -> TourEoiSevadarListResponse:
    """Every active sevadar of the EOI centre, each with their EOI when one is on
    record, plus every EOI not linked to one.

    An EOI belongs to an eligible sevadar when it was matched to them or carries
    their SIMS v1 ID (initials needing a check still count as submitted). SIMS
    details are null for people outside the caller's scope, and filters on those
    details never match them. ``counts`` applies every filter except ``eoi``.
    """
    centre = _eoi_centre_for(db, access, "tour_eoi.read")
    answer_filters = _parse_answer_filters(answer)
    today = centre_today(db, centre.id)

    eligible = db.execute(
        sa_select(
            col(Sevadar.id),
            col(Sevadar.simsv1_sevadar_id),
            col(Sangat.first_name),
            col(Sangat.last_name),
            # Plain string: tolerate stored values outside the enum.
            type_coerce(Sangat.gender, String),
            col(Sevadar.birth_year),
        )
        .select_from(Sevadar)
        .join(Sangat, Sangat.id == Sevadar.sangat_id)
        .where(*_eligible_filters(centre.id))
    ).all()
    rows: dict[str, _ListRow] = {}
    legacy_to_ids: dict[int, set[str]] = {}
    for sevadar_id, legacy_id, first_name, last_name, sangat_gender, birth_year in eligible:
        rows[sevadar_id] = _ListRow(
            key=sevadar_id,
            sevadar_id=sevadar_id,
            legacy_sevadar_id=legacy_id,
            first_name=first_name,
            last_name=last_name,
            # People of the EOI centre: the caller holds tour_eoi.read for it.
            visible=True,
            eligible=True,
            sevadar_status=SevadarStatus.ACTIVE.value,
            submission=None,
            gender=sangat_gender,
            birth_year=birth_year,
        )
        if legacy_id is not None:
            legacy_to_ids.setdefault(legacy_id, set()).add(sevadar_id)

    submissions = db.execute(
        sa_select(
            TourEoiSubmission,
            type_coerce(Sevadar.status, String).label("sevadar_status"),
            col(Sangat.id).label("sangat_id"),
            col(Sangat.centre_id).label("sangat_centre_id"),
            col(Sangat.first_name),
            col(Sangat.last_name),
            type_coerce(Sangat.gender, String).label("gender"),
            col(Sevadar.birth_year),
        )
        .outerjoin(Sevadar, Sevadar.id == TourEoiSubmission.sevadar_id)
        .outerjoin(Sangat, Sangat.id == Sevadar.sangat_id)
        .where(TourEoiSubmission.centre_id == centre.id)
        # Newest first, so a sevadar linked to two EOIs shows the latest one.
        .order_by(TourEoiSubmission.remote_submitted_at.desc(), TourEoiSubmission.remote_id)
    ).all()
    extra: list[_ListRow] = []
    for (
        sub,
        sevadar_status,
        sangat_id,
        sangat_centre_id,
        first_name,
        last_name,
        sangat_gender,
        birth_year,
    ) in submissions:
        targets = set(legacy_to_ids.get(sub.legacy_sevadar_id, set()))
        if sub.sevadar_id in rows:
            targets.add(sub.sevadar_id)
        if targets:
            for sevadar_id in targets:
                if rows[sevadar_id].submission is None:
                    rows[sevadar_id].submission = sub
            continue
        visible = sangat_id is not None and access.can_access_centre(sangat_centre_id)
        extra.append(
            _ListRow(
                key=f"eoi:{sub.id}",
                sevadar_id=sub.sevadar_id if visible else None,
                legacy_sevadar_id=sub.legacy_sevadar_id,
                first_name=first_name if visible else None,
                last_name=last_name if visible else None,
                visible=visible,
                eligible=False,
                sevadar_status=sevadar_status if visible else None,
                submission=sub,
                gender=sangat_gender if visible else None,
                birth_year=birth_year if visible else None,
            )
        )
    all_rows = [*rows.values(), *extra]

    visible_ids = {row.sevadar_id for row in all_rows if row.visible and row.sevadar_id}
    paths = _seva_area_paths(db)
    attendance_12m = _attendance_12m_by_sevadar(db, visible_ids, attendance_day, today)
    tour_seva = _last_tour_seva_by_sevadar(db, visible_ids, paths)

    matching_area_ids = _matching_seva_area_ids(paths, seva_category, seva_area, seva_sub_area)
    active_areas = (
        _active_areas_by_sevadar(db, visible_ids, today) if matching_area_ids is not None else {}
    )
    term = (search or "").strip().casefold()
    last_tour_key = _name_key(last_tour) if last_tour else None

    def attendance_of(row: _ListRow) -> int | None:
        if not row.visible or row.sevadar_id is None:
            return None
        return attendance_12m.get(row.sevadar_id, 0)

    def keep(row: _ListRow) -> bool:
        sub = row.submission
        if term:
            name = _display_name(row.first_name, row.last_name) or ""
            haystack = [name.casefold(), str(row.legacy_sevadar_id or "")]
            if sub is not None:
                haystack += [sub.initials.casefold(), sub.external_reference_id.casefold()]
            if not any(term in value for value in haystack):
                return False
        if match_status is not None and (sub is None or sub.match_status != match_status):
            return False
        if availability is not None:
            if sub is None:
                return False
            if availability == "unknown" and sub.availability is not None:
                return False
            if availability != "unknown" and sub.availability != availability:
                return False
        if matching_area_ids is not None:
            areas = active_areas.get(row.sevadar_id or "", set()) if row.visible else set()
            if not areas & matching_area_ids:
                return False
        if attendance_min is not None or attendance_max is not None:
            count = attendance_of(row)
            if count is None:
                return False
            if attendance_min is not None and count < attendance_min:
                return False
            if attendance_max is not None and count > attendance_max:
                return False
        if gender is not None and (not row.visible or _gender(row.gender) != gender):
            return False
        if age_band is not None:
            age = _age(row.birth_year, today.year) if row.visible else None
            low, high = _AGE_BANDS[age_band]
            if age is None or (low is not None and age < low) or (high is not None and age > high):
                return False
        if last_tour_key is not None:
            if not row.visible or row.sevadar_id is None:
                return False
            tour = tour_seva.get(row.sevadar_id)
            if last_tour_key == "none":
                if tour is not None:
                    return False
            elif last_tour_key == "any":
                if tour is None:
                    return False
            elif tour is None or _name_key(tour.area) != last_tour_key:
                return False
        for flt in answer_filters:
            if sub is None or not _answer_matches(sub.answers, flt):
                return False
        return True

    kept = [row for row in all_rows if keep(row)]
    submitted_count = sum(1 for row in kept if row.submission is not None)
    counts = TourEoiSevadarCountsRead(
        all=len(kept), submitted=submitted_count, not_submitted=len(kept) - submitted_count
    )
    if eoi == "submitted":
        kept = [row for row in kept if row.submission is not None]
    elif eoi == "not_submitted":
        kept = [row for row in kept if row.submission is None]

    def name_key(row: _ListRow) -> tuple[bool, str, int, str]:
        name = _display_name(row.first_name, row.last_name)
        fallback = row.submission.initials if row.submission is not None else ""
        return (name is None, (name or fallback).casefold(), row.legacy_sevadar_id or 0, row.key)

    def attendance_sort_key(row: _ListRow) -> int:
        count = attendance_of(row)
        return -1 if count is None else count

    def submitted_sort_key(row: _ListRow) -> datetime:
        if row.submission is None:
            return _NO_SUBMISSION
        return row.submission.remote_submitted_at

    kept.sort(key=name_key)
    if sort == "attendance":
        # Stable sorts: highest first, hidden (unknown) attendance last, then by name.
        kept.sort(key=attendance_sort_key, reverse=True)
    elif sort == "submitted":
        kept.sort(key=submitted_sort_key, reverse=True)

    page = kept[offset : offset + limit]
    page_ids = {row.sevadar_id for row in page if row.visible and row.sevadar_id}
    existing_seva = _existing_seva_by_sevadar(db, page_ids, paths, today)

    questions = db.exec(
        select(TourEoiQuestion)
        .where(TourEoiQuestion.centre_id == centre.id)
        .order_by(TourEoiQuestion.position, TourEoiQuestion.remote_id)
    ).all()
    positions = {q.remote_id: (q.position, q.remote_id) for q in questions}

    last_tour_areas: dict[str, str] = {}
    for tour in tour_seva.values():
        if tour.area:
            last_tour_areas.setdefault(_name_key(tour.area), " ".join(tour.area.split()))

    items = []
    for row in page:
        sub = row.submission
        items.append(
            TourEoiSevadarRowRead(
                key=row.key,
                sevadar_id=row.sevadar_id,
                legacy_sevadar_id=row.legacy_sevadar_id,
                display_name=_display_name(row.first_name, row.last_name) if row.visible else None,
                gender=_gender(row.gender) if row.visible else None,
                age=_age(row.birth_year, today.year) if row.visible else None,
                eligible=row.eligible,
                sevadar_status=row.sevadar_status,
                attendance_12m=attendance_of(row),
                existing_seva=(
                    existing_seva.get(row.sevadar_id, [])
                    if row.visible and row.sevadar_id
                    else None
                ),
                last_tour_seva=(
                    tour_seva.get(row.sevadar_id) if row.visible and row.sevadar_id else None
                ),
                submission=(
                    TourEoiRowSubmissionRead(
                        id=sub.id,
                        external_reference_id=sub.external_reference_id,
                        initials=sub.initials,
                        match_status=sub.match_status,
                        access_active=sub.access_active,
                        availability=sub.availability,
                        unavailable_dates=sub.unavailable_dates,
                        remote_submitted_at=sub.remote_submitted_at,
                        remote_updated_at=sub.remote_updated_at,
                        answers=_ordered_answers(sub.answers, positions),
                    )
                    if sub is not None
                    else None
                ),
            )
        )

    return TourEoiSevadarListResponse(
        centre=_centre_read(centre),
        status=_status(db),
        total=len(kept),
        counts=counts,
        attendance_day=attendance_day,
        questions=[
            TourEoiQuestionRead(
                id=q.remote_id,
                prompt=q.prompt,
                question_type=q.question_type,
                options=list(q.options or []),
                position=q.position,
                active=q.active,
            )
            for q in questions
        ],
        last_tour_areas=[last_tour_areas[k] for k in sorted(last_tour_areas)],
        items=items,
    )


_EXPORT_LIMIT = 10_000
_FORMULA_PREFIX = re.compile(r"^[\s​‌‍﻿]*[=+\-@]")

_EXPORT_COLUMNS = [
    "Name",
    "SIMS v1 ID",
    "EOI Status",
    "EOI Initials",
    "Match Status",
    "Submitted Date",
    "Availability",
    "Unavailable Dates",
    "Attendance (12m)",
    "Current Seva",
    "Last Tour Seva",
    "Age",
    "Gender",
]


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    return f"'{text}" if _FORMULA_PREFIX.match(text) else text


def _build_tour_eoi_csv(
    rows: list[_ListRow],
    *,
    attendance_12m: dict[str, int],
    existing_seva: dict[str, list[TourEoiExistingSevaRead]],
    tour_seva: dict[str, TourEoiLastTourSevaRead],
    today: date,
) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["# SIMS Tour EOI export"])
    writer.writerow(["# Generated", datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")])
    writer.writerow([])
    writer.writerow(_EXPORT_COLUMNS)
    for row in rows:
        sub = row.submission
        name = _display_name(row.first_name, row.last_name) if row.visible else None
        fallback = sub.initials if sub is not None else ""
        display = name or fallback or ""
        attendance = (
            attendance_12m.get(row.sevadar_id, 0) if row.visible and row.sevadar_id else None
        )
        seva_parts = existing_seva.get(row.sevadar_id or "", []) if row.visible else []
        seva_text = "; ".join(
            " / ".join(filter(None, [s.category, s.area, s.sub_area])) for s in seva_parts
        )
        last = tour_seva.get(row.sevadar_id or "") if row.visible and row.sevadar_id else None
        last_text = ""
        if last:
            area_path = " / ".join(filter(None, [last.area, last.sub_area]))
            last_text = f"{area_path} ({last.year})" if last.year else area_path
        age = _age(row.birth_year, today.year) if row.visible else None
        writer.writerow(
            [
                _csv_cell(display),
                _csv_cell(row.legacy_sevadar_id),
                "Submitted" if sub is not None else "Not submitted",
                _csv_cell(sub.initials if sub else None),
                _csv_cell(sub.match_status if sub else None),
                _csv_cell(sub.remote_submitted_at.date().isoformat() if sub else None),
                _csv_cell(sub.availability if sub else None),
                _csv_cell(
                    ", ".join(sub.unavailable_dates) if sub and sub.unavailable_dates else None
                ),
                _csv_cell(attendance),
                _csv_cell(seva_text or None),
                _csv_cell(last_text or None),
                _csv_cell(age),
                _csv_cell(_gender(row.gender) if row.visible else None),
            ]
        )
    return buf.getvalue().encode("utf-8")


@router.get(
    "/export",
    responses={
        200: {
            "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}},
            "description": "Tour EOI list CSV export",
        }
    },
    dependencies=[
        Depends(verify_roles(Role.NATIONAL_ADMIN.value)),
        Depends(require_permission("tour_eoi.read")),
    ],
)
def export_tour_eoi_csv(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    search: str | None = Query(default=None, max_length=100),
    eoi: EoiFilter = Query(default="all"),
    match_status: MatchStatusFilter | None = Query(default=None),
    availability: AvailabilityFilter | None = Query(default=None),
    seva_category: SevaCategoryFilter | None = Query(default=None),
    seva_area: str | None = Query(default=None, max_length=100),
    attendance_day: AttendanceDay = Query(default="all"),
    attendance_min: int | None = Query(default=None, ge=0, le=1000),
    attendance_max: int | None = Query(default=None, ge=0, le=1000),
    last_tour: str | None = Query(default=None, max_length=100),
    age_band: AgeBand | None = Query(default=None),
    gender: GenderFilter | None = Query(default=None),
    answer: list[str] = Query(default=[], max_length=20),
) -> Response:
    """CSV export of the filtered Tour EOI sevadar list (all matching rows, up to
    ``_EXPORT_LIMIT``). Accepts the same filters as ``/sevadars``."""
    del current_user
    centre = _eoi_centre_for(db, access, "tour_eoi.read")
    answer_filters = _parse_answer_filters(answer)
    today = centre_today(db, centre.id)

    eligible = db.execute(
        sa_select(
            col(Sevadar.id),
            col(Sevadar.simsv1_sevadar_id),
            col(Sangat.first_name),
            col(Sangat.last_name),
            type_coerce(Sangat.gender, String),
            col(Sevadar.birth_year),
        )
        .select_from(Sevadar)
        .join(Sangat, Sangat.id == Sevadar.sangat_id)
        .where(*_eligible_filters(centre.id))
    ).all()
    rows: dict[str, _ListRow] = {}
    legacy_to_ids: dict[int, set[str]] = {}
    for sevadar_id, legacy_id, first_name, last_name, sangat_gender, birth_year in eligible:
        rows[sevadar_id] = _ListRow(
            key=sevadar_id,
            sevadar_id=sevadar_id,
            legacy_sevadar_id=legacy_id,
            first_name=first_name,
            last_name=last_name,
            visible=True,
            eligible=True,
            sevadar_status=SevadarStatus.ACTIVE.value,
            submission=None,
            gender=sangat_gender,
            birth_year=birth_year,
        )
        if legacy_id is not None:
            legacy_to_ids.setdefault(legacy_id, set()).add(sevadar_id)

    submissions = db.execute(
        sa_select(
            TourEoiSubmission,
            type_coerce(Sevadar.status, String).label("sevadar_status"),
            col(Sangat.id).label("sangat_id"),
            col(Sangat.centre_id).label("sangat_centre_id"),
            col(Sangat.first_name),
            col(Sangat.last_name),
            type_coerce(Sangat.gender, String).label("gender"),
            col(Sevadar.birth_year),
        )
        .outerjoin(Sevadar, Sevadar.id == TourEoiSubmission.sevadar_id)
        .outerjoin(Sangat, Sangat.id == Sevadar.sangat_id)
        .where(TourEoiSubmission.centre_id == centre.id)
        .order_by(TourEoiSubmission.remote_submitted_at.desc(), TourEoiSubmission.remote_id)
    ).all()
    extra: list[_ListRow] = []
    for (
        sub,
        sevadar_status,
        sangat_id,
        sangat_centre_id,
        first_name,
        last_name,
        sangat_gender,
        birth_year,
    ) in submissions:
        targets = set(legacy_to_ids.get(sub.legacy_sevadar_id, set()))
        if sub.sevadar_id in rows:
            targets.add(sub.sevadar_id)
        if targets:
            for sevadar_id in targets:
                if rows[sevadar_id].submission is None:
                    rows[sevadar_id].submission = sub
            continue
        visible = sangat_id is not None and access.can_access_centre(sangat_centre_id)
        extra.append(
            _ListRow(
                key=f"eoi:{sub.id}",
                sevadar_id=sub.sevadar_id if visible else None,
                legacy_sevadar_id=sub.legacy_sevadar_id,
                first_name=first_name if visible else None,
                last_name=last_name if visible else None,
                visible=visible,
                eligible=False,
                sevadar_status=sevadar_status if visible else None,
                submission=sub,
                gender=sangat_gender if visible else None,
                birth_year=birth_year if visible else None,
            )
        )
    all_rows = [*rows.values(), *extra]

    visible_ids = {row.sevadar_id for row in all_rows if row.visible and row.sevadar_id}
    paths = _seva_area_paths(db)
    attendance_12m = _attendance_12m_by_sevadar(db, visible_ids, attendance_day, today)
    tour_seva = _last_tour_seva_by_sevadar(db, visible_ids, paths)

    matching_area_ids = _matching_seva_area_ids(paths, seva_category, seva_area)
    active_areas = (
        _active_areas_by_sevadar(db, visible_ids, today) if matching_area_ids is not None else {}
    )
    term = (search or "").strip().casefold()
    last_tour_key = _name_key(last_tour) if last_tour else None

    def attendance_of(row: _ListRow) -> int | None:
        if not row.visible or row.sevadar_id is None:
            return None
        return attendance_12m.get(row.sevadar_id, 0)

    def keep(row: _ListRow) -> bool:
        sub = row.submission
        if term:
            name = _display_name(row.first_name, row.last_name) or ""
            haystack = [name.casefold(), str(row.legacy_sevadar_id or "")]
            if sub is not None:
                haystack += [sub.initials.casefold(), sub.external_reference_id.casefold()]
            if not any(term in value for value in haystack):
                return False
        if match_status is not None and (sub is None or sub.match_status != match_status):
            return False
        if availability is not None:
            if sub is None:
                return False
            if availability == "unknown" and sub.availability is not None:
                return False
            if availability != "unknown" and sub.availability != availability:
                return False
        if matching_area_ids is not None:
            areas = active_areas.get(row.sevadar_id or "", set()) if row.visible else set()
            if not areas & matching_area_ids:
                return False
        if attendance_min is not None or attendance_max is not None:
            count = attendance_of(row)
            if count is None:
                return False
            if attendance_min is not None and count < attendance_min:
                return False
            if attendance_max is not None and count > attendance_max:
                return False
        if gender is not None and (not row.visible or _gender(row.gender) != gender):
            return False
        if age_band is not None:
            age = _age(row.birth_year, today.year) if row.visible else None
            low, high = _AGE_BANDS[age_band]
            if age is None or (low is not None and age < low) or (high is not None and age > high):
                return False
        if last_tour_key is not None:
            if not row.visible or row.sevadar_id is None:
                return False
            tour = tour_seva.get(row.sevadar_id)
            if last_tour_key == "none":
                if tour is not None:
                    return False
            elif last_tour_key == "any":
                if tour is None:
                    return False
            elif tour is None or _name_key(tour.area) != last_tour_key:
                return False
        for flt in answer_filters:
            if sub is None or not _answer_matches(sub.answers, flt):
                return False
        return True

    kept = [row for row in all_rows if keep(row)]
    if eoi == "submitted":
        kept = [row for row in kept if row.submission is not None]
    elif eoi == "not_submitted":
        kept = [row for row in kept if row.submission is None]

    kept.sort(
        key=lambda row: (
            _display_name(row.first_name, row.last_name) is None,
            (
                _display_name(row.first_name, row.last_name)
                or (row.submission.initials if row.submission else "")
            ).casefold(),
            row.legacy_sevadar_id or 0,
            row.key,
        )
    )
    kept = kept[:_EXPORT_LIMIT]

    export_ids = {row.sevadar_id for row in kept if row.visible and row.sevadar_id}
    existing_seva = _existing_seva_by_sevadar(db, export_ids, paths, today)

    body = _build_tour_eoi_csv(
        kept,
        attendance_12m=attendance_12m,
        existing_seva=existing_seva,
        tour_seva=tour_seva,
        today=today,
    )
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="tour_eoi_list.csv"'},
    )


@router.get(
    "/coverage",
    response_model=TourEoiCoverageResponse,
    dependencies=[
        Depends(require_permission("tour_eoi.read")),
    ],
)
def get_tour_eoi_coverage(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
) -> TourEoiCoverageResponse:
    """Active-sevadar EOI coverage grouped by logical Satsang area.

    Equivalent taxonomy nodes across event types are combined by area name.
    A sevadar assigned to multiple sub-areas under the same area is counted
    once in that area; a sevadar assigned to two different areas is counted in
    both. Property areas are returned as filter options but deliberately do not
    appear in the Satsang-only breakdown.
    """
    centre = _eoi_centre_for(db, access, "tour_eoi.read")
    today = centre_today(db, centre.id)
    eligible = db.exec(
        select(Sevadar.id, Sevadar.simsv1_sevadar_id)
        .select_from(Sevadar)
        .join(Sangat, Sangat.id == Sevadar.sangat_id)
        # Same eligibility as the sevadar list, so "View missing" matches.
        .where(*_eligible_filters(centre.id))
    ).all()
    eligible_ids = {sevadar_id for sevadar_id, _ in eligible}
    legacy_to_ids: dict[int, set[str]] = {}
    for sevadar_id, legacy_id in eligible:
        if legacy_id is not None:
            legacy_to_ids.setdefault(legacy_id, set()).add(sevadar_id)

    submitted_ids: set[str] = set()
    if eligible_ids:
        submission_rows = db.exec(
            select(TourEoiSubmission.sevadar_id, TourEoiSubmission.legacy_sevadar_id).where(
                TourEoiSubmission.centre_id == centre.id
            )
        ).all()
        for sevadar_id, legacy_id in submission_rows:
            if sevadar_id in eligible_ids:
                submitted_ids.add(sevadar_id)
            if legacy_id is not None:
                submitted_ids.update(legacy_to_ids.get(legacy_id, set()))

    # Keyed by (category, _name_key(area)) so the card groups areas exactly as the
    # seva_area filter matches them; display_names keeps one readable name each.
    memberships: dict[tuple[str, str], set[str]] = {}
    spellings: dict[tuple[str, str], dict[str, int]] = {}
    # Sub-areas (the actual teams) offered by the sub-area filter, per area.
    sub_area_spellings: dict[tuple[str, str, str], dict[str, int]] = {}
    if eligible_ids:
        assignments = db.exec(
            select(Seva.sevadar_id, Seva.seva_area_id).where(
                Seva.sevadar_id.in_(eligible_ids), *_active_seva_filters(today)
            )
        ).all()
        paths = _seva_area_paths(db)
        allowed_categories = {
            _name_key(category): category for category in TOUR_EOI_SEVA_CATEGORIES
        }
        for sevadar_id, area_id in assignments:
            path = paths.get(area_id)
            if path is None or path.excluded or not path.category or not path.area:
                continue
            category = allowed_categories.get(_name_key(path.category))
            if category is None:
                continue
            key = (category, _name_key(path.area))
            spelling = " ".join(path.area.split())
            counts = spellings.setdefault(key, {})
            counts[spelling] = counts.get(spelling, 0) + 1
            memberships.setdefault(key, set()).add(sevadar_id)
            if path.sub_area:
                sub_spelling = " ".join(path.sub_area.split())
                sub_counts = sub_area_spellings.setdefault((*key, _name_key(path.sub_area)), {})
                sub_counts[sub_spelling] = sub_counts.get(sub_spelling, 0) + 1

    # Most-used spelling of each area, ties broken alphabetically (deterministic).
    display_names = {
        key: min(counts, key=lambda name: (-counts[name], name))
        for key, counts in spellings.items()
    }

    categories = [
        category
        for category in TOUR_EOI_SEVA_CATEGORIES
        if any(key_category == category for key_category, _ in memberships)
    ]
    areas = [
        TourEoiSevaAreaOptionRead(category=key[0], area=display_names[key])
        for key in sorted(memberships)
    ]
    sub_areas = [
        TourEoiSevaSubAreaOptionRead(
            category=key[0],
            area=display_names[(key[0], key[1])],
            sub_area=min(counts, key=lambda name: (-counts[name], name)),
        )
        for key, counts in sorted(sub_area_spellings.items())
    ]
    satsang_areas = []
    for key, sevadar_ids in sorted(memberships.items()):
        category, area = key[0], display_names[key]
        if category != "Satsang":
            continue
        submitted = len(sevadar_ids & submitted_ids)
        total = len(sevadar_ids)
        satsang_areas.append(
            TourEoiAreaCoverageRead(
                area=area,
                total=total,
                submitted=submitted,
                missing=total - submitted,
            )
        )

    return TourEoiCoverageResponse(
        centre=_centre_read(centre),
        status=_status(db),
        categories=categories,
        areas=areas,
        sub_areas=sub_areas,
        satsang_areas=satsang_areas,
    )


@router.get(
    "/status",
    response_model=TourEoiStatusRead,
    dependencies=[
        Depends(require_permission("tour_eoi.read")),
    ],
)
def get_tour_eoi_status(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
) -> TourEoiStatusRead:
    _eoi_centre_for(db, access, "tour_eoi.read")
    return _status(db)


@router.post(
    "/sync",
    response_model=TourEoiRunRead,
    dependencies=[
        Depends(require_permission("tour_eoi.sync")),
    ],
)
def sync_tour_eoi(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
) -> TourEoiRunRead:
    """Refresh now. Runs in the request's worker thread; a FAILED run is still a
    200 so the UI can show its error."""
    _eoi_centre_for(db, access, "tour_eoi.sync")
    if not settings.tour_eoi_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Tour EOI integration is not configured",
        )
    cutoff = utc_now() - timedelta(seconds=MANUAL_COOLDOWN_SECONDS)
    recent = db.exec(
        select(TourEoiSyncRun.id).where(TourEoiSyncRun.started_at > cutoff).limit(1)
    ).first()
    if recent is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Please wait a minute before refreshing again",
            headers={"Retry-After": str(MANUAL_COOLDOWN_SECONDS)},
        )
    run = tour_eoi_sync.run_sync(
        db, trigger=TourEoiSyncTrigger.MANUAL.value, actor_id=current_user.id
    )
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="A sync is already running"
        )
    return _run_read(run)
