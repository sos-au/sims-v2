"""SQLite coverage for attendance summary and dashboard aggregates."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
from sqlalchemy import text
from sqlmodel import Session

from app.api.routes.attendance import attendance_dashboard, list_attendance
from app.core.sql import duration_minutes_expr
from app.core.time import centre_today
from app.models.attendance import AttendanceSource, SevadarAttendance
from app.models.centre import Centre
from app.models.sangat import GenderEnum, Sangat
from app.models.seva_area import EventType, SevaArea
from app.models.sevadar import Sevadar
from app.services.auth import EffectiveAccess

pytestmark = [pytest.mark.integration, pytest.mark.regression]


def _attendance_access(
    centre_id: str, permissions: frozenset[str] = frozenset({"attendance.read"})
) -> EffectiveAccess:
    return EffectiveAccess(
        national_permissions=frozenset(),
        centre_permissions={centre_id: permissions},
        role_names=("CENTRE_ADMIN",),
        is_national=False,
    )


def test_attendance_aggregates_run_on_sqlite(migrated_session: Session) -> None:
    session = migrated_session
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    session.add(centre)
    session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Attendance",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, birth_year=1990)
    session.add(sevadar)
    session.flush()
    empty_sangat = Sangat(
        centre_id=centre.id,
        first_name="No Start",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    session.add(empty_sangat)
    session.flush()
    empty_sevadar = Sevadar(sangat_id=empty_sangat.id)
    session.add(empty_sevadar)
    session.flush()

    today = date(2026, 7, 31)
    first_start = datetime.combine(today - timedelta(days=2), time(9))
    second_start = datetime.combine(today - timedelta(days=1), time(9))
    session.add_all(
        [
            SevadarAttendance(
                sevadar_id=sevadar.id,
                centre_id=centre.id,
                start_time=first_start,
                event_time=first_start,
                business_day=first_start.date(),
                end_time=first_start + timedelta(hours=2),
                event_end_time=first_start + timedelta(hours=2),
                source=AttendanceSource.MANUAL,
            ),
            SevadarAttendance(
                sevadar_id=sevadar.id,
                centre_id=centre.id,
                start_time=first_start + timedelta(hours=3),
                event_time=first_start + timedelta(hours=3),
                business_day=first_start.date(),
                end_time=first_start + timedelta(hours=4),
                event_end_time=first_start + timedelta(hours=4),
                source=AttendanceSource.MANUAL,
            ),
            SevadarAttendance(
                sevadar_id=sevadar.id,
                centre_id=centre.id,
                start_time=second_start,
                event_time=second_start,
                business_day=second_start.date(),
                end_time=second_start + timedelta(hours=2),
                event_end_time=second_start + timedelta(hours=2),
                source=AttendanceSource.MANUAL,
            ),
            SevadarAttendance(
                sevadar_id=empty_sevadar.id,
                centre_id=centre.id,
                source=AttendanceSource.MANUAL,
            ),
        ]
    )
    session.commit()
    access = _attendance_access(centre.id)

    history = list_attendance(
        db=session,
        current_user=None,
        access=access,
        sevadar_id=sevadar.id,
        limit=50,
        offset=0,
        date_from=None,
        date_to=None,
    )
    dashboard = attendance_dashboard(
        db=session,
        current_user=None,
        access=access,
        centre_id=centre.id,
        date_from=None,
        date_to=None,
        seva_area_id=None,
        sevadar_id=None,
        category=None,
        top=20,
    )

    assert history.total == 2
    assert history.summary.total_sessions == 2
    assert dashboard.total_sessions == 2
    assert dashboard.distinct_sevadars == 2
    assert dashboard.by_sevadar[0].sessions == 2
    assert dashboard.by_sevadar[0].age == centre_today(session, centre.id).year - 1990

    filtered = attendance_dashboard(
        db=session,
        current_user=None,
        access=access,
        centre_id=centre.id,
        date_from=today - timedelta(days=2),
        date_to=today - timedelta(days=2),
        seva_area_id=None,
        sevadar_id=None,
        category=None,
        top=20,
    )

    assert filtered.total_sessions == 1
    assert filtered.distinct_sevadars == 1
    assert filtered.by_sevadar[0].sessions == 1


def test_attendance_summary_has_no_total_hours(migrated_session: Session) -> None:
    session = migrated_session
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    session.add(centre)
    session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Summary",
        last_name="Singh",
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, birth_year=1990)
    session.add(sevadar)
    session.flush()
    start = datetime.combine(date(2026, 7, 30), time(9))
    session.add_all(
        [
            SevadarAttendance(
                sevadar_id=sevadar.id,
                centre_id=centre.id,
                start_time=start,
                event_time=start,
                business_day=start.date(),
                end_time=start + timedelta(hours=2),
                event_end_time=start + timedelta(hours=2),
                source=AttendanceSource.MANUAL,
            ),
            SevadarAttendance(
                sevadar_id=sevadar.id,
                centre_id=centre.id,
                start_time=start + timedelta(days=1),
                event_time=start + timedelta(days=1),
                business_day=(start + timedelta(days=1)).date(),
                source=AttendanceSource.MANUAL,
            ),
        ]
    )
    session.commit()

    history = list_attendance(
        db=session,
        current_user=None,
        access=_attendance_access(centre.id),
        sevadar_id=sevadar.id,
        limit=50,
        offset=0,
        date_from=None,
        date_to=None,
    )

    assert "total_hours" not in history.summary.model_dump()
    assert history.summary.total_sessions == 2


def test_attendance_history_filters_by_date_range(migrated_session: Session) -> None:
    """The profile history narrows to a range while the summary stays lifetime.

    The summary tiles report profile facts — total sessions, this year, last
    attended — so a range filter must not rewrite them. ``total`` does follow
    the filter, because the list renders "showing N most recent of total".
    """
    session = migrated_session
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    session.add(centre)
    session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Ranged",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, birth_year=1990)
    session.add(sevadar)
    session.flush()

    days = [date(2026, 1, 5), date(2026, 6, 10), date(2026, 7, 20)]
    for day in days:
        start = datetime.combine(day, time(9))
        session.add(
            SevadarAttendance(
                sevadar_id=sevadar.id,
                centre_id=centre.id,
                start_time=start,
                event_time=start,
                business_day=day,
                end_time=start + timedelta(hours=2),
                event_end_time=start + timedelta(hours=2),
                source=AttendanceSource.MANUAL,
            )
        )
    session.commit()
    access = _attendance_access(centre.id)

    def history(date_from: date | None, date_to: date | None):
        return list_attendance(
            db=session,
            current_user=None,
            access=access,
            sevadar_id=sevadar.id,
            limit=50,
            offset=0,
            date_from=date_from,
            date_to=date_to,
        )

    everything = history(None, None)
    assert everything.total == 3
    assert len(everything.items) == 3

    mid = history(date(2026, 6, 1), date(2026, 6, 30))
    assert [item.business_day for item in mid.items] == [date(2026, 6, 10)]
    assert mid.total == 1
    # Lifetime figures are unchanged by the filter.
    assert mid.summary.total_sessions == 3

    open_ended = history(date(2026, 6, 1), None)
    assert [item.business_day for item in open_ended.items] == [
        date(2026, 7, 20),
        date(2026, 6, 10),
    ]
    assert open_ended.total == 2

    none_in_range = history(date(2020, 1, 1), date(2020, 12, 31))
    assert none_in_range.items == []
    assert none_in_range.total == 0
    assert none_in_range.summary.total_sessions == 3


def test_attendance_summary_last_attended_is_latest_checkout(
    migrated_session: Session,
) -> None:
    """Last attended reports the checkout, falling back to check-in when open."""
    session = migrated_session
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    session.add(centre)
    session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Overnight",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, birth_year=1990)
    session.add(sevadar)
    session.flush()
    access = _attendance_access(centre.id)

    def summary():
        return list_attendance(
            db=session,
            current_user=None,
            access=access,
            sevadar_id=sevadar.id,
            limit=50,
            offset=0,
            date_from=None,
            date_to=None,
        ).summary

    check_in = datetime(2026, 7, 20, 22)
    check_out = datetime(2026, 7, 21, 2)
    session.add(
        SevadarAttendance(
            sevadar_id=sevadar.id,
            centre_id=centre.id,
            start_time=check_in,
            event_time=check_in,
            business_day=check_in.date(),
            end_time=check_out,
            event_end_time=check_out,
            source=AttendanceSource.MANUAL,
        )
    )
    session.commit()
    last = summary().last_attended
    assert last is not None
    assert last.replace(tzinfo=None) == check_out

    open_check_in = datetime(2026, 7, 25, 9)
    session.add(
        SevadarAttendance(
            sevadar_id=sevadar.id,
            centre_id=centre.id,
            start_time=open_check_in,
            event_time=open_check_in,
            business_day=open_check_in.date(),
            source=AttendanceSource.MANUAL,
        )
    )
    session.commit()
    last = summary().last_attended
    assert last is not None
    assert last.replace(tzinfo=None) == open_check_in


def test_dashboard_counts_a_late_night_check_in_in_the_local_month(
    migrated_session: Session,
) -> None:
    session = migrated_session
    centre = Centre(name="Melbourne", code="MEM", state="VIC")
    session.add(centre)
    session.flush()
    sangat = Sangat(
        centre_id=centre.id, first_name="Month", last_name="Kaur", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    session.add(sevadar)
    session.flush()
    # 09:00 on 1 October in Melbourne (UTC+10) is 23:00 on 30 September in UTC.
    utc_start = datetime(2026, 9, 30, 23, 0)
    session.add(
        SevadarAttendance(
            sevadar_id=sevadar.id,
            centre_id=centre.id,
            start_time=utc_start,
            event_time=utc_start,
            business_day=date(2026, 10, 1),
            source=AttendanceSource.MANUAL,
        )
    )
    session.commit()

    dashboard = attendance_dashboard(
        db=session,
        current_user=None,
        access=_attendance_access(centre.id),
        centre_id=centre.id,
        date_from=None,
        date_to=None,
        seva_area_id=None,
        sevadar_id=None,
        category=None,
        top=20,
    )

    assert [(m.month, m.sessions) for m in dashboard.by_month] == [("2026-10", 1)]
    assert dashboard.by_sevadar[0].months == {"2026-10": 1}


def _sevadar_with_sessions(
    session: Session, sessions: list[tuple[datetime, datetime]]
) -> tuple[Centre, Sevadar]:
    centre = Centre(name="Duration Centre", code="DUR", state="VIC")
    session.add(centre)
    session.flush()
    sangat = Sangat(
        centre_id=centre.id, first_name="Duration", last_name="Kaur", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    session.add(sevadar)
    session.flush()
    for start, end in sessions:
        session.add(
            SevadarAttendance(
                sevadar_id=sevadar.id,
                centre_id=centre.id,
                start_time=start,
                event_time=start,
                business_day=start.date(),
                end_time=end,
                event_end_time=end,
                source=AttendanceSource.MANUAL,
            )
        )
    session.commit()
    return centre, sevadar


OVERNIGHT_SESSION = (datetime(2026, 7, 20, 21, 45), datetime(2026, 7, 21, 1, 0))
PART_MINUTE_SESSION = (datetime(2026, 7, 22, 8, 45, 30), datetime(2026, 7, 22, 12, 0))


@pytest.mark.parametrize(
    ("sessions", "minutes"),
    [([OVERNIGHT_SESSION], 195), ([PART_MINUTE_SESSION], 194)],
    ids=["exact-195", "part-minute-rounds-down"],
)
def test_duration_is_exact_whole_minutes(
    migrated_session: Session, sessions: list[tuple[datetime, datetime]], minutes: int
) -> None:
    centre, sevadar = _sevadar_with_sessions(migrated_session, sessions)
    (item,) = _list_items(migrated_session, centre, sevadar, {"attendance.read"})
    assert item.duration_minutes == minutes


def test_duration_total_adds_exact_minutes(migrated_session: Session) -> None:
    _, sevadar = _sevadar_with_sessions(migrated_session, [OVERNIGHT_SESSION, PART_MINUTE_SESSION])
    duration = duration_minutes_expr("event_time", "event_end_time", migrated_session)
    total = migrated_session.execute(
        text(f"SELECT SUM({duration}) FROM sevadar_attendance WHERE sevadar_id = :sid"),
        {"sid": sevadar.id},
    ).scalar()
    assert total == 389


def _row_with_area(session: Session, *, area_names: list[str], reason: str | None):
    centre = Centre(name="Area Centre", code="ARC", state="VIC")
    session.add(centre)
    session.flush()
    sangat = Sangat(
        centre_id=centre.id, first_name="Area", last_name="Kaur", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    event_type = EventType(code="ET-AREA", name="Area type")
    session.add_all([sevadar, event_type])
    session.flush()
    for index, name in enumerate(area_names):
        area = SevaArea(
            parent_centre_id=centre.id,
            event_type_id=event_type.id,
            name=name,
            code=f"AREA.{index}",
            depth=0,
        )
        session.add(area)
        session.flush()
        start = datetime(2026, 7, 1 + index, 9)
        session.add(
            SevadarAttendance(
                sevadar_id=sevadar.id,
                centre_id=centre.id,
                seva_area_id=area.id,
                start_time=start,
                event_time=start,
                business_day=start.date(),
                source=AttendanceSource.MANUAL,
                manual_reason=reason,
            )
        )
    session.commit()
    return centre, sevadar


def _list_items(session: Session, centre: Centre, sevadar: Sevadar, permissions: set[str]):
    return list_attendance(
        db=session,
        current_user=None,
        access=_attendance_access(centre.id, frozenset(permissions)),
        sevadar_id=sevadar.id,
        limit=50,
        offset=0,
        date_from=None,
        date_to=None,
    ).items


def test_list_hides_area_and_comment_from_viewer(migrated_session: Session) -> None:
    centre, sevadar = _row_with_area(migrated_session, area_names=["Kitchen"], reason="Late scan")
    (item,) = _list_items(migrated_session, centre, sevadar, {"attendance.read"})
    assert item.seva_area is None
    assert item.manual_reason is None


@pytest.mark.parametrize("permission", ["attendance.edit", "attendance.approve"])
def test_list_shows_area_and_comment_to_editor_and_approver(
    migrated_session: Session, permission: str
) -> None:
    centre, sevadar = _row_with_area(migrated_session, area_names=["Kitchen"], reason="Late scan")
    (item,) = _list_items(migrated_session, centre, sevadar, {"attendance.read", permission})
    assert item.seva_area == "Kitchen"
    assert item.manual_reason == "Late scan"


def test_list_never_sends_attendance_register_area(migrated_session: Session) -> None:
    centre, sevadar = _row_with_area(
        migrated_session, area_names=["Attendance Register", " attendance register "], reason=None
    )
    items = _list_items(migrated_session, centre, sevadar, {"attendance.read", "attendance.edit"})
    assert len(items) == 2
    assert all(item.seva_area is None for item in items)
