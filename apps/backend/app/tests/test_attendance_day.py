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
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, create_engine

from app.api.routes.attendance import _centre_local_time, _centre_utc_time, _event_values
from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.models.attendance import AttendanceSource, SevadarAttendance
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar
from app.services.rotation_service import _sunday_days
from app.tests.conftest import _run_migrations, insert_historical_centre

pytestmark = [pytest.mark.integration, pytest.mark.regression]


def _insert_sevadar_pre_profile_kind(session: Session, *, centre_id: str) -> str:
    sangat = Sangat(
        centre_id=centre_id,
        first_name="Attendance",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.flush()
    sevadar_id = new_uuid()
    now = datetime(2026, 1, 1)
    session.execute(
        text(
            "INSERT INTO sevadar (id, sangat_id, status, created_at, updated_at) "
            "VALUES (:id, :sangat_id, 'PENDING', :now, :now)"
        ),
        {"id": sevadar_id, "sangat_id": sangat.id, "now": now},
    )
    session.flush()
    return sevadar_id


def test_business_day_is_authoritative_and_indexed(migrated_session: Session) -> None:
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    migrated_session.add(centre)
    migrated_session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Attendance",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    migrated_session.add(sangat)
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    migrated_session.add(sevadar)
    migrated_session.flush()
    attendance = SevadarAttendance(
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        start_time=datetime(2026, 1, 2, 12, 30),
        event_time=datetime(2026, 1, 2, 1, 30),
        business_day=datetime(2026, 1, 2).date(),
        source=AttendanceSource.MANUAL,
    )
    migrated_session.add(attendance)
    migrated_session.commit()

    columns = migrated_session.execute(text("PRAGMA table_xinfo('sevadar_attendance')")).all()
    index_rows = migrated_session.execute(text("PRAGMA index_list('sevadar_attendance')")).all()

    column_names = {row[1] for row in columns}
    assert "attendance_day" not in column_names
    assert {"business_day", "event_time", "event_end_time"} <= column_names
    index_names = {row[1] for row in index_rows}
    assert "ix_sevadar_attendance_sevadar_day" not in index_names
    assert "ix_sevadar_attendance_day_sevadar" not in index_names
    assert "ix_sevadar_attendance_business_day" in index_names
    assert (
        migrated_session.execute(
            text("SELECT business_day FROM sevadar_attendance WHERE id = :id"),
            {"id": attendance.id},
        ).scalar_one()
        == "2026-01-02"
    )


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


def test_naive_attendance_time_rejects_dst_gap_and_fold() -> None:
    timezone = ZoneInfo("Australia/Melbourne")

    assert _centre_utc_time(datetime(2026, 1, 1, 10), timezone) == datetime(2025, 12, 31, 23)
    with pytest.raises(ValueError, match="Invalid or ambiguous"):
        _centre_utc_time(datetime(2026, 4, 5, 2, 30), timezone)
    with pytest.raises(ValueError, match="Invalid or ambiguous"):
        _centre_utc_time(datetime(2026, 10, 4, 2, 30), timezone)


def test_attendance_day_migration_preserves_rows_and_reverses_shape(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'attendance-day.db'}"
    _run_migrations(db_url, "0047_default_seva_area_leaves")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        now = datetime(2026, 1, 1)
        centre = insert_historical_centre(session, name="Melbourne", code="MEL", state="VIC")
        sevadar_id = _insert_sevadar_pre_profile_kind(session, centre_id=centre.id)
        columns = session.execute(text("PRAGMA table_xinfo('sevadar_attendance')")).all()
        index_rows = session.execute(text("PRAGMA index_list('sevadar_attendance')")).all()
        assert "attendance_day" in {row[1] for row in columns}
        assert "ix_sevadar_attendance_sevadar_day" in {row[1] for row in index_rows}
        assert "ix_sevadar_attendance_day_sevadar" in {row[1] for row in index_rows}
        session.execute(
            text(
                "INSERT INTO sevadar_attendance "
                "(id, sevadar_id, start_time, event_time, business_day, source, "
                "capture_method, provenance_confidence, recorded_at, created_at, updated_at) "
                "VALUES ('attendance-1', :sevadar_id, :start_time, :event_time, "
                ":business_day, 'MANUAL', 'MANUAL_ENTRY', 'CONFIRMED', :recorded_at, "
                ":created_at, :updated_at)"
            ),
            {
                "sevadar_id": sevadar_id,
                "start_time": datetime(2026, 1, 2, 12, 30),
                "event_time": datetime(2026, 1, 2, 1, 30),
                "business_day": datetime(2026, 1, 2).date(),
                "recorded_at": now,
                "created_at": now,
                "updated_at": now,
            },
        )
        session.commit()
    engine.dispose()

    _run_migrations(db_url, "0052_seva_assignment_integrity")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        columns = session.execute(text("PRAGMA table_xinfo('sevadar_attendance')")).all()
        index_rows = session.execute(text("PRAGMA index_list('sevadar_attendance')")).all()
        column_names = {row[1] for row in columns}
        index_names = {row[1] for row in index_rows}
        assert "attendance_day" not in column_names
        assert {"business_day", "event_time", "event_end_time"} <= column_names
        assert "ix_sevadar_attendance_sevadar_day" not in index_names
        assert "ix_sevadar_attendance_day_sevadar" not in index_names
        assert "ix_sevadar_attendance_business_day" in index_names
        trigger_names = {
            row[0]
            for row in session.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
            )
        }
        assert {
            "trg_attendance_provenance_required_insert",
            "trg_attendance_provenance_required_update",
            "trg_sevadar_attendance_updated_at",
            "trg_sevadar_attendance_updated_at_not_null",
        } <= trigger_names
        preserved = session.execute(
            text(
                "SELECT event_time, business_day FROM sevadar_attendance WHERE id = 'attendance-1'"
            )
        ).one()
        assert str(preserved[0]) == "2026-01-02 01:30:00"
        assert str(preserved[1]) == "2026-01-02"

        with pytest.raises(IntegrityError, match="attendance provenance is required"):
            session.execute(
                text(
                    "INSERT INTO sevadar_attendance "
                    "(id, sevadar_id, source, created_at, updated_at) "
                    "VALUES ('invalid-attendance', :sevadar_id, 'MANUAL', :now, :now)"
                ),
                {"sevadar_id": sevadar_id, "now": now},
            )
        session.rollback()

        with pytest.raises(IntegrityError, match="attendance provenance is required"):
            session.execute(
                text(
                    "UPDATE sevadar_attendance SET capture_method = NULL WHERE id = 'attendance-1'"
                )
            )
        session.rollback()

        with pytest.raises(IntegrityError, match="updated_at cannot be NULL"):
            session.execute(
                text("UPDATE sevadar_attendance SET updated_at = NULL WHERE id = 'attendance-1'")
            )
        session.rollback()

        session.execute(
            text(
                "UPDATE sevadar_attendance SET updated_at = :updated_at WHERE id = 'attendance-1'"
            ),
            {"updated_at": datetime(2000, 1, 1)},
        )
        session.commit()
        updated_at = session.execute(
            text("SELECT updated_at FROM sevadar_attendance WHERE id = 'attendance-1'")
        ).scalar_one()
        assert str(updated_at) != "2000-01-01 00:00:00"
        assert len(str(updated_at)) == 19
    engine.dispose()

    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        command.downgrade(config, "0049_updated_at_authority")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        columns = session.execute(text("PRAGMA table_xinfo('sevadar_attendance')")).all()
        index_rows = session.execute(text("PRAGMA index_list('sevadar_attendance')")).all()
        attendance_day = next(row for row in columns if row[1] == "attendance_day")
        index_names = {row[1] for row in index_rows}
        assert attendance_day[6] == 2
        assert "ix_sevadar_attendance_business_day" not in index_names
        assert "ix_sevadar_attendance_sevadar_day" in index_names
        assert "ix_sevadar_attendance_day_sevadar" in index_names
        trigger_names = {
            row[0]
            for row in session.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
            )
        }
        assert {
            "trg_attendance_provenance_required_insert",
            "trg_attendance_provenance_required_update",
            "trg_sevadar_attendance_updated_at",
            "trg_sevadar_attendance_updated_at_not_null",
        } <= trigger_names
        assert (
            session.execute(
                text("SELECT business_day FROM sevadar_attendance WHERE id = 'attendance-1'")
            ).scalar_one()
            == "2026-01-02"
        )
    engine.dispose()


def test_event_values_keeps_local_business_day_at_dst_date_boundary() -> None:
    value = datetime(2026, 4, 4, 16, 30, tzinfo=UTC)

    local_time, event_time, business_day = _event_values(value, ZoneInfo("Australia/Melbourne"))

    assert local_time == datetime(2026, 4, 4, 16, 30)
    assert event_time == datetime(2026, 4, 4, 16, 30)
    assert business_day == datetime(2026, 4, 5).date()
