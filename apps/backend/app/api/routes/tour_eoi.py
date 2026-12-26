"""Tour EOI endpoints (read-only mirror of the tour-eoi service, Decision 038).

GET  /tour-eoi/sevadars — every active sevadar of the EOI centre + every EOI, filterable
GET  /tour-eoi/coverage — Satsang-area completion + filter catalog
GET  /tour-eoi/status   — sync status only (tour_eoi.read)
POST /tour-eoi/sync     — refresh now, synchronously (tour_eoi.sync)

All endpoints require the appropriate dedicated Tour EOI permission, held for
the EOI centre (``TOUR_EOI_CENTRE_CODE``, Melbourne by default).

Datetimes are UTC and serialised with a trailing ``Z``.
"""

from __future__ import annotations

import calendar
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import String, and_, case, false, func, literal_column, or_, type_coerce
from sqlalchemy import select as sa_select
from sqlmodel import Session, col, select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_permission,
    require_permission,
)
from app.core.config import MANUAL_COOLDOWN_SECONDS, Settings
from app.core.sql import iso_weekday_expr
from app.core.time import centre_today, utc_now
from app.models.attendance import SevadarAttendance
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat, SangatStatus
from app.models.seva import Seva, SevaStatus
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE, Event, EventType, SevaArea
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.tour_allocation import TourEventSevaDay, TourSevaHistoryEntry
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
    TourEoiTourSevaRead,
)
from app.services import tour_eoi_sync
from app.services.auth import EffectiveAccess
from app.services.tour_allocation_candidates import (
    HOST_TOURS,
    Destination,
    host_centre,
    source_uses_host,
    unique_host_centre_code,
)
from app.services.tour_eoi_schedule import next_due_at
from app.services.tour_eoi_settings import effective_settings

router = APIRouter(prefix="/tour-eoi", tags=["tour-eoi"])

MatchStatusFilter = Literal[
    "MATCHED", "CHECK_INITIALS", "NOT_FOUND", "AMBIGUOUS", "INVALID_REFERENCE"
]
# An unresolved identifier is not a person's submission. In particular, never
# attach an ambiguous card match to the owner of a same-numbered legacy ID.
_ATTRIBUTED_STATUSES = ("MATCHED", "CHECK_INITIALS")
AvailabilityFilter = Literal["yes", "partial", "no", "unknown"]
AttendanceDay = Literal["all", "saturday", "sunday"]
SevaCategoryFilter = Literal["Satsang", "Property"]
EoiFilter = Literal["all", "submitted", "not_submitted"]
SortKey = Literal["name", "attendance", "submitted"]
AgeBand = Literal["under_18", "18_40", "40_50", "50_60", "60_70", "over_70", "custom"]
AttendancePeriod = Literal["12m", "6m", "1m", "custom"]
GenderFilter = Literal["M", "F"]
# Inclusive (min, max) age per band; None = unbounded. Each band starts the year
# after the previous one ends, so a person is in exactly one band ("18–40" ends
# at 40, "40–50" starts at 41). "custom" takes its bounds from age_min/age_max.
_AGE_BANDS: dict[str, tuple[int | None, int | None]] = {
    "under_18": (None, 17),
    "18_40": (18, 40),
    "40_50": (41, 50),
    "50_60": (51, 60),
    "60_70": (61, 70),
    "over_70": (71, None),
}
_MAX_AGE = 120
# Calendar months counted back from today for each attendance preset.
_ATTENDANCE_PERIOD_MONTHS = {"12m": 12, "6m": 6, "1m": 1}
# ISO weekday (Monday = 1 … Sunday = 7) of the centre-local business day.
_ISO_WEEKDAY = {"saturday": 6, "sunday": 7}
_GENDER_CODES: dict[str, GenderFilter] = {GenderEnum.MALE.value: "M", GenderEnum.FEMALE.value: "F"}
# Attendance Register is admin noise; Pool is a real Property team and is listed.
EXCLUDED_SEVA_AREA_NAMES = {"attendance register"}
TOUR_EOI_SEVA_CATEGORIES = ("Satsang", "Property")
_YEAR_IN_NAME = re.compile(r"\b(?:19|20)\d{2}\b")
# Sorts rows without an EOI after every submission date.
_NO_SUBMISSION = datetime.min.replace(tzinfo=UTC)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _eoi_centre_for(
    db: Session, access: EffectiveAccess, permission: str, config: Settings
) -> Centre:
    """The EOI centre, after checking *permission* is held for it specifically."""
    centre = tour_eoi_sync.eoi_centre(db, config)
    if centre is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=tour_eoi_sync.centre_not_found_message(
                [config.tour_eoi_location_centres[0][1]]
                if config.tour_eoi_location_centres
                else [config.tour_eoi_centre_code or "(unset)"]
            ),
        )
    assert_centre_permission(access, permission, centre.id)
    return centre


