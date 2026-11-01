"""Select the Comms Management cohort for an audience.

Steps run in a fixed order: team membership by mode, sevadar exclusions,
attendance with day rules, sevadar status, member status and member centre.
`evaluate_audience` then adds sevadar inclusions, sorts by card number, applies
number exclusions, phone checks and number ownership, and appends number
inclusions. Every query works on the whole team cohort at once; the pool cohort
exceeds 1,000 sevadars, so nothing here may issue one query per sevadar.
"""

import calendar
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import MINYEAR, date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Select, and_, func, or_, select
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
from app.services.comms_phone import PhoneKind, normalise_phone

STEP_TEAM = "Team membership"
STEP_EXCLUSIONS = "Sevadar exclusions"
STEP_ATTENDANCE = "Attendance"
STEP_SEVADAR_STATUS = "Sevadar status"
STEP_MEMBER_STATUS = "Member status"
STEP_MEMBER_CENTRE = "Member centre"
STEP_INCLUSIONS = "Inclusions added"
STEP_NUMBER_EXCLUSIONS = "Number exclusions"
STEP_EXPORTABLE = "Exportable mobile"
STEP_UNIQUE_NUMBERS = "Unique numbers"

REASON_KEPT = "Kept"
REASON_NOT_IN_TEAM = "Not in the team for this membership mode"
REASON_EXCLUDED = "Sevadar excluded"
REASON_BELOW_THRESHOLD = "Below attendance threshold"
REASON_INCLUDED = "Included"
REASON_NUMBER_EXCLUDED = "Mobile on exclusion list"

SOURCE_MOBILE = "MOBILE"
SOURCE_ALTERNATE = "ALTERNATE"
SOURCE_INCLUDED_NUMBER = "INCLUDED_NUMBER"

MAX_UNTIMED_ROWS = 500

_UNUSABLE_MOBILE_REASONS = {
    PhoneKind.MISSING: "Mobile missing",
    PhoneKind.INVALID: "Mobile not valid",
    PhoneKind.AU_LANDLINE: "Mobile is a landline",
    PhoneKind.DUMMY: "Mobile is a dummy number",
}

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
    # The legacy importer leaves the day empty when the start time is missing.
    business_day: date | None
    card_number: int | None
    name: str


@dataclass(frozen=True)
class ActionNeeded:
    card_number: int | None
    sevadar_id: str | None
    name: str | None
    kind: PhoneKind


@dataclass(frozen=True)
class SelectedNumber:
    e164: str
    sevadar_id: str | None
    card_number: int | None
    name: str | None
    # SOURCE_MOBILE, SOURCE_ALTERNATE or SOURCE_INCLUDED_NUMBER.
    source: str


@dataclass
class SelectionResult:
    members: list[CohortMember]
    outcomes: list[CandidateOutcome]
    step_counts: list[tuple[str, int]]
    # At most MAX_UNTIMED_ROWS rows; untimed_total is the uncapped count.
    untimed_attendance: list[UntimedAttendance]
    untimed_total: int
    numbers: list[SelectedNumber] = field(default_factory=list)
    action_needed: list[ActionNeeded] = field(default_factory=list)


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
class _AttendanceDay:
    sevadar_id: str
    business_day: date
    # The earliest check-in of the day decides a FROM_TIME rule.
    first_check_in: datetime


@dataclass(frozen=True)
class _UntimedRow:
    attendance_id: str
    sevadar_id: str
    business_day: date | None


@dataclass(frozen=True)
class _NumberEntries:
    excluded: frozenset[str]
    # In entry order: created_at, then id.
    included: tuple[str, ...]


class AttendanceWindowError(ValueError):
    """The attendance window cannot start on a real date for this as-of date and length."""


def window_start(as_of: date, months: int) -> date:
    """Return the date `months` calendar months before `as_of`, clamped to the month end."""
    if months < 0:
        raise AttendanceWindowError("The attendance window must not be negative.")
    year, month_index = divmod(as_of.year * 12 + as_of.month - 1 - months, 12)
    if year < MINYEAR:
        raise AttendanceWindowError(
            "The attendance window starts before the earliest supported date."
        )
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


