"""Select the Comms Management cohort for an audience.

Steps run in a fixed order: team membership by mode, sevadar exclusions,
attendance with day rules, sevadar status, member status and member centre.
Every query works on the whole team cohort at once; the pool cohort exceeds
1,000 sevadars, so nothing here may issue one query per sevadar.
"""

import calendar
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Select, and_, or_, select
from sqlalchemy.orm import aliased
from sqlmodel import Session, col

from app.core.time import as_utc, centre_timezone
from app.models.attendance import SevadarAttendance
from app.models.centre import Centre
from app.models.comms import (
    CommsAudience,
    CommsAudienceRead,
    CommsListEntry,
    DayRule,
    DayRuleMode,
    DayRuleScope,
    ListKind,
    MembershipMode,
    TargetKind,
)
from app.models.id_card import IdCard
from app.models.sangat import Sangat, SangatStatus
from app.models.seva import Seva, SevaStatus
from app.models.seva_area import Event, SevaArea
from app.models.sevadar import Sevadar, SevadarStatus

STEP_TEAM = "Team membership"
STEP_EXCLUSIONS = "Sevadar exclusions"
STEP_ATTENDANCE = "Attendance"
STEP_SEVADAR_STATUS = "Sevadar status"
STEP_MEMBER_STATUS = "Member status"
STEP_MEMBER_CENTRE = "Member centre"

REASON_KEPT = "Kept"
REASON_NOT_IN_TEAM = "Not in the team for this membership mode"
REASON_EXCLUDED = "Sevadar excluded"
REASON_BELOW_THRESHOLD = "Below attendance threshold"

_NON_DIGITS = re.compile(r"[^0-9]")


@dataclass(frozen=True)
class CohortMember:
    sevadar_id: str
    sangat_id: str
    name: str
    card_number: int | None
    created_at: datetime
    mobile: str | None
    alt_phone: str | None
    counted_days: int
    via_inclusion: bool


@dataclass(frozen=True)
class CandidateOutcome:
    sevadar_id: str
    card_number: int | None
    name: str
    kept: bool
    reason: str


@dataclass(frozen=True)
class UntimedAttendance:
    attendance_id: str
    sevadar_id: str
    business_day: date
    card_number: int | None
    name: str


@dataclass
class SelectionResult:
    members: list[CohortMember]
    outcomes: list[CandidateOutcome]
    step_counts: list[tuple[str, int]]
    untimed_attendance: list[UntimedAttendance]


@dataclass(frozen=True)
class _Person:
    sevadar_id: str
    sangat_id: str
    name: str
    card_number: int | None
    created_at: datetime
    mobile: str | None
    alt_phone: str | None
    sevadar_status: SevadarStatus
    member_status: SangatStatus
    member_centre_id: str
    member_centre_code: str


@dataclass(frozen=True)
class _AreaScopes:
    team: frozenset[str]
    category: frozenset[str]
    ignored: frozenset[str]


@dataclass(frozen=True)
class _AttendanceRow:
    attendance_id: str
    sevadar_id: str
    business_day: date
    check_in: datetime | None


def window_start(as_of: date, months: int) -> date:
    """Return the date `months` calendar months before `as_of`, clamped to the month end."""
    if months < 0:
        raise ValueError("months must not be negative")
    year, month_index = divmod(as_of.year * 12 + as_of.month - 1 - months, 12)
    last_day = calendar.monthrange(year, month_index + 1)[1]
    return date(year, month_index + 1, min(as_of.day, last_day))


def _card_number(card_code: str | None, legacy_card_id: str | None) -> int | None:
    for value in (card_code, legacy_card_id):
        digits = _NON_DIGITS.sub("", value or "")
        if digits:
            return int(digits)
    return None


def _descendants(children: dict[str, list[str]], root: str) -> frozenset[str]:
    found = {root}
    frontier = [root]
    # Each area enters the frontier once, so a corrupt parent cycle still ends.
    while frontier:
        for child in children.get(frontier.pop(), []):
            if child not in found:
                found.add(child)
                frontier.append(child)
    return frozenset(found)


