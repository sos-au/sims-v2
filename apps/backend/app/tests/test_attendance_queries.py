"""SQLite coverage for attendance summary and dashboard aggregates."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
from sqlmodel import Session

from app.api.routes.attendance import attendance_dashboard, list_attendance
from app.models.attendance import AttendanceSource, SevadarAttendance
from app.models.centre import Centre
from app.models.member import Member
from app.models.sevadar import Sevadar
from app.services.auth import EffectiveAccess

pytestmark = [pytest.mark.unit, pytest.mark.regression]


def _attendance_access(centre_id: str) -> EffectiveAccess:
    return EffectiveAccess(
        national_permissions=frozenset(),
        centre_permissions={centre_id: frozenset({"attendance.read"})},
        role_names=("CENTRE_ADMIN",),
        is_national=False,
    )


def test_attendance_aggregates_run_on_sqlite(session: Session) -> None:
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    session.add(centre)
    session.flush()
    member = Member(centre_id=centre.id, first_name="Attendance")
    session.add(member)
    session.flush()
    sevadar = Sevadar(member_id=member.id)
    session.add(sevadar)
    session.flush()

    today = date.today()
    first_start = datetime.combine(today - timedelta(days=2), time(9))
    second_start = datetime.combine(today - timedelta(days=1), time(9))
    session.add_all(
        [
            SevadarAttendance(
                sevadar_id=sevadar.id,
                start_time=first_start,
                end_time=first_start + timedelta(hours=2),
                source=AttendanceSource.MANUAL,
            ),
            SevadarAttendance(
                sevadar_id=sevadar.id,
                start_time=first_start + timedelta(hours=3),
                end_time=first_start + timedelta(hours=4),
                source=AttendanceSource.MANUAL,
            ),
            SevadarAttendance(
                sevadar_id=sevadar.id,
                start_time=second_start,
                end_time=second_start + timedelta(hours=2),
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
        date_from=today - timedelta(days=3),
        date_to=today,
        seva_area_id=None,
        sevadar_id=None,
        category=None,
        top=20,
    )

    assert history.total == 2
    assert history.summary.total_sessions == 2
    assert history.summary.sessions_this_year == 2
    assert dashboard.total_sessions == 2
    assert dashboard.by_sevadar[0].sessions == 2
