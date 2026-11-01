"""Comms Management cohort selection: team membership, attendance and filters."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import Session

from app.core.time import utc_now
from app.models.attendance import SevadarAttendance
from app.models.centre import Centre, CentreHierarchyRole
from app.models.comms import CommsAudience, CommsListEntry, ListKind, MembershipMode, TargetKind
from app.models.id_card import IdCard, IdCardStatus
from app.models.sangat import Sangat, SangatStatus
from app.models.seva import Seva, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Sevadar, SevadarStatus
from app.services.comms_selection import (
    MAX_UNTIMED_ROWS,
    AttendanceWindowError,
    CohortMember,
    SelectionResult,
    _load_attendance,
    select_cohort,
    window_start,
)

pytestmark = pytest.mark.unit

MELBOURNE = ZoneInfo("Australia/Melbourne")
AS_OF = date(2026, 10, 28)
MONDAY = date(2026, 10, 19)
TUESDAY = date(2026, 10, 20)
WEDNESDAY = date(2026, 10, 21)
SUNDAY = date(2026, 10, 25)


def _at(day: date, hour: int, minute: int) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute)


def _naive_utc(local: datetime) -> datetime:
    return local.replace(tzinfo=MELBOURNE).astimezone(UTC).replace(tzinfo=None)


class _World:
    """Synthetic centre with Property, Satsang and Administration categories."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.centre = self._centre("Test Centre Alpha", "TCA")
        self.event_type = EventType(code="ET-COMMS-SEL", name="Comms selection type")
        session.add(self.event_type)
        session.flush()
        self.property = self._area("Property", "PROP")
        self.pool = self._area("Pool", "PROP.POOL", self.property)
        self.kitchen = self._area("Kitchen", "PROP.KITCHEN", self.property)
        self.satsang = self._area("Satsang", "SAT")
        self.ushering = self._area("Ushering", "SAT.USHER", self.satsang)
        self.admin = self._area("Administration", "ADMIN")
        self.register = self._area("Attendance Register", "ADMIN.REG", self.admin)
        self.event = self.new_event("Regular seva", start=date(2026, 1, 1))
        self._next_card = 100
        self._audiences = 0
        session.commit()

    def _centre(self, name: str, code: str) -> Centre:
        centre = Centre(name=name, code=code, state="VIC")
        self.session.add(centre)
        self.session.flush()
        return centre

    def other_centre(self) -> Centre:
        return self._centre("Test Centre Beta", "TCB")

    def _area(self, name: str, code: str, parent: SevaArea | None = None) -> SevaArea:
        area = SevaArea(
            parent_centre_id=self.centre.id,
            parent_id=parent.id if parent else None,
            event_type_id=self.event_type.id,
            name=name,
            code=code,
            depth=0 if parent is None else parent.depth + 1,
        )
        self.session.add(area)
        self.session.flush()
        return area

    def new_event(
        self,
        name: str,
        *,
        start: date | None = None,
        end: date | None = None,
        active: bool = True,
    ) -> Event:
        event = Event(
            centre_id=self.centre.id,
            event_type_id=self.event_type.id,
            name=name,
            start_date=start,
            end_date=end,
            is_active=active,
        )
        self.session.add(event)
        self.session.flush()
        return event

    def sevadar(
        self,
        label: str,
        *areas: SevaArea,
        status: SevadarStatus = SevadarStatus.ACTIVE,
        member_status: SangatStatus = SangatStatus.ACTIVE,
        centre: Centre | None = None,
        mobile: str | None = None,
    ) -> Sevadar:
        sangat = Sangat(
            centre_id=(centre or self.centre).id,
            first_name="Test",
            last_name=f"Sevadar {label}",
            status=member_status,
            mobile=mobile,
        )
        self.session.add(sangat)
        self.session.flush()
        self._next_card += 1
        sevadar = Sevadar(sangat_id=sangat.id, status=status, simsv1_card_id=f"V{self._next_card}")
        self.session.add(sevadar)
        self.session.flush()
        for area in areas:
            self.seva(sevadar, area)
        self.session.commit()
        return sevadar

    def seva(
        self,
        sevadar: Sevadar,
        area: SevaArea,
        *,
        event: Event | None = None,
        status: SevaStatus = SevaStatus.ACTIVE,
        deleted: bool = False,
    ) -> Seva:
        seva = Seva(
            sevadar_id=sevadar.id,
            event_id=(event or self.event).id,
            seva_area_id=area.id,
            status=status,
            deleted_at=utc_now() if deleted else None,
        )
        self.session.add(seva)
        self.session.commit()
        return seva

    def attend(self, sevadar: Sevadar, local: datetime, **extra: object) -> SevadarAttendance:
        moment = _naive_utc(local)
        row = SevadarAttendance(
            sevadar_id=sevadar.id,
            centre_id=self.centre.id,
            business_day=local.date(),
            event_time=moment,
            start_time=moment,
            **extra,
        )
        self.session.add(row)
        self.session.commit()
        return row

    def attend_untimed(self, sevadar: Sevadar, day: date | None) -> SevadarAttendance:
        row = SevadarAttendance(sevadar_id=sevadar.id, centre_id=self.centre.id, business_day=day)
        self.session.add(row)
        self.session.commit()
        return row

    def audience(self, **overrides: object) -> CommsAudience:
        self._audiences += 1
        values: dict[str, object] = {
            "centre_id": self.centre.id,
            "name": f"Pool list {self._audiences}",
            "purpose": "PROPERTY_POOL_ACTIVE",
            "category_area_id": self.property.id,
            "team_area_id": self.pool.id,
            "membership_mode": MembershipMode.ONLY_SELECTED_IN_CATEGORY.value,
            "ignored_area_ids_json": json.dumps([self.register.id]),
            **overrides,
        }
        audience = CommsAudience(**values)
        self.session.add(audience)
        self.session.commit()
        return audience

    def exclude(self, audience: CommsAudience, sevadar: Sevadar, *, removed: bool = False) -> None:
        key = f"{audience.id}:{ListKind.EXCLUDE.value}:{sevadar.id}"
        self.session.add(
            CommsListEntry(
                audience_id=audience.id,
                list_kind=ListKind.EXCLUDE.value,
                target_kind=TargetKind.SEVADAR.value,
                sevadar_id=sevadar.id,
                reason="Test record",
                removed_at=utc_now() if removed else None,
                active_key=None if removed else key,
            )
        )
        self.session.commit()


