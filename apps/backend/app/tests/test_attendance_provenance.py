"""Plan 09 attendance provenance migration and API ownership coverage."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import event, text
from sqlmodel import Session, create_engine

from app.api.routes.attendance import record_attendance
from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.models.attendance import (
    AttendanceCaptureMethod,
    AttendanceCreate,
    AttendanceProvenanceConfidence,
    AttendanceSource,
)
from app.models.centre import Centre
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar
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

    _run_migrations(db_url)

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
        with pytest.raises(RuntimeError, match="without losing event metadata"):
            command.downgrade(config, "0039_site_scope_recovery")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url

    empty_db_url = f"sqlite:///{tmp_path / 'attendance-provenance-empty.db'}"
    _run_migrations(empty_db_url)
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
    migrated_session.flush()
    sangat = Sangat(centre_id=centre.id, first_name="Attendance")
    migrated_session.add(sangat)
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    migrated_session.add(sevadar)
    migrated_session.commit()

    access = EffectiveAccess(
        national_permissions=frozenset(),
        centre_permissions={centre.id: frozenset({"attendance.write"})},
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


def test_attendance_manual_reason_is_bounded() -> None:
    with pytest.raises(ValidationError):
        AttendanceCreate(manual_reason="x" * 501)
