"""Plan 09 attendance provenance migration and API ownership coverage."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import event, text
from sqlmodel import Session, create_engine, select

from app.api.routes.attendance import lock_active_sevadar, record_attendance
from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.core.time import utc_now
from app.models.attendance import (
    AttendanceCaptureMethod,
    AttendanceCreate,
    AttendanceProvenanceConfidence,
    AttendanceSource,
)
from app.models.centre import Centre
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.auth import EffectiveAccess
from app.tests.conftest import _run_migrations

pytestmark = [pytest.mark.integration, pytest.mark.regression]


def test_attendance_provenance_migration_classifies_legacy_rows(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'attendance-provenance.db'}"
    _run_migrations(db_url, "0039_site_scope_recovery")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    created_at = datetime(2026, 1, 1, 12, 0)
    with Session(engine) as session:
        session.execute(
            text(
                "INSERT INTO centre (id, name, code, is_active, created_at, updated_at) "
                "VALUES ('centre-1', 'Melbourne', 'MEL', 1, :created_at, :created_at)"
            ),
            {"created_at": created_at},
        )
        session.execute(
            text(
                "INSERT INTO member "
                "(id, centre_id, status, contact_preference, created_at, updated_at) "
                "VALUES ('member-1', 'centre-1', 'ACTIVE', 'UNSPECIFIED', :created_at, :created_at)"
            ),
            {"created_at": created_at},
        )
        session.execute(
            text(
                "INSERT INTO sevadar (id, member_id, status, created_at, updated_at) "
                "VALUES ('sevadar-1', 'member-1', 'ACTIVE', :created_at, :created_at)"
            ),
            {"created_at": created_at},
        )
        session.execute(
            text(
                "INSERT INTO sevadar_attendance "
                "(id, sevadar_id, start_time, source, created_at, updated_at) VALUES "
                "('attendance-qr', 'sevadar-1', :start_time, 'QR', :created_at, :created_at), "
                "('attendance-legacy', 'sevadar-1', :start_time, 'LEGACY', "
                ":created_at, :created_at)"
            ),
            {"start_time": created_at, "created_at": created_at},
        )
        session.commit()
    engine.dispose()

    _run_migrations(db_url, "0053_utc_datetime_authority")

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        rows = session.execute(
            text(
                "SELECT id, capture_method, provenance_confidence, recorded_at, "
                "event_time, business_day "
                "FROM sevadar_attendance ORDER BY id"
            )
        ).all()
    engine.dispose()

    assert rows == [
        (
            "attendance-legacy",
            "IMPORT",
            "UNKNOWN",
            str(created_at),
            "2026-01-01 01:00:00",
            "2026-01-01",
        ),
        (
            "attendance-qr",
            "IMPORT",
            "UNKNOWN",
            str(created_at),
            "2026-01-01 01:00:00",
            "2026-01-01",
        ),
    ]

    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        with pytest.raises(RuntimeError, match="Cannot downgrade UTC datetime authority"):
            command.downgrade(config, "0039_site_scope_recovery")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url

    empty_db_url = f"sqlite:///{tmp_path / 'attendance-provenance-empty.db'}"
    _run_migrations(empty_db_url, "0053_utc_datetime_authority")
    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = empty_db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", empty_db_url)
        command.downgrade(config, "0039_site_scope_recovery")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url

    engine = create_engine(empty_db_url, connect_args=engine_connect_args(empty_db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        columns = session.execute(text("PRAGMA table_info('sevadar_attendance')")).all()
    engine.dispose()
    assert not {
        "capture_method",
        "provenance_confidence",
        "recorded_at",
        "card_reference",
        "import_batch_id",
        "manual_reason",
    } & {row[1] for row in columns}


def test_attendance_api_assigns_manual_capture_server_side(migrated_session: Session) -> None:
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    migrated_session.add(centre)
    migrated_session.add(
        User(id="operator-1", username="operator-1", email="operator-1@example.org")
    )
    role = migrated_session.exec(select(RoleModel).where(RoleModel.name == "NATIONAL_ADMIN")).one()
    migrated_session.add(UserCentreRole(user_id="operator-1", role_id=role.id, centre_id=None))
    migrated_session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Attendance",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    migrated_session.add(sangat)
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    migrated_session.add(sevadar)
    migrated_session.commit()

    access = EffectiveAccess(
        national_permissions=frozenset(),
        # 1 Jan is past the manual day limit; an approver saves it without review.
        centre_permissions={centre.id: frozenset({"attendance.manual", "attendance.approve"})},
        role_names=("CENTRE_ADMIN",),
        is_national=False,
    )
    result = record_attendance(
        db=migrated_session,
        current_user=SimpleNamespace(id="operator-1"),
        access=access,
        sevadar_id=sevadar.id,
        body=AttendanceCreate(
            start_time=datetime(2026, 1, 1, 10, tzinfo=UTC),
            source=AttendanceSource.QR,
        ),
    )

    assert result.source == AttendanceSource.MANUAL
    assert result.capture_method == AttendanceCaptureMethod.MANUAL_ENTRY
    assert result.provenance_confidence == AttendanceProvenanceConfidence.CONFIRMED
    assert result.recorded_at is not None
    assert result.recorded_at.tzinfo == UTC
    assert result.event_time == result.start_time
    assert result.business_day == datetime(2026, 1, 1).date()


def _attendance_subject(
    session: Session, status: SevadarStatus = SevadarStatus.ACTIVE
) -> tuple[Sevadar, EffectiveAccess]:
    centre = Centre(name="Melbourne", code="MEL-ATT", state="VIC")
    session.add(centre)
    session.add(User(id="operator-1", username="operator-1", email="operator-1@example.org"))
    role = session.exec(select(RoleModel).where(RoleModel.name == "NATIONAL_ADMIN")).one()
    session.add(UserCentreRole(user_id="operator-1", role_id=role.id, centre_id=None))
    session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Attendance",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=status)
    session.add(sevadar)
    session.commit()
    return sevadar, EffectiveAccess(
        national_permissions=frozenset(),
        centre_permissions={centre.id: frozenset({"attendance.manual"})},
        role_names=("CENTRE_ADMIN",),
        is_national=False,
    )


def test_attendance_api_reports_actual_inactive_status(migrated_session: Session) -> None:
    sevadar, _ = _attendance_subject(migrated_session, SevadarStatus.BLOCKED)

    with pytest.raises(HTTPException) as error:
        lock_active_sevadar(migrated_session, sevadar.id)

    assert error.value.status_code == 409
    assert error.value.detail == (
        "Sevadar status is Blocked. Attendance can only be recorded for an Active sevadar."
    )


def test_attendance_api_rejects_future_and_non_positive_sessions(
    migrated_session: Session,
) -> None:
    sevadar, access = _attendance_subject(migrated_session)
    future = utc_now() + timedelta(minutes=5)
    with pytest.raises(HTTPException) as future_error:
        record_attendance(
            db=migrated_session,
            current_user=SimpleNamespace(id="operator-1"),
            access=access,
            sevadar_id=sevadar.id,
            body=AttendanceCreate(start_time=future),
        )
    assert future_error.value.status_code == 422
    assert future_error.value.detail == "Check-in time cannot be in the future"

    start = utc_now() - timedelta(hours=1)
    with pytest.raises(HTTPException) as equal_error:
        record_attendance(
            db=migrated_session,
            current_user=SimpleNamespace(id="operator-1"),
            access=access,
            sevadar_id=sevadar.id,
            body=AttendanceCreate(start_time=start, end_time=start),
        )
    assert equal_error.value.status_code == 422
    assert equal_error.value.detail == "End time must be after start time"


def test_attendance_api_rejects_ambiguous_centre_local_time(
    migrated_session: Session,
) -> None:
    centre = Centre(name="Melbourne", code="MEL-DST", state="VIC")
    migrated_session.add(centre)
    migrated_session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="DST",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    migrated_session.add(sangat)
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    migrated_session.add(sevadar)
    migrated_session.commit()

    access = EffectiveAccess(
        national_permissions=frozenset(),
        centre_permissions={centre.id: frozenset({"attendance.manual"})},
        role_names=("CENTRE_ADMIN",),
        is_national=False,
    )
    with pytest.raises(HTTPException) as error:
        record_attendance(
            db=migrated_session,
            current_user=SimpleNamespace(id="operator-1"),
            access=access,
            sevadar_id=sevadar.id,
            body=AttendanceCreate(
                start_time=datetime(2026, 4, 5, 2, 30),
                source=AttendanceSource.QR,
            ),
        )

    assert error.value.status_code == 422


def test_attendance_manual_reason_is_bounded() -> None:
    with pytest.raises(ValidationError):
        AttendanceCreate(manual_reason="x" * 501)