@pytest.fixture
def world(session: Session) -> _World:
    return _World(session)


def _ids(result: SelectionResult) -> set[str]:
    return {member.sevadar_id for member in result.members}


def _reasons(result: SelectionResult) -> dict[str, str]:
    return {outcome.sevadar_id: outcome.reason for outcome in result.outcomes}


def _member(result: SelectionResult, sevadar: Sevadar) -> CohortMember:
    return next(member for member in result.members if member.sevadar_id == sevadar.id)


def test_modes(session: Session, world: _World) -> None:
    pool_only = world.sevadar("Pool Only", world.pool)
    pool_kitchen = world.sevadar("Pool Kitchen", world.pool, world.kitchen)
    pool_usher = world.sevadar("Pool Usher", world.pool, world.ushering)
    kitchen_only = world.sevadar("Kitchen Only", world.kitchen)

    expected = {
        MembershipMode.ONLY_SELECTED_IN_CATEGORY: {pool_only.id, pool_usher.id},
        MembershipMode.ONLY_SELECTED: {pool_only.id},
        MembershipMode.SELECTED_AND_OTHER: {pool_kitchen.id, pool_usher.id},
        MembershipMode.ANY_SELECTED: {pool_only.id, pool_kitchen.id, pool_usher.id},
    }
    for mode, members in expected.items():
        audience = world.audience(membership_mode=mode.value, attendance_enabled=False)
        result = select_cohort(session, audience, as_of=AS_OF)
        assert _ids(result) == members, mode
        evaluated = {outcome.sevadar_id for outcome in result.outcomes}
        assert kitchen_only.id not in evaluated
        assert result.step_counts[0] == ("Team membership", len(members))

    audience = world.audience(attendance_enabled=False)
    result = select_cohort(session, audience, as_of=AS_OF)
    assert _reasons(result)[pool_kitchen.id] == "Not in the team for this membership mode"
    assert _reasons(result)[pool_only.id] == "Kept"