def _entry_sevadars(audience_id: str, list_kind: ListKind) -> Select[Any]:
    return select(col(CommsListEntry.sevadar_id)).where(
        CommsListEntry.audience_id == audience_id,
        CommsListEntry.list_kind == list_kind.value,
        CommsListEntry.target_kind == TargetKind.SEVADAR.value,
        CommsListEntry.removed_at.is_(None),
    )


def _excluded_sevadars(db: Session, audience_id: str) -> set[str]:
    sevadar_ids = db.execute(_entry_sevadars(audience_id, ListKind.EXCLUDE)).scalars()
    return {sevadar_id for sevadar_id in sevadar_ids if sevadar_id is not None}


def _load_attendance(
    db: Session, evaluated: list[str], start: date, as_of: date
) -> list[_AttendanceDay]:
    """Return one row per sevadar and day of timed attendance, with the first check-in."""
    if not evaluated:
        return []
    sevadar = col(SevadarAttendance.sevadar_id)
    day = col(SevadarAttendance.business_day)
    event_time = col(SevadarAttendance.event_time)
    start_time = col(SevadarAttendance.start_time)
    rows = db.execute(
        select(sevadar, day, func.min(func.coalesce(event_time, start_time)).label("first"))
        .where(
            sevadar.in_(evaluated),
            day >= start,
            day <= as_of,
            or_(event_time.is_not(None), start_time.is_not(None)),
            col(SevadarAttendance.deleted_at).is_(None),
            col(SevadarAttendance.superseded_by_id).is_(None),
            col(SevadarAttendance.void_reason).is_(None),
        )
        .group_by(sevadar, day)
    ).all()
    return [
        _AttendanceDay(
            sevadar_id=row.sevadar_id, business_day=row.business_day, first_check_in=row.first
        )
        for row in rows
    ]


def _load_untimed(
    db: Session, evaluated: list[str], start: date, as_of: date
) -> tuple[list[_UntimedRow], int]:
    """Return up to MAX_UNTIMED_ROWS untimed rows of the evaluated sevadars, and the total."""
    if not evaluated:
        return [], 0
    day = col(SevadarAttendance.business_day)
    clauses = (
        col(SevadarAttendance.sevadar_id).in_(evaluated),
        col(SevadarAttendance.event_time).is_(None),
        col(SevadarAttendance.start_time).is_(None),
        col(SevadarAttendance.deleted_at).is_(None),
        col(SevadarAttendance.superseded_by_id).is_(None),
        col(SevadarAttendance.void_reason).is_(None),
        or_(day.is_(None), and_(day >= start, day <= as_of)),
    )
    total = db.execute(
        select(func.count()).select_from(SevadarAttendance).where(*clauses)
    ).scalar_one()
    rows = db.execute(
        select(col(SevadarAttendance.id), col(SevadarAttendance.sevadar_id), day)
        .where(*clauses)
        # MySQL has no NULLS LAST, so sort on the null test first.
        .order_by(day.is_(None), day, col(SevadarAttendance.id))
        .limit(MAX_UNTIMED_ROWS)
    ).all()
    untimed = [
        _UntimedRow(attendance_id=row.id, sevadar_id=row.sevadar_id, business_day=row.business_day)
        for row in rows
    ]
    return untimed, total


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
    days: list[_AttendanceDay],
    rules: dict[int, DayRule],
    other_seva_holders: set[str],
    tz: ZoneInfo,
) -> dict[str, int]:
    counted: dict[str, int] = {}
    for day in days:
        rule = rules.get(day.business_day.weekday())
        if _dropped_by_rule(rule, day.first_check_in, day.sevadar_id in other_seva_holders, tz):
            continue
        counted[day.sevadar_id] = counted.get(day.sevadar_id, 0) + 1
    return counted


def _attendance(
    db: Session,
    settings: CommsAudienceRead,
    evaluated: list[str],
    other_seva_holders: set[str],
    as_of: date,
) -> tuple[dict[str, int], list[_UntimedRow], int]:
    """Return counted days per sevadar, the listed untimed rows and their total."""
    if not settings.attendance_enabled:
        return {}, [], 0
    tz = centre_timezone(db, settings.centre_id)
    start = window_start(as_of, settings.attendance_window_months)
    days = _load_attendance(db, evaluated, start, as_of)
    rules = {rule.weekday: rule for rule in settings.day_rules}
    untimed, untimed_total = _load_untimed(db, evaluated, start, as_of)
    return _count_days(days, rules, other_seva_holders, tz), untimed, untimed_total


