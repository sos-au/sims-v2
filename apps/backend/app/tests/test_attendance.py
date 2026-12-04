"""Attendance centre resolution regression coverage."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlmodel import Session, select

from app.api.routes.attendance import record_attendance
from app.models.attendance import (
    AttendanceCaptureMethod,
    AttendanceCreate,
    AttendanceSource,
    SevadarAttendance,
)
from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.operational_placement import SevadarOperationalPlacement
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.auth import EffectiveAccess

pytestmark = [pytest.mark.integration, pytest.mark.regression]


def test_attendance_without_requested_centre_uses_deployment_centre(
    migrated_session: Session,
) -> None:
    home = Centre(name="Adelaide", code="ADL-ATT", state="SA")
    deployment = Centre(name="Melbourne", code="MEL-ATT", state="VIC")
    migrated_session.add_all([home, deployment])
    migrated_session.flush()

    sangat = Sangat(
        centre_id=home.id,
        first_name="Visiting",
        last_name="Sevadar",
        gender=GenderEnum.FEMALE,
    )
    migrated_session.add(sangat)
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    migrated_session.add(sevadar)
    migrated_session.flush()
    migrated_session.add(
        SevadarOperationalPlacement(
            sevadar_id=sevadar.id,
            centre_id=deployment.id,
            valid_from=datetime.now(UTC) - timedelta(days=1),
        )
    )
    migrated_session.add(DatabaseCentre(centre_id=deployment.id))
    migrated_session.add(
        User(
            id="deployment-operator",
            username="deployment-operator",
            email="deployment-operator@example.org",
        )
    )
    role = migrated_session.exec(select(RoleModel).where(RoleModel.name == "NATIONAL_ADMIN")).one()
    migrated_session.add(
        UserCentreRole(user_id="deployment-operator", role_id=role.id, centre_id=None)
    )
    migrated_session.commit()

    access = EffectiveAccess(
        national_permissions=frozenset(),
        # 1 Jan is past the manual day limit; an approver saves it without review.
        centre_permissions={deployment.id: frozenset({"attendance.manual", "attendance.approve"})},
        role_names=("CENTRE_ADMIN",),
        is_national=False,
    )
    result = record_attendance(
        db=migrated_session,
        current_user=SimpleNamespace(id="deployment-operator"),
        access=access,
        sevadar_id=sevadar.id,
        body=AttendanceCreate(
            start_time=datetime(2026, 1, 1, 10),
            source=AttendanceSource.QR,
        ),
    )

    assert result.event_time == datetime(2025, 12, 31, 23, tzinfo=UTC)
    assert result.business_day == datetime(2026, 1, 1).date()
    stored = migrated_session.get(SevadarAttendance, result.id)
    assert stored is not None
    assert stored.centre_id == deployment.id


def test_manual_entry_ignores_open_v1_row_on_the_same_day(migrated_session: Session) -> None:
    centre = Centre(name="Manual Entry Centre", code="MAN-V1", state="VIC")
    migrated_session.add(centre)
    migrated_session.flush()
    sangat = Sangat(
        centre_id=centre.id, first_name="Manual", last_name="Entry", gender=GenderEnum.FEMALE
    )
    migrated_session.add(sangat)
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    migrated_session.add(sevadar)
    migrated_session.flush()
    v1_start = datetime(2025, 12, 31, 21)
    v1 = SevadarAttendance(
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        start_time=v1_start,
        event_time=v1_start,
        business_day=date(2026, 1, 1),
        source=AttendanceSource.LEGACY,
        capture_method=AttendanceCaptureMethod.IMPORT,
    )
    migrated_session.add_all(
        [
            v1,
            DatabaseCentre(centre_id=centre.id),
            User(id="manual-v1", username="manual-v1", email="manual-v1@example.org"),
        ]
    )
    role = migrated_session.exec(select(RoleModel).where(RoleModel.name == "NATIONAL_ADMIN")).one()
    migrated_session.add(UserCentreRole(user_id="manual-v1", role_id=role.id, centre_id=None))
    migrated_session.commit()
    access = EffectiveAccess(
        national_permissions=frozenset(),
        centre_permissions={centre.id: frozenset({"attendance.manual", "attendance.approve"})},
        role_names=("CENTRE_ADMIN",),
        is_national=False,
    )

    def record(hour: int):
        return record_attendance(
            db=migrated_session,
            current_user=SimpleNamespace(id="manual-v1"),
            access=access,
            sevadar_id=sevadar.id,
            body=AttendanceCreate(start_time=datetime(2026, 1, 1, hour)),
        )

    result = record(10)
    with pytest.raises(HTTPException) as refused:
        record(11)

    assert result.source == AttendanceSource.MANUAL
    assert result.business_day == date(2026, 1, 1)
    assert refused.value.status_code == 409
    migrated_session.expire_all()
    stored_v1 = migrated_session.get(SevadarAttendance, v1.id)
    assert stored_v1 is not None
    assert stored_v1.end_time is None