def _report_context(
    db: Session, access: EffectiveAccess, config: Settings, host: Destination | None
) -> tuple[Centre, str]:
    """Select one authorized form; separate forms may share a SIMS centre."""
    if host is None:
        if Role.TOUR_COORDINATOR.value not in access.role_names:
            centre = _eoi_centre_for(db, access, "tour_eoi.read", config)
            return centre, config.tour_eoi_location_centres[0][0]
        # Preserve a mixed-role user's pre-existing default without borrowing
        # a coordinator grant from a different host.
        first = tour_eoi_sync.eoi_centre(db, config)
        if first and (
            "tour_eoi.read" in access.national_permissions
            or "tour_eoi.read" in access.centre_permissions.get(first.id, ())
        ):
            return first, config.tour_eoi_location_centres[0][0]
        for candidate in HOST_TOURS:
            centre = tour_eoi_sync.eoi_centre(db, config, candidate)
            if (
                centre
                and unique_host_centre_code(candidate, config)
                and access.can_plan_tour_for(centre.id)
            ):
                return centre, candidate
        raise HTTPException(403, "No configured EOI report for an assigned host tour.")

    centre = host_centre(db, host, config)
    if (
        centre is None
        or not access.can_plan_tour_for(centre.id)
        or (not access.can_plan_tours_nationally and not unique_host_centre_code(host, config))
    ):
        raise HTTPException(403, "You do not have access to this host tour.")
    if host not in dict(config.tour_eoi_location_centres):
        raise HTTPException(404, "No EOI feed is configured for this host tour.")
    return centre, host


def _coordinator_report(access: EffectiveAccess, centre_id: str) -> bool:
    """Keep existing independent report grants; a host-only grant is narrower."""
    return (
        centre_id in access.tour_host_permissions
        and "tour_eoi.read" not in access.national_permissions
        and "tour_eoi.read" not in access.centre_permissions.get(centre_id, ())
    )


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


def _status(db: Session, config: Settings, *, show_run: bool = True) -> TourEoiStatusRead:
    now = utc_now()
    history = tour_eoi_sync.sync_history(db)
    configured = config.tour_eoi_configured
    enabled = config.tour_eoi_sync_enabled
    interval = config.tour_eoi_interval_minutes
    if history.last_success_at is None:
        stale = configured
    else:
        stale = now - history.last_success_at > timedelta(minutes=2 * interval)
    return TourEoiStatusRead(
        configured=configured,
        enabled=enabled,
        interval_minutes=interval,
        running=tour_eoi_sync.is_running(),
        # A sync run spans all hosts; its counts and diagnostics are not host-scoped.
        last_run=_run_read(history.last_run) if history.last_run and show_run else None,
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


def _months_before(today: date, months: int) -> date:
    """The same day-of-month *months* earlier, clamped to the month's last day."""
    index = today.year * 12 + (today.month - 1) - months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(today.day, calendar.monthrange(year, month)[1]))