def _load_area_scopes(db: Session, settings: CommsAudienceRead) -> _AreaScopes:
    # The team area names its catalogue, so a satellite centre reads its parent's tree.
    owner = aliased(SevaArea)
    catalogue = select(col(owner.parent_centre_id)).where(owner.id == settings.team_area_id)
    rows = db.execute(
        select(col(SevaArea.id), col(SevaArea.parent_id)).where(
            SevaArea.parent_centre_id.in_(catalogue)
        )
    ).all()
    children: dict[str, list[str]] = {}
    for area_id, parent_id in rows:
        if parent_id is not None:
            children.setdefault(parent_id, []).append(area_id)
    ignored: set[str] = set()
    for area_id in settings.ignored_area_ids:
        ignored |= _descendants(children, area_id)
    return _AreaScopes(
        team=_descendants(children, settings.team_area_id),
        category=_descendants(children, settings.category_area_id),
        ignored=frozenset(ignored),
    )


def _active_seva_clauses(seva: type[Seva], event: type[Event], as_of: date) -> list[Any]:
    return [
        seva.status == SevaStatus.ACTIVE,
        seva.deleted_at.is_(None),
        event.is_active.is_(True),
        or_(event.start_date.is_(None), event.start_date <= as_of),
        or_(event.end_date.is_(None), event.end_date >= as_of),
    ]


def _team_holders(team: frozenset[str], as_of: date) -> Select[Any]:
    # Aliases keep this subquery from correlating with an outer query on seva.
    seva = aliased(Seva)
    event = aliased(Event)
    return (
        select(col(seva.sevadar_id))
        .join(event, event.id == seva.event_id)
        .where(seva.seva_area_id.in_(sorted(team)), *_active_seva_clauses(seva, event, as_of))
    )


def _load_seva_areas(db: Session, holders: Select[Any], as_of: date) -> dict[str, set[str]]:
    rows = db.execute(
        select(col(Seva.sevadar_id), col(Seva.seva_area_id))
        .join(Event, Event.id == Seva.event_id)
        .where(Seva.sevadar_id.in_(holders), *_active_seva_clauses(Seva, Event, as_of))
        .distinct()
    ).all()
    areas: dict[str, set[str]] = {}
    for sevadar_id, area_id in rows:
        areas.setdefault(sevadar_id, set()).add(area_id)
    return areas


def _team_reason(mode: MembershipMode, areas: set[str], scopes: _AreaScopes) -> str | None:
    if areas.isdisjoint(scopes.team):
        return REASON_NOT_IN_TEAM
    outside_team = areas - scopes.team
    if mode == MembershipMode.ANY_SELECTED:
        member = True
    elif mode == MembershipMode.ONLY_SELECTED:
        member = not outside_team
    elif mode == MembershipMode.SELECTED_AND_OTHER:
        member = bool(outside_team)
    elif mode == MembershipMode.ONLY_SELECTED_IN_CATEGORY:
        member = outside_team.isdisjoint(scopes.category)
    else:
        raise ValueError(f"Unknown membership mode {mode}")
    return None if member else REASON_NOT_IN_TEAM


def _holds_other_seva(areas: set[str], scopes: _AreaScopes) -> bool:
    return any(area not in scopes.category and area not in scopes.ignored for area in areas)


def _load_people(db: Session, holders: Select[Any]) -> dict[str, _Person]:
    rows = db.execute(
        select(
            col(Sevadar.id).label("sevadar_id"),
            col(Sevadar.sangat_id),
            col(Sevadar.status).label("sevadar_status"),
            col(Sevadar.created_at),
            col(Sevadar.simsv1_card_id),
            col(Sangat.first_name),
            col(Sangat.last_name),
            col(Sangat.status).label("member_status"),
            col(Sangat.centre_id),
            col(Sangat.mobile),
            col(Sangat.alt_phone),
            col(Centre.code).label("centre_code"),
            col(IdCard.card_code),
        )
        .join(Sangat, Sangat.id == Sevadar.sangat_id)
        .join(Centre, Centre.id == Sangat.centre_id)
        .outerjoin(IdCard, and_(IdCard.sevadar_id == Sevadar.id, IdCard.active_key.is_not(None)))
        .where(Sevadar.id.in_(holders))
    ).all()
    return {
        row.sevadar_id: _Person(
            sevadar_id=row.sevadar_id,
            sangat_id=row.sangat_id,
            name=f"{row.first_name} {row.last_name}",
            card_number=_card_number(row.card_code, row.simsv1_card_id),
            created_at=row.created_at,
            mobile=row.mobile,
            alt_phone=row.alt_phone,
            sevadar_status=row.sevadar_status,
            member_status=row.member_status,
            member_centre_id=row.centre_id,
            member_centre_code=row.centre_code,
        )
        for row in rows
    }


