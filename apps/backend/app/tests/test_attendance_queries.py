"""SQLite coverage for attendance summary and dashboard aggregates."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
from sqlmodel import Session

from app.api.routes.attendance import attendance_dashboard, list_attendance
from app.core.time import centre_today
from app.models.attendance import AttendanceSource, SevadarAttendance
from app.models.centre import Centre
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar
from app.services.auth import EffectiveAccess

pytestmark = [pytest.mark.integration, pytest.mark.regression]


def _attendance_access(centre_id: str) -> EffectiveAccess:
    return EffectiveAccess(
        national_permissions=frozenset(),
        centre_permissions={centre_id: frozenset({"attendance.read"})},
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