def _invalid(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


def _custom_attendance_window(
    period: AttendancePeriod,
    start: date | None,
    end: date | None,
) -> tuple[date, date] | None:
    """Validate the requested period before resolving any centre-local preset dates."""
    if period != "custom":
        if start is not None or end is not None:
            raise _invalid("attendance_from and attendance_to need attendance_period=custom.")
        return None
    if start is None or end is None:
        raise _invalid("A custom attendance period needs attendance_from and attendance_to.")
    if start > end:
        raise _invalid("attendance_from must not be after attendance_to.")
    return start, end


def _attendance_window(
    period: AttendancePeriod, start: date | None, end: date | None, today: date
) -> tuple[date, date | None]:
    """Inclusive business dates; presets have an open upper bound on the EOI list."""
    return _custom_attendance_window(period, start, end) or (
        _months_before(today, _ATTENDANCE_PERIOD_MONTHS[period]),
        None,
    )


def _age_range(
    band: AgeBand | None, age_min: int | None, age_max: int | None
) -> tuple[int | None, int | None] | None:
    """Inclusive (min, max) age for the age filter; None when no age filter is set."""
    if band != "custom":
        if age_min is not None or age_max is not None:
            raise _invalid("age_min and age_max need age_band=custom.")
        return None if band is None else _AGE_BANDS[band]
    if age_min is None and age_max is None:
        raise _invalid("A custom age range needs age_min or age_max.")
    if age_min is not None and age_max is not None and age_min > age_max:
        raise _invalid("age_min must not be above age_max.")
    return age_min, age_max


def _attendance_by_sevadar(
    db: Session,
    sevadar_ids: set[str],
    day: AttendanceDay,
    window: tuple[date, date | None],
    *,
    include_recorded_zeros: bool = False,
) -> dict[str, int]:
    """Distinct business days attended within the attendance window.

    ``business_day`` is already the centre-local calendar day; *day* narrows the
    count to Saturdays or Sundays. With include_recorded_zeros, a person's
    earlier attendance establishes a known history even if no day qualifies
    for the selected period. Someone without dated evidence gets no entry."""
    if not sevadar_ids:
        return {}
    day_filters: list[Any] = []
    if day != "all":
        weekday_sql = iso_weekday_expr("sevadar_attendance.business_day", db)
        day_filters.append(literal_column(weekday_sql) == _ISO_WEEKDAY[day])
    business_day = col(SevadarAttendance.business_day)
    in_window = and_(business_day >= window[0], *day_filters)
    filters = [
        col(SevadarAttendance.sevadar_id).in_(sevadar_ids),
        col(SevadarAttendance.deleted_at).is_(None),
        business_day.is_not(None),
    ]
    if window[1] is not None:
        filters.append(business_day <= window[1])
    if include_recorded_zeros:
        filters.extend(
            [
                col(SevadarAttendance.void_reason).is_(None),
                col(SevadarAttendance.superseded_by_id).is_(None),
            ]
        )
        counted_day = case((in_window, business_day))
    else:
        filters.append(in_window)
        counted_day = business_day
    attended_days = func.count(func.distinct(counted_day))
    rows = db.exec(
        select(SevadarAttendance.sevadar_id, attended_days)
        .where(*filters)
        .group_by(SevadarAttendance.sevadar_id)
    ).all()
    return {sevadar_id: int(count or 0) for sevadar_id, count in rows}


def _existing_seva_by_sevadar(
    db: Session,
    sevadar_ids: set[str],
    paths: dict[str, _SevaAreaPath],
    today: date,
    *,
    started_only: bool = False,
) -> dict[str, list[TourEoiExistingSevaRead]]:
    """Active assignments, excluding Attendance Register anywhere in the area path."""
    if not sevadar_ids:
        return {}

    assignments = db.exec(
        select(Seva.sevadar_id, Seva.seva_area_id, type_coerce(Seva.role, String))
        .where(Seva.sevadar_id.in_(sevadar_ids), *_active_seva_filters(today))
        .where(
            *(
                [or_(col(Seva.start_date).is_(None), Seva.start_date <= today)]
                if started_only
                else []
            )
        )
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


def _gender(value: str | None) -> GenderFilter | None:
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


def _tour_assignments_by_sevadar(
    db: Session, sevadar_ids: set[str], paths: dict[str, _SevaAreaPath]
) -> dict[str, list[TourEoiTourSevaRead]]:
    """Batch history for readable people on this page, keeping distinct assignments."""
    if not sevadar_ids:
        return {}
    event_columns = (col(Event.name), col(Event.start_date), col(Event.end_date))
    assignments = (
        sa_select(
            col(Seva.sevadar_id),
            col(Seva.id),
            col(Seva.seva_area_id),
            type_coerce(Seva.role, String),
            col(Seva.start_date),
            col(Seva.end_date),
            *event_columns,
        )
        .join(Event, Event.id == Seva.event_id)
        .join(EventType, EventType.id == Event.event_type_id)
        .where(
            EventType.code == MASTER_TOUR_EVENT_TYPE_CODE,
            Seva.sevadar_id.in_(sevadar_ids),
            Seva.deleted_at.is_(None),
        )
    )
    event_only = (
        sa_select(
            col(TourEventSevaDay.sevadar_id),
            col(TourEventSevaDay.id),
            col(TourEventSevaDay.seva_area_id),
            type_coerce(TourEventSevaDay.role, String),
            col(TourEventSevaDay.service_date),
            col(TourEventSevaDay.service_date),
            *event_columns,
        )
        .join(Event, Event.id == TourEventSevaDay.event_id)
        .join(EventType, EventType.id == Event.event_type_id)
        .where(
            EventType.code == MASTER_TOUR_EVENT_TYPE_CODE,
            col(TourEventSevaDay.sevadar_id).in_(sevadar_ids),
            col(TourEventSevaDay.seva_id).is_(None),
        )
    )
    by_person: dict[str, list[TourEoiTourSevaRead]] = defaultdict(list)
    for sid, uid, area_id, role, start, end, name, event_start, event_end in db.execute(
        assignments.union_all(event_only)
    ):
        when = _tour_date(event_start, event_end, name) or start or end
        path = paths.get(area_id) or _SevaAreaPath(None, None, None, False)
        by_person[sid].append(
            TourEoiTourSevaRead(
                id=uid,
                event=name,
                year=when.year if when else None,
                category=path.category,
                area=path.area,
                sub_area=path.sub_area,
                role=role,
                start_date=start,
                end_date=end,
            )
        )
    for history in by_person.values():
        history.sort(
            key=lambda row: (row.year or 0, row.start_date or date.min, row.id), reverse=True
        )
    return by_person


@dataclass(frozen=True)
class _LastTourHistory:
    representative: TourEoiLastTourSevaRead
    areas: list[str | None]
    prior_year_areas: list[TourSevaHistoryEntry]


def _last_tour_history_by_sevadar(
    db: Session,
    sevadar_ids: set[str],
    paths: dict[str, _SevaAreaPath],
    *,
    planning_as_of: date | None = None,
    exclude_event_id: str | None = None,
    before_tour: date | None = None,
) -> dict[str, _LastTourHistory]:
    """Retain the latest event and, for planners, areas from both preceding years.

    Rank by tour date first (any seva status); only use the assignment date
    when the tour has neither event dates nor a year in its name.
    """
    if not sevadar_ids:
        return {}
    statement = (
        sa_select(
            col(Seva.sevadar_id),
            col(Seva.seva_area_id),
            type_coerce(Seva.role, String),
            col(Seva.start_date),
            col(Event.id),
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
    )
    if exclude_event_id is not None:
        statement = statement.where(Event.id != exclude_event_id)
    latest: dict[str, tuple[Any, ...]] = {}
    areas_by_event: dict[tuple[str, str], set[str | None]] = {}
    areas_by_year: dict[str, dict[tuple[int, str], str | None]] = {}
    sub_areas: dict[tuple[str, int, str], dict[str, str]] = defaultdict(dict)
    for (
        sevadar_id,
        area_id,
        role,
        seva_start,
        event_id,
        event_name,
        event_start,
        event_end,
    ) in db.execute(statement):
        tour = _tour_date(event_start, event_end, event_name) or seva_start
        if planning_as_of is not None and (
            area_id not in paths
            or (tour is not None and tour > planning_as_of)
            or (seva_start and seva_start > planning_as_of)
            or (before_tour is not None and tour is not None and tour >= before_tour)
            or (before_tour is not None and seva_start is not None and seva_start >= before_tour)
        ):
            continue
        path = paths.get(area_id)
        area_name = " ".join(path.area.split()) if path and path.area else ""
        areas_by_event.setdefault((sevadar_id, event_id), set()).add(area_name or None)
        if before_tour and tour and 1 <= before_tour.year - tour.year <= 2:
            # One row per area and year, retaining distinct sub-areas across shifts.
            key = (tour.year, _name_key(area_name))
            yearly = areas_by_year.setdefault(sevadar_id, {})
            if key not in yearly or area_name < (yearly[key] or ""):
                yearly[key] = area_name or None
            if path and path.sub_area and (leaf := " ".join(path.sub_area.split())):
                leaves = sub_areas[sevadar_id, *key]
                leaf_key = _name_key(leaf)
                leaves[leaf_key] = min(leaf, leaves.get(leaf_key, leaf))
        # An undated assignment can belong to a known prior event, but must
        # not by itself identify an undated tour as prior to the selected one.
        if planning_as_of is not None and tour is None:
            continue
        rank = (
            tour or date.min,
            seva_start or date.min,
            event_name or "",
            area_id or "",
            event_id,
            str(role),
        )
        current = latest.get(sevadar_id)
        if current is None or rank > current[0]:
            latest[sevadar_id] = (
                rank,
                area_id,
                role,
                event_id,
                event_name,
                tour if planning_as_of else seva_start or tour,
            )
    result = {}
    for sevadar_id, (_, area_id, role, event_id, event_name, when) in latest.items():
        path = paths.get(area_id) or _SevaAreaPath(None, None, None, False)
        names = areas_by_event[sevadar_id, event_id]
        # Same area can occur across days, roles, sub-areas or legacy spellings.
        distinct: dict[str, str] = {}
        for name in sorted(n for n in names if n is not None):
            distinct.setdefault(_name_key(name), name)
        areas: list[str | None] = [distinct[key] for key in sorted(distinct)]
        if None in names:
            areas.append(None)
        yearly = areas_by_year.get(sevadar_id, {})
        result[sevadar_id] = _LastTourHistory(
            representative=TourEoiLastTourSevaRead(
                event=event_name,
                year=when.year if when else None,
                category=path.category,
                area=path.area,
                sub_area=path.sub_area,
                role=str(role),
            ),
            areas=areas,
            prior_year_areas=[
                TourSevaHistoryEntry(
                    year=year,
                    area=yearly[year, key],
                    sub_areas=sorted(sub_areas[sevadar_id, year, key].values(), key=_name_key),
                )
                for year, key in sorted(yearly, key=lambda k: (-k[0], not k[1], k[1]))
            ],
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


def _eligible_filters(centre_id: str, location: str, config: Settings) -> list[Any]:
    """An active sevadar of the EOI centre: active person and active sevadar."""
    if source_uses_host(location, config):
        # The selected interstate form is stored here; host people are not its
        # invited population. In particular a same-numbered host sevadar must
        # never appear to have submitted a visitor's EOI in coverage reports.
        return [false()]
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
    host: Destination | None = None,
    search: str | None = Query(default=None, max_length=100),
    eoi: EoiFilter = Query(default="all"),
    match_status: MatchStatusFilter | None = Query(default=None),
    availability: AvailabilityFilter | None = Query(default=None),
    seva_category: SevaCategoryFilter | None = Query(default=None),
    seva_area: str | None = Query(default=None, max_length=100),
    seva_sub_area: str | None = Query(default=None, max_length=100),
    attendance_day: AttendanceDay = Query(default="all"),
    attendance_period: AttendancePeriod = Query(default="12m"),
    attendance_from: date | None = Query(default=None),
    attendance_to: date | None = Query(default=None),
    attendance_min: int | None = Query(default=None, ge=0, le=1000),
    attendance_max: int | None = Query(default=None, ge=0, le=1000),
    last_tour: str | None = Query(default=None, max_length=100),
    age_band: AgeBand | None = Query(default=None),
    age_min: int | None = Query(default=None, ge=0, le=_MAX_AGE),
    age_max: int | None = Query(default=None, ge=0, le=_MAX_AGE),
    gender: GenderFilter | None = Query(default=None),
    answer: list[str] = Query(default=[], max_length=20),
    sort: SortKey = Query(default="name"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
) -> TourEoiSevadarListResponse:
    """Every active sevadar of the EOI centre, each with their EOI when one is on
    record, plus every EOI not linked to one.

    Attribute an EOI only to the person identified by sync (a unique candidate
    whose initials need a check still counts as submitted). SIMS
    details are null for people outside the caller's scope, and filters on those
    details never match them. ``counts`` applies every filter except ``eoi``.
    """
    config = effective_settings(db)
    centre, location = _report_context(db, access, config, host)
    coordinator_only = _coordinator_report(access, centre.id)
    show_directory = not coordinator_only or "sevadar.read" in access.permissions_for(centre.id)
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
        .where(*_eligible_filters(centre.id, location, config))
        .where(show_directory)
    ).all()
    rows: dict[str, _ListRow] = {}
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

    submissions = db.execute(
        sa_select(
            TourEoiSubmission,
            type_coerce(Sevadar.status, String).label("sevadar_status"),
            col(Sangat.id).label("sangat_id"),
            col(Sangat.centre_id).label("sangat_centre_id"),
            type_coerce(Sangat.status, String).label("sangat_status"),
            col(Sangat.first_name),
            col(Sangat.last_name),
            type_coerce(Sangat.gender, String).label("gender"),
            col(Sevadar.birth_year),
        )
        .outerjoin(Sevadar, Sevadar.id == TourEoiSubmission.sevadar_id)
        .outerjoin(Sangat, Sangat.id == Sevadar.sangat_id)
        .where(
            TourEoiSubmission.centre_id == centre.id,
            TourEoiSubmission.identity_mode == "verified",
            tour_eoi_sync.mirror_source(TourEoiSubmission, location, config),
            col(TourEoiSubmission.snapshot_present).is_(True) if coordinator_only else True,
        )
        # Newest first, so a sevadar linked to two EOIs shows the latest one.
        .order_by(TourEoiSubmission.remote_submitted_at.desc(), TourEoiSubmission.remote_id)
    ).all()
    extra: list[_ListRow] = []
    for (
        sub,
        sevadar_status,
        sangat_id,
        sangat_centre_id,
        sangat_status,
        first_name,
        last_name,
        sangat_gender,
        birth_year,
    ) in submissions:
        if sub.sevadar_id in rows and sub.match_status in _ATTRIBUTED_STATUSES:
            if rows[sub.sevadar_id].submission is None:
                rows[sub.sevadar_id].submission = sub
            continue
        visible = (
            sub.match_status in _ATTRIBUTED_STATUSES
            and sangat_id is not None
            and access.can_access_centre(sangat_centre_id)
            and (not coordinator_only or "sevadar.read" in access.permissions_for(sangat_centre_id))
        )
        matched_applicant = (
            coordinator_only and sub.match_status == "MATCHED" and sangat_centre_id == centre.id
        )
        extra.append(
            _ListRow(
                key=f"eoi:{sub.id}",
                sevadar_id=sub.sevadar_id if visible else None,
                legacy_sevadar_id=sub.legacy_sevadar_id,
                first_name=first_name if visible or matched_applicant else None,
                last_name=last_name if visible or matched_applicant else None,
                visible=visible,
                eligible=bool(
                    matched_applicant
                    and sevadar_status == SevadarStatus.ACTIVE.value
                    and sangat_status == SangatStatus.ACTIVE.value
                ),
                sevadar_status=sevadar_status if visible else None,
                submission=sub,
                gender=sangat_gender if visible else None,
                birth_year=birth_year if visible else None,
            )
        )
    all_rows = [*rows.values(), *extra]

    visible_ids = {row.sevadar_id for row in all_rows if row.visible and row.sevadar_id}
    paths = _seva_area_paths(db)
    attendance_window = _attendance_window(attendance_period, attendance_from, attendance_to, today)
    age_range = _age_range(age_band, age_min, age_max)
    attendance_12m = _attendance_by_sevadar(db, visible_ids, attendance_day, attendance_window)
    tour_seva = {
        sid: history.representative
        for sid, history in _last_tour_history_by_sevadar(db, visible_ids, paths).items()
    }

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
        if age_range is not None:
            age = _age(row.birth_year, today.year) if row.visible else None
            low, high = age_range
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
    tour_history = _tour_assignments_by_sevadar(db, page_ids, paths)

    questions = db.exec(
        select(TourEoiQuestion)
        .where(
            TourEoiQuestion.centre_id == centre.id,
            tour_eoi_sync.mirror_source(TourEoiQuestion, location, config),
        )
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
                display_name=_display_name(row.first_name, row.last_name),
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
                tour_seva_history=(
                    tour_history.get(row.sevadar_id, []) if row.visible and row.sevadar_id else None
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
        status=_status(db, config, show_run=not coordinator_only),
        total=len(kept),
        counts=counts,
        attendance_day=attendance_day,
        attendance_period=attendance_period,
        attendance_from=attendance_window[0],
        attendance_to=attendance_window[1],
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
    host: Destination | None = None,
) -> TourEoiCoverageResponse:
    """Active-sevadar EOI coverage grouped by logical Satsang area.

    Equivalent taxonomy nodes across event types are combined by area name.
    A sevadar assigned to multiple sub-areas under the same area is counted
    once in that area; a sevadar assigned to two different areas is counted in
    both. Property areas are returned as filter options but deliberately do not
    appear in the Satsang-only breakdown.
    """
    config = effective_settings(db)
    centre, location = _report_context(db, access, config, host)
    coordinator_only = _coordinator_report(access, centre.id)
    today = centre_today(db, centre.id)
    eligible = db.exec(
        select(Sevadar.id)
        .select_from(Sevadar)
        .join(Sangat, Sangat.id == Sevadar.sangat_id)
        # Same eligibility as the sevadar list, so "View missing" matches.
        .where(*_eligible_filters(centre.id, location, config))
    ).all()
    eligible_ids = set(eligible)

    submitted_ids: set[str] = set()
    if eligible_ids:
        submission_rows = db.exec(
            select(TourEoiSubmission.sevadar_id).where(
                TourEoiSubmission.centre_id == centre.id,
                TourEoiSubmission.identity_mode == "verified",
                col(TourEoiSubmission.match_status).in_(_ATTRIBUTED_STATUSES),
                tour_eoi_sync.mirror_source(TourEoiSubmission, location, config),
                col(TourEoiSubmission.snapshot_present).is_(True) if coordinator_only else True,
            )
        ).all()
        submitted_ids = eligible_ids.intersection(submission_rows)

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
        status=_status(db, config, show_run=not coordinator_only),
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
    host: Destination | None = None,
) -> TourEoiStatusRead:
    config = effective_settings(db)
    centre, _ = _report_context(db, access, config, host)
    return _status(db, config, show_run=not _coordinator_report(access, centre.id))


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
    config = effective_settings(db)
    _eoi_centre_for(db, access, "tour_eoi.sync", config)
    # Refresh is atomic across every configured source; a grant for the
    # first centre alone must never allow an operator to refresh the others.
    try:
        targets = tour_eoi_sync.eoi_location_centres(db, config)
    except tour_eoi_sync.TourEoiError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    for target in targets:
        assert_centre_permission(access, "tour_eoi.sync", target.centre.id)
    if not config.tour_eoi_configured:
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
        db, trigger=TourEoiSyncTrigger.MANUAL.value, actor_id=current_user.id, config=config
    )
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="A sync is already running"
        )
    return _run_read(run)
