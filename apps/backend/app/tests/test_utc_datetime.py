"""UTC datetime persistence and migration coverage."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime
from importlib import import_module
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlmodel import Session, create_engine

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.core.time import as_utc
from app.models.attendance import AttendanceSource, SevadarAttendance
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar
from app.tests.conftest import _run_migrations, insert_historical_centre

pytestmark = [pytest.mark.integration, pytest.mark.regression]
_utc_from_local = import_module("app.alembic.versions.0053_utc_datetime_authority")._utc_from_local


def _sevadar(session: Session) -> tuple[Sevadar, Centre]:
    centre = Centre(name="UTC Centre", code="UTC-DT", state="VIC")
    session.add(centre)
    session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="UTC",
        last_name="Clock",
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    session.add(sevadar)
    session.commit()
    return sevadar, centre


def _insert_sevadar_pre_profile_kind(session: Session) -> str:
    """Seed a sevadar on schemas that predate ``profile_kind``."""
    centre = insert_historical_centre(session, name="UTC Centre", code="UTC-DT", state="VIC")
    sangat = Sangat(
        centre_id=centre.id,
        first_name="UTC",
        last_name="Clock",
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
    session.commit()
    return sevadar_id


def test_orm_datetime_values_are_aware_utc(migrated_session: Session) -> None:
    sevadar, centre = _sevadar(migrated_session)
    local = datetime(2026, 1, 1, 10, tzinfo=ZoneInfo("Australia/Melbourne"))
    attendance = SevadarAttendance(
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        start_time=local,
        event_time=local,
        business_day=local.date(),
        source=AttendanceSource.MANUAL,
    )
    migrated_session.add(attendance)
    migrated_session.commit()
    migrated_session.refresh(attendance)

    expected = local.astimezone(UTC)
    assert attendance.start_time == expected
    assert attendance.event_time == expected
    assert attendance.recorded_at.tzinfo == UTC
    assert attendance.created_at.tzinfo == UTC


def test_as_utc_normalises_naive_and_offset_values() -> None:
    assert as_utc(datetime(2026, 1, 1, 10)) == datetime(2026, 1, 1, 10, tzinfo=UTC)
    assert as_utc(datetime(2026, 1, 1, 10, tzinfo=ZoneInfo("Australia/Melbourne"))) == datetime(
        2025, 12, 31, 23, tzinfo=UTC
    )


def test_local_time_conversion_rejects_dst_gaps_and_folds() -> None:
    timezone = ZoneInfo("Australia/Melbourne")

    assert _utc_from_local(datetime(2026, 1, 1, 10), timezone) == datetime(2025, 12, 31, 23)
    with pytest.raises(RuntimeError, match="ambiguous or invalid"):
        _utc_from_local(datetime(2026, 4, 5, 2, 30), timezone)
    with pytest.raises(RuntimeError, match="ambiguous or invalid"):
        _utc_from_local(datetime(2026, 10, 4, 2, 30), timezone)


def test_utc_migration_replaces_local_attendance_instants(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'utc-datetime.db'}"
    _run_migrations(db_url, "0052_seva_assignment_integrity")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        sevadar_id = _insert_sevadar_pre_profile_kind(session)
        now = datetime(2026, 1, 1)
        session.execute(
            text(
                "INSERT INTO sevadar_attendance "
                "(id, sevadar_id, scheduled_time, start_time, business_day, event_time, "
                "source, capture_method, provenance_confidence, recorded_at, created_at, "
                "updated_at) "
                "VALUES (:id, :sevadar_id, :scheduled_time, :start_time, :business_day, "
                ":event_time, 'MANUAL', 'MANUAL_ENTRY', 'CONFIRMED', :now, :now, :now)"
            ),
            {
                "id": "utc-attendance-1",
                "sevadar_id": sevadar_id,
                "scheduled_time": datetime(2026, 1, 1, 10),
                "start_time": datetime(2026, 1, 1, 10),
                "business_day": date(2026, 1, 1),
                "event_time": datetime(2025, 12, 31, 23),
                "now": now,
            },
        )
        session.commit()
    engine.dispose()

    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", db_url)
    previous_db_url = os.environ.get("DB_URL")
    try:
        os.environ["DB_URL"] = db_url
        command.upgrade(config, "0053_utc_datetime_authority")
        with pytest.raises(RuntimeError, match="Cannot downgrade UTC datetime authority"):
            command.downgrade(config, "0052_seva_assignment_integrity")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            raw = session.execute(
                text(
                    "SELECT scheduled_time, start_time FROM sevadar_attendance "
                    "WHERE id = 'utc-attendance-1'"
                )
            ).one()
            # Stay on raw SQL: this revision predates sevadar_attendance.centre_id.
            assert str(raw.scheduled_time) == "2025-12-31 23:00:00"
            assert str(raw.start_time) == "2025-12-31 23:00:00"
    finally:
        engine.dispose()