def _outcome(candidate: _Person | CohortMember, *, kept: bool, reason: str) -> CandidateOutcome:
    return CandidateOutcome(
        sevadar_id=candidate.sevadar_id,
        card_number=candidate.card_number,
        name=candidate.name,
        kept=kept,
        reason=reason,
    )


def _cohort_member(person: _Person, counted_days: int, *, via_inclusion: bool) -> CohortMember:
    return CohortMember(
        sevadar_id=person.sevadar_id,
        sangat_id=person.sangat_id,
        name=person.name,
        card_number=person.card_number,
        created_at=person.created_at,
        mobile=person.mobile,
        alt_phone=person.alt_phone,
        counted_days=counted_days,
        via_inclusion=via_inclusion,
    )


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
        result.outcomes.append(_outcome(person, kept=False, reason=reason))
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
            _cohort_member(person, counted.get(sevadar_id, 0), via_inclusion=False)
        )
        result.outcomes.append(_outcome(person, kept=True, reason=REASON_KEPT))


def _untimed(rows: list[_UntimedRow], people: dict[str, _Person]) -> list[UntimedAttendance]:
    return [
        UntimedAttendance(
            attendance_id=row.attendance_id,
            sevadar_id=row.sevadar_id,
            business_day=row.business_day,
            card_number=people[row.sevadar_id].card_number,
            name=people[row.sevadar_id].name,
        )
        for row in rows
    ]


def select_cohort(db: Session, audience: CommsAudience, *, as_of: date) -> SelectionResult:
    """Evaluate every team seva holder and keep those who pass each step in order."""
    settings = CommsAudienceRead.from_audience(audience)
    scopes = _load_area_scopes(db, settings)
    holders = _team_holders(scopes.team, as_of)
    areas = _load_seva_areas(db, holders, as_of)
    people = _load_people(db, holders)
    excluded = _excluded_sevadars(db, audience.id)
    result = SelectionResult(
        members=[], outcomes=[], step_counts=[], untimed_attendance=[], untimed_total=0
    )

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
    counted, untimed, untimed_total = _attendance(db, settings, remaining, other_holders, as_of)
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
    result.untimed_total = untimed_total
    return result


def _load_number_entries(db: Session, audience_id: str) -> _NumberEntries:
    rows = db.execute(
        select(col(CommsListEntry.list_kind), col(CommsListEntry.phone_e164))
        .where(
            CommsListEntry.audience_id == audience_id,
            CommsListEntry.target_kind == TargetKind.NUMBER.value,
            CommsListEntry.removed_at.is_(None),
        )
        .order_by(col(CommsListEntry.created_at), col(CommsListEntry.id))
    ).all()
    # The route stores list numbers already normalised to E.164.
    return _NumberEntries(
        excluded=frozenset(
            phone for kind, phone in rows if kind == ListKind.EXCLUDE.value and phone is not None
        ),
        included=tuple(
            phone for kind, phone in rows if kind == ListKind.INCLUDE.value and phone is not None
        ),
    )


def _apply_sevadar_inclusions(
    members: list[CohortMember],
    included: dict[str, _Person],
    outcomes: dict[str, CandidateOutcome],
) -> list[CohortMember]:
    merged = {member.sevadar_id: member for member in members}
    for sevadar_id in sorted(included):
        current = merged.get(sevadar_id)
        member = (
            _cohort_member(included[sevadar_id], 0, via_inclusion=True)
            if current is None
            else replace(current, via_inclusion=True)
        )
        merged[sevadar_id] = member
        outcomes[sevadar_id] = _outcome(member, kept=True, reason=REASON_INCLUDED)
    return list(merged.values())


def _sort_key(member: CohortMember) -> tuple[bool, int, datetime, str]:
    return (
        member.card_number is None,
        member.card_number or 0,
        member.created_at,
        member.sevadar_id,
    )