def _excluded_sevadars(db: Session, audience_id: str) -> set[str]:
    sevadar_ids = db.execute(
        select(col(CommsListEntry.sevadar_id)).where(
            CommsListEntry.audience_id == audience_id,
            CommsListEntry.list_kind == ListKind.EXCLUDE.value,
            CommsListEntry.target_kind == TargetKind.SEVADAR.value,
            CommsListEntry.removed_at.is_(None),
        )
    ).scalars()
    return {sevadar_id for sevadar_id in sevadar_ids if sevadar_id is not None}


def _load_attendance(
    db: Session, holders: Select[Any], start: date, as_of: date
) -> list[_AttendanceRow]:
    rows = db.execute(
        select(
            col(SevadarAttendance.id),
            col(SevadarAttendance.sevadar_id),
            col(SevadarAttendance.business_day),
            col(SevadarAttendance.event_time),
            col(SevadarAttendance.start_time),
        ).where(
            SevadarAttendance.sevadar_id.in_(holders),
            SevadarAttendance.business_day >= start,
            SevadarAttendance.business_day <= as_of,
            SevadarAttendance.deleted_at.is_(None),
            SevadarAttendance.superseded_by_id.is_(None),
            SevadarAttendance.void_reason.is_(None),
        )
    ).all()
    return [
        _AttendanceRow(
            attendance_id=row.id,
            sevadar_id=row.sevadar_id,
            business_day=row.business_day,
            check_in=row.event_time or row.start_time,
        )
        for row in rows
    ]


def _dropped_by_rule(
    rule: DayRule | None, check_in: datetime, other_seva_holder: bool, tz: ZoneInfo
) -> bool:
    if rule is None:
        return False
    if rule.applies_to == DayRuleScope.OTHER_SEVA_HOLDERS and not other_seva_holder:
        return False
    if rule.mode == DayRuleMode.FULL_DAY:
        return True
    if rule.from_time is None:
        raise ValueError("A FROM_TIME day rule needs a time")
    return as_utc(check_in).astimezone(tz).time() >= time.fromisoformat(rule.from_time)


def _count_days(
    rows: list[_AttendanceRow],
    rules: dict[int, DayRule],
    other_seva_holders: set[str],
    tz: ZoneInfo,
) -> tuple[dict[str, int], list[_AttendanceRow]]:
    days: dict[str, set[date]] = {}
    untimed: list[_AttendanceRow] = []
    for row in rows:
        if row.check_in is None:
            untimed.append(row)
            continue
        rule = rules.get(row.business_day.weekday())
        if _dropped_by_rule(rule, row.check_in, row.sevadar_id in other_seva_holders, tz):
            continue
        days.setdefault(row.sevadar_id, set()).add(row.business_day)
    return {sevadar_id: len(counted) for sevadar_id, counted in days.items()}, untimed


def _attendance(
    db: Session,
    settings: CommsAudienceRead,
    holders: Select[Any],
    evaluated: list[str],
    other_seva_holders: set[str],
    as_of: date,
) -> tuple[dict[str, int], list[_AttendanceRow]]:
    if not settings.attendance_enabled:
        return {}, []
    tz = centre_timezone(db, settings.centre_id)
    start = window_start(as_of, settings.attendance_window_months)
    wanted = set(evaluated)
    rows = [row for row in _load_attendance(db, holders, start, as_of) if row.sevadar_id in wanted]
    rules = {rule.weekday: rule for rule in settings.day_rules}
    return _count_days(rows, rules, other_seva_holders, tz)


def _run_step(
    result: SelectionResult,
    people: dict[str, _Person],
    remaining: list[str],
    label: str,
    removal_reason: Callable[[_Person], str | None],
) -> list[str]:
    kept: list[str] = []
    for sevadar_id in remaining:
        person = people[sevadar_id]
        reason = removal_reason(person)
        if reason is None:
            kept.append(sevadar_id)
            continue
        result.outcomes.append(
            CandidateOutcome(
                sevadar_id=sevadar_id,
                card_number=person.card_number,
                name=person.name,
                kept=False,
                reason=reason,
            )
        )
    result.step_counts.append((label, len(kept)))
    return kept


