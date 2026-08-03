"""Attendance day-key and cross-dialect query coverage."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlmodel import Session, create_engine

from app.api.routes.attendance import _centre_local_time
from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.models.attendance import AttendanceSource, SevadarAttendance
from app.models.centre import Centre
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar
from app.services.rotation_service import _sunday_days
from app.tests.conftest import _run_migrations

pytestmark = [pytest.mark.integration, pytest.mark.regression]


def test_attendance_day_is_generated_and_indexed(migrated_session: Session) -> None:
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    migrated_session.add(centre)
    migrated_session.flush()
    sangat = Sangat(centre_id=centre.id, first_name="Attendance")
    migrated_session.add(sangat)
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    migrated_session.add(sevadar)
    migrated_session.flush()
    attendance = SevadarAttendance(
        sevadar_id=sevadar.id,
        start_time=datetime(2026, 1, 2, 12, 30),
        source=AttendanceSource.MANUAL,
    )
    migrated_session.add(attendance)
    migrated_session.commit()

    day = migrated_session.execute(
        text("SELECT attendance_day FROM sevadar_attendance WHERE id = :id"),
        {"id": attendance.id},
    ).one()
    index_rows = migrated_session.execute(text("PRAGMA index_list('sevadar_attendance')")).all()

    assert str(day[0]) == "2026-01-02"
    index_names = {row[1] for row in index_rows}
    assert "ix_sevadar_attendance_sevadar_day" in index_names
    assert "ix_sevadar_attendance_day_sevadar" in index_names


def test_sunday_day_generation_is_bounded() -> None:
    sundays = _sunday_days(datetime(2026, 1, 1).date(), datetime(2026, 1, 31).date())

    assert sundays == [
        datetime(2026, 1, 4).date(),
        datetime(2026, 1, 11).date(),
        datetime(2026, 1, 18).date(),
        datetime(2026, 1, 25).date(),
    ]


def test_aware_attendance_time_is_converted_to_centre_local() -> None:
    value = datetime(2026, 1, 1, 13, 30, tzinfo=UTC)

    assert _centre_local_time(value, ZoneInfo("Australia/Melbourne")) == datetime(2026, 1, 2, 0, 30)


def test_attendance_day_upgrade_preserves_existing_rows(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'attendance-day.db'}"
    _run_migrations(db_url, "0034_identifier_aliases")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    now = datetime(2026, 1, 1)
    with Session(engine) as session:
        session.execute(
            text(
                "INSERT INTO centre (id, name, code, is_active, created_at, updated_at) "
                "VALUES ('centre-1', 'Melbourne', 'MEL', 1, :now, :now)"
            ),
            {"now": now},
        )
        session.execute(
            text(
                "INSERT INTO member "
                "(id, centre_id, status, contact_preference, created_at, updated_at) "
                "VALUES ('member-1', 'centre-1', 'ACTIVE', 'UNSPECIFIED', :now, :now)"
            ),
            {"now": now},
        )
        session.execute(
            text(
                "INSERT INTO sevadar (id, member_id, status, created_at, updated_at) "
                "VALUES ('sevadar-1', 'member-1', 'ACTIVE', :now, :now)"
            ),
            {"now": now},
        )
        session.execute(
            text(
                "INSERT INTO sevadar_attendance "
                "(id, sevadar_id, start_time, source, created_at, updated_at) "
                "VALUES ('attendance-1', 'sevadar-1', :start_time, 'MANUAL', :now, :now)"
            ),
            {"start_time": datetime(2026, 1, 2, 12, 30), "now": now},
        )
        session.commit()
    engine.dispose()

    _run_migrations(db_url, "0039_site_scope_recovery")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        row = session.execute(
            text("SELECT attendance_day FROM sevadar_attendance WHERE id = 'attendance-1'")
        ).one()
        assert str(row[0]) == "2026-01-02"
    engine.dispose()

    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        command.downgrade(config, "0034_identifier_aliases")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        columns = session.execute(text("PRAGMA table_xinfo('sevadar_attendance')")).all()
        assert "attendance_day" not in {row[1] for row in columns}
    engine.dispose()