def _drop_excluded_numbers(
    members: list[CohortMember],
    excluded: frozenset[str],
    outcomes: dict[str, CandidateOutcome],
) -> list[CohortMember]:
    kept: list[CohortMember] = []
    for member in members:
        if not member.via_inclusion and normalise_phone(member.mobile).e164 in excluded:
            outcomes[member.sevadar_id] = _outcome(
                member, kept=False, reason=REASON_NUMBER_EXCLUDED
            )
            continue
        kept.append(member)
    return kept


def _free_number(
    member: CohortMember,
    mobile: str,
    owners: dict[str, int | None],
    excluded: frozenset[str],
) -> tuple[str, str] | None:
    if mobile not in owners:
        return mobile, SOURCE_MOBILE
    alternate = normalise_phone(member.alt_phone)
    if alternate.kind != PhoneKind.INTERNATIONAL or alternate.e164 is None:
        return None
    if alternate.e164 in owners:
        return None
    if alternate.e164 in excluded and not member.via_inclusion:
        return None
    return alternate.e164, SOURCE_ALTERNATE


def _shared_reason(owner_card: int | None) -> str:
    if owner_card is None:
        return "Shares number with a sevadar with no card"
    return f"Shares number with card {owner_card}"


def _assign_numbers(
    result: SelectionResult,
    members: list[CohortMember],
    excluded: frozenset[str],
    outcomes: dict[str, CandidateOutcome],
) -> dict[str, int | None]:
    """Give each member in sort order a number they own; return number -> owner's card."""
    owners: dict[str, int | None] = {}
    result.members = []
    for member in members:
        mobile = normalise_phone(member.mobile)
        if mobile.e164 is None or not mobile.exportable:
            result.action_needed.append(
                ActionNeeded(
                    card_number=member.card_number,
                    sevadar_id=member.sevadar_id,
                    name=member.name,
                    kind=mobile.kind,
                )
            )
            reason = _UNUSABLE_MOBILE_REASONS[mobile.kind]
            outcomes[member.sevadar_id] = _outcome(member, kept=False, reason=reason)
            continue
        chosen = _free_number(member, mobile.e164, owners, excluded)
        if chosen is None:
            reason = _shared_reason(owners[mobile.e164])
            outcomes[member.sevadar_id] = _outcome(member, kept=False, reason=reason)
            continue
        e164, source = chosen
        owners[e164] = member.card_number
        result.members.append(member)
        result.numbers.append(
            SelectedNumber(
                e164=e164,
                sevadar_id=member.sevadar_id,
                card_number=member.card_number,
                name=member.name,
                source=source,
            )
        )
    return owners


def _add_included_numbers(
    result: SelectionResult, included: tuple[str, ...], owners: dict[str, int | None]
) -> None:
    for e164 in included:
        if e164 in owners:
            continue
        owners[e164] = None
        result.numbers.append(
            SelectedNumber(
                e164=e164,
                sevadar_id=None,
                card_number=None,
                name=None,
                source=SOURCE_INCLUDED_NUMBER,
            )
        )


def evaluate_audience(db: Session, audience: CommsAudience, *, as_of: date) -> SelectionResult:
    """Select the cohort, then apply list entries, phone rules and number ownership.

    `members` ends as the exported sevadars in sort order, and every evaluated
    sevadar has exactly one outcome.
    """
    result = select_cohort(db, audience, as_of=as_of)
    included = _load_people(db, _entry_sevadars(audience.id, ListKind.INCLUDE))
    entries = _load_number_entries(db, audience.id)
    outcomes = {outcome.sevadar_id: outcome for outcome in result.outcomes}
    members = _apply_sevadar_inclusions(result.members, included, outcomes)
    result.step_counts.append((STEP_INCLUSIONS, len(members)))
    members.sort(key=_sort_key)
    members = _drop_excluded_numbers(members, entries.excluded, outcomes)
    result.step_counts.append((STEP_NUMBER_EXCLUSIONS, len(members)))
    owners = _assign_numbers(result, members, entries.excluded, outcomes)
    result.step_counts.append((STEP_EXPORTABLE, len(members) - len(result.action_needed)))
    _add_included_numbers(result, entries.included, owners)
    result.step_counts.append((STEP_UNIQUE_NUMBERS, len(result.numbers)))
    result.outcomes = list(outcomes.values())
    return result