def _member_filters(
    result: SelectionResult,
    people: dict[str, _Person],
    remaining: list[str],
    settings: CommsAudienceRead,
) -> list[str]:
    sevadar_statuses = set(settings.sevadar_statuses)
    member_statuses = set(settings.member_statuses)
    remaining = _run_step(
        result,
        people,
        remaining,
        STEP_SEVADAR_STATUS,
        lambda p: (
            None
            if p.sevadar_status in sevadar_statuses
            else f"Sevadar status {p.sevadar_status.value}"
        ),
    )
    remaining = _run_step(
        result,
        people,
        remaining,
        STEP_MEMBER_STATUS,
        lambda p: (
            None if p.member_status in member_statuses else f"Member status {p.member_status.value}"
        ),
    )
    return _run_step(
        result,
        people,
        remaining,
        STEP_MEMBER_CENTRE,
        lambda p: (
            None
            if p.member_centre_id == settings.centre_id
            else f"Member centre {p.member_centre_code}"
        ),
    )


def _record_kept(
    result: SelectionResult,
    people: dict[str, _Person],
    remaining: list[str],
    counted: dict[str, int],
) -> None:
    for sevadar_id in remaining:
        person = people[sevadar_id]
        result.members.append(
            CohortMember(
                sevadar_id=sevadar_id,
                sangat_id=person.sangat_id,
                name=person.name,
                card_number=person.card_number,
                created_at=person.created_at,
                mobile=person.mobile,
                alt_phone=person.alt_phone,
                counted_days=counted.get(sevadar_id, 0),
                via_inclusion=False,
            )
        )
        result.outcomes.append(
            CandidateOutcome(
                sevadar_id=sevadar_id,
                card_number=person.card_number,
                name=person.name,
                kept=True,
                reason=REASON_KEPT,
            )
        )


def _untimed(rows: list[_AttendanceRow], people: dict[str, _Person]) -> list[UntimedAttendance]:
    ordered = sorted(rows, key=lambda row: (row.business_day, row.attendance_id))
    return [
        UntimedAttendance(
            attendance_id=row.attendance_id,
            sevadar_id=row.sevadar_id,
            business_day=row.business_day,
            card_number=people[row.sevadar_id].card_number,
            name=people[row.sevadar_id].name,
        )
        for row in ordered
    ]


def select_cohort(db: Session, audience: CommsAudience, *, as_of: date) -> SelectionResult:
    """Evaluate every team seva holder and keep those who pass each step in order."""
    settings = CommsAudienceRead.from_audience(audience)
    scopes = _load_area_scopes(db, settings)
    holders = _team_holders(scopes.team, as_of)
    areas = _load_seva_areas(db, holders, as_of)
    people = _load_people(db, holders)
    excluded = _excluded_sevadars(db, audience.id)
    result = SelectionResult(members=[], outcomes=[], step_counts=[], untimed_attendance=[])

    def areas_of(person: _Person) -> set[str]:
        return areas.get(person.sevadar_id, set())

    remaining = _run_step(
        result,
        people,
        sorted(people),
        STEP_TEAM,
        lambda p: _team_reason(settings.membership_mode, areas_of(p), scopes),
    )
    remaining = _run_step(
        result,
        people,
        remaining,
        STEP_EXCLUSIONS,
        lambda p: REASON_EXCLUDED if p.sevadar_id in excluded else None,
    )
    other_holders = {s for s in remaining if _holds_other_seva(areas_of(people[s]), scopes)}
    counted, untimed = _attendance(db, settings, holders, remaining, other_holders, as_of)
    threshold = settings.attendance_threshold
    remaining = _run_step(
        result,
        people,
        remaining,
        STEP_ATTENDANCE,
        lambda p: (
            None
            if not settings.attendance_enabled or counted.get(p.sevadar_id, 0) >= threshold
            else REASON_BELOW_THRESHOLD
        ),
    )
    remaining = _member_filters(result, people, remaining, settings)
    _record_kept(result, people, remaining, counted)
    result.untimed_attendance = _untimed(untimed, people)
    return result