def test_closed_and_ended_event_seva_do_not_count(session: Session, world: _World) -> None:
    control = world.sevadar("Control", world.pool)
    closed = world.sevadar("Closed")
    world.seva(closed, world.pool, status=SevaStatus.CLOSED)
    deleted = world.sevadar("Deleted")
    world.seva(deleted, world.pool, deleted=True)
    ended = world.sevadar("Ended")
    world.seva(ended, world.pool, event=world.new_event("Ended", end=date(2026, 9, 30)))
    future = world.sevadar("Future")
    world.seva(future, world.pool, event=world.new_event("Future", start=date(2026, 11, 15)))
    inactive = world.sevadar("Inactive")
    world.seva(inactive, world.pool, event=world.new_event("Inactive", active=False))
    closed_kitchen = world.sevadar("Closed Kitchen", world.pool)
    world.seva(closed_kitchen, world.kitchen, status=SevaStatus.CLOSED)

    audience = world.audience(
        membership_mode=MembershipMode.ONLY_SELECTED.value, attendance_enabled=False
    )
    result = select_cohort(session, audience, as_of=AS_OF)

    assert _ids(result) == {control.id, closed_kitchen.id}
    assert len(result.outcomes) == 2


def test_zero_attendance_excluded_and_threshold_boundary(session: Session, world: _World) -> None:
    zero = world.sevadar("Zero", world.pool)
    same_day = world.sevadar("Same Day", world.pool)
    world.attend(same_day, _at(TUESDAY, 9, 0))
    world.attend(same_day, _at(TUESDAY, 15, 0))
    two_days = world.sevadar("Two Days", world.pool)
    world.attend(two_days, _at(MONDAY, 9, 0))
    world.attend(two_days, _at(TUESDAY, 9, 0))
    discarded = world.sevadar("Discarded Rows", world.pool)
    kept_row = world.attend(discarded, _at(MONDAY, 9, 0))
    world.attend(discarded, _at(TUESDAY, 9, 0), void_reason="Test void")
    world.attend(discarded, _at(date(2026, 10, 22), 9, 0), deleted_at=utc_now())
    world.attend(discarded, _at(date(2026, 10, 23), 9, 0), superseded_by_id=kept_row.id)

    audience = world.audience(attendance_threshold=2)
    result = select_cohort(session, audience, as_of=AS_OF)

    assert _ids(result) == {two_days.id}
    assert _member(result, two_days).counted_days == 2
    reasons = _reasons(result)
    for sevadar in (zero, same_day, discarded):
        assert reasons[sevadar.id] == "Below attendance threshold"
    assert ("Attendance", 1) in result.step_counts


def test_window_boundary(session: Session, world: _World) -> None:
    start = window_start(AS_OF, 18)
    on_start = world.sevadar("On Start", world.pool)
    world.attend(on_start, _at(start, 10, 0))
    day_before = world.sevadar("Day Before", world.pool)
    world.attend(day_before, _at(start - timedelta(days=1), 10, 0))

    audience = world.audience(day_rules_json="[]")
    result = select_cohort(session, audience, as_of=AS_OF)

    assert _ids(result) == {on_start.id}


def test_window_start_clamps_month_end() -> None:
    assert window_start(date(2026, 3, 31), 18) == date(2024, 9, 30)
    assert window_start(date(2024, 2, 29), 12) == date(2023, 2, 28)
    assert window_start(date(2026, 10, 28), 18) == date(2025, 4, 28)


@pytest.mark.parametrize(("as_of", "months"), [(date(1, 1, 1), 18), (date(2026, 10, 28), -1)])
def test_window_start_raises_window_error_for_unusable_input(as_of: date, months: int) -> None:
    with pytest.raises(AttendanceWindowError):
        window_start(as_of, months)


def test_sunday_full_day_not_counted(session: Session, world: _World) -> None:
    sunday_only = world.sevadar("Sunday Only", world.pool)
    world.attend(sunday_only, _at(SUNDAY, 10, 0))
    sunday_monday = world.sevadar("Sunday Monday", world.pool)
    world.attend(sunday_monday, _at(SUNDAY, 10, 0))
    world.attend(sunday_monday, _at(MONDAY, 10, 0))

    result = select_cohort(session, world.audience(), as_of=AS_OF)

    assert _ids(result) == {sunday_monday.id}
    assert _member(result, sunday_monday).counted_days == 1


def test_wednesday_cutoff_for_other_seva_holder(session: Session, world: _World) -> None:
    before_cutoff = world.sevadar("Usher Early", world.pool, world.ushering)
    world.attend(before_cutoff, _at(WEDNESDAY, 17, 59))
    at_cutoff = world.sevadar("Usher Late", world.pool, world.ushering)
    world.attend(at_cutoff, _at(WEDNESDAY, 18, 0))
    pool_only = world.sevadar("Pool Late", world.pool)
    world.attend(pool_only, _at(WEDNESDAY, 18, 30))

    result = select_cohort(session, world.audience(), as_of=AS_OF)

    assert _ids(result) == {before_cutoff.id, pool_only.id}


def test_ignored_area_does_not_make_other_seva_holder(session: Session, world: _World) -> None:
    register = world.sevadar("Register", world.pool, world.register)
    world.attend(register, _at(WEDNESDAY, 18, 30))

    ignored = select_cohort(session, world.audience(), as_of=AS_OF)
    not_ignored = select_cohort(session, world.audience(ignored_area_ids_json="[]"), as_of=AS_OF)

    assert _ids(ignored) == {register.id}
    assert _ids(not_ignored) == set()


def test_daylight_saving_wednesdays(session: Session, world: _World) -> None:
    daylight, standard = date(2026, 4, 1), date(2026, 4, 8)
    early = world.sevadar("Usher Early", world.pool, world.ushering)
    world.attend(early, _at(daylight, 17, 59))
    world.attend(early, _at(standard, 17, 59))
    late = world.sevadar("Usher Late", world.pool, world.ushering)
    world.attend(late, _at(daylight, 18, 0))
    world.attend(late, _at(standard, 18, 0))

    result = select_cohort(session, world.audience(), as_of=AS_OF)

    assert _ids(result) == {early.id}
    assert _member(result, early).counted_days == 2


def test_attendance_loads_one_row_per_sevadar_day_with_first_check_in(
    session: Session, world: _World
) -> None:
    sevadar = world.sevadar("Grouped", world.pool)
    for hour in (15, 8, 12):
        world.attend(sevadar, _at(MONDAY, hour, 0))
    world.attend(sevadar, _at(TUESDAY, 9, 0))
    world.attend_untimed(sevadar, WEDNESDAY)

    days = _load_attendance(session, [sevadar.id], window_start(AS_OF, 18), AS_OF)

    assert len(days) == 2
    assert {day.business_day: day.first_check_in for day in days} == {
        MONDAY: _naive_utc(_at(MONDAY, 8, 0)).replace(tzinfo=UTC),
        TUESDAY: _naive_utc(_at(TUESDAY, 9, 0)).replace(tzinfo=UTC),
    }


def test_untimed_row_not_counted_and_listed(session: Session, world: _World) -> None:
    untimed = world.sevadar("Untimed", world.pool)
    row = world.attend_untimed(untimed, MONDAY)

    result = select_cohort(session, world.audience(), as_of=AS_OF)

    assert _ids(result) == set()
    assert len(result.untimed_attendance) == 1
    listed = result.untimed_attendance[0]
    assert listed.attendance_id == row.id
    assert listed.sevadar_id == untimed.id
    assert listed.business_day == MONDAY
    assert listed.name == "Test Sevadar Untimed"
    assert listed.card_number == 101
    assert result.untimed_total == 1


def test_untimed_row_in_importer_shape_listed_not_counted(session: Session, world: _World) -> None:
    undated = world.sevadar("Undated", world.pool)
    undated_row = world.attend_untimed(undated, None)
    dated = world.sevadar("Dated", world.pool)
    dated_row = world.attend_untimed(dated, MONDAY)
    world.attend_untimed(dated, window_start(AS_OF, 18) - timedelta(days=1))
    timed = world.sevadar("Timed", world.pool)
    world.attend(timed, _at(MONDAY, 9, 0))
    kitchen = world.sevadar("Kitchen Only", world.kitchen)
    world.attend_untimed(kitchen, None)

    result = select_cohort(session, world.audience(), as_of=AS_OF)

    assert _ids(result) == {timed.id}
    assert _reasons(result)[undated.id] == "Below attendance threshold"
    assert [(row.attendance_id, row.business_day) for row in result.untimed_attendance] == [
        (dated_row.id, MONDAY),
        (undated_row.id, None),
    ]
    assert result.untimed_total == 2


def test_untimed_rows_capped_with_true_total(session: Session, world: _World) -> None:
    sevadar = world.sevadar("Many Untimed", world.pool)
    total = MAX_UNTIMED_ROWS + 2
    session.add_all(
        SevadarAttendance(sevadar_id=sevadar.id, centre_id=world.centre.id) for _ in range(total)
    )
    session.commit()

    result = select_cohort(session, world.audience(), as_of=AS_OF)

    assert MAX_UNTIMED_ROWS == 500
    assert len(result.untimed_attendance) == MAX_UNTIMED_ROWS
    assert result.untimed_total == total


def test_status_and_centre_filters(session: Session, world: _World) -> None:
    kept = world.sevadar("Kept", world.pool)
    session.add(
        IdCard(
            centre_id=world.centre.id,
            sevadar_id=kept.id,
            card_code="VIC-0042",
            status=IdCardStatus.ACTIVE,
            active_key=kept.id,
            issued_at=datetime(2026, 1, 1, 12, 0, 0),
        )
    )
    session.commit()
    on_break = world.sevadar("On Break", world.pool, status=SevadarStatus.ON_BREAK)
    opted_out = world.sevadar("Opted Out", world.pool, member_status=SangatStatus.OPTOUT)
    interstate = world.sevadar("Interstate", world.pool, centre=world.other_centre())

    result = select_cohort(session, world.audience(attendance_enabled=False), as_of=AS_OF)

    assert _ids(result) == {kept.id}
    member = _member(result, kept)
    assert member.card_number == 42
    assert member.name == "Test Sevadar Kept"
    assert member.via_inclusion is False
    reasons = _reasons(result)
    assert reasons[on_break.id] == "Sevadar status On Break"
    assert reasons[opted_out.id] == "Member status OPTOUT"
    assert reasons[interstate.id] == "Member centre TCB"
    assert result.step_counts == [
        ("Team membership", 4),
        ("Sevadar exclusions", 4),
        ("Attendance", 4),
        ("Sevadar status", 3),
        ("Member status", 2),
        ("Member centre", 1),
    ]


def test_satellite_member_does_not_count_as_audience_centre(
    session: Session, world: _World
) -> None:
    satellite = Centre(
        name="Test Centre Satellite",
        code="TCS",
        state="VIC",
        hierarchy_role=CentreHierarchyRole.SATELLITE,
        parent_centre_id=world.centre.id,
    )
    session.add(satellite)
    session.commit()
    kept = world.sevadar("Main Centre", world.pool)
    satellite_member = world.sevadar("Satellite", world.pool, centre=satellite)

    result = select_cohort(session, world.audience(attendance_enabled=False), as_of=AS_OF)

    assert _ids(result) == {kept.id}
    assert _reasons(result)[satellite_member.id] == "Member centre TCS"


def test_sevadar_exclusion_removes_record_only(session: Session, world: _World) -> None:
    test_record = world.sevadar("Test Record", world.pool, mobile="0412 000 101")
    real = world.sevadar("Same Mobile", world.pool, mobile="0412 000 101")
    re_added = world.sevadar("Re Added", world.pool)
    audience = world.audience(attendance_enabled=False)
    world.exclude(audience, test_record)
    world.exclude(audience, re_added, removed=True)

    result = select_cohort(session, audience, as_of=AS_OF)

    assert _ids(result) == {real.id, re_added.id}
    assert _member(result, real).mobile == "0412 000 101"
    assert _reasons(result)[test_record.id] == "Sevadar excluded"
    assert ("Sevadar exclusions", 2) in result.step_counts
