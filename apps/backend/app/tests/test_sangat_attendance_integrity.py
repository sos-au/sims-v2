"""Database and request-boundary checks for Plan 12 headcount integrity."""

from __future__ import annotations

import os
from datetime import date, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, create_engine

from app.api.routes.sangat_attendance import create_sangat_attendance, update_sangat_attendance
from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.models.centre import Centre
from app.models.sangat_attendance import (
    SangatAttendance,
    SangatAttendanceCreate,
    SangatAttendanceUpdate,
)
from app.models.seva_area import Event, EventType
from app.models.user import User
from app.services.auth import EffectiveAccess
from app.tests.conftest import _run_migrations

pytestmark = [pytest.mark.integration, pytest.mark.regression]
COUNT_FIELDS = (
    "cars",
    "adults_main_hall",
    "adults_family_area",
    "children_family_area",
    "children_story_time",
    "children_life_talk",
    "sangat_in_buses",
)


def _event(session: Session) -> Event:
    centre = Centre(name="Melbourne", code="MEL")
    event_type = EventType(code="SATSANG", name="Satsang")
    session.add(centre)
    session.add(event_type)
    session.flush()
    event = Event(
        centre_id=centre.id,
        event_type_id=event_type.id,
        name="Regular Satsang",
    )
    session.add(event)
    session.flush()
    return event


def _access(event_row: Event) -> EffectiveAccess:
    return EffectiveAccess(
        national_permissions=frozenset(),
        centre_permissions={event_row.centre_id: frozenset()},
        role_names=(),
        is_national=False,
    )


def test_headcount_request_rejects_negative_values() -> None:
    for field in COUNT_FIELDS:
        with pytest.raises(ValidationError):
            SangatAttendanceCreate(
                event_id="event", attendance_date=date(2026, 8, 2), **{field: -1}
            )


def test_headcount_update_rejects_explicit_null_values() -> None:
    for field in COUNT_FIELDS:
        with pytest.raises(ValidationError):
            SangatAttendanceUpdate(**{field: None})


@pytest.mark.parametrize("field", COUNT_FIELDS)
def test_database_rejects_negative_headcounts(migrated_session: Session, field: str) -> None:
    event = _event(migrated_session)
    migrated_session.add(
        SangatAttendance(
            event_id=event.id,
            attendance_date=date(2026, 8, 2),
            **{field: -1},
        )
    )
    with pytest.raises(IntegrityError):
        migrated_session.commit()


def test_database_rejects_duplicate_days(migrated_session: Session) -> None:
    event = _event(migrated_session)
    migrated_session.add(SangatAttendance(event_id=event.id, attendance_date=date(2026, 8, 2)))
    migrated_session.commit()

    migrated_session.add(
        SangatAttendance(event_id=event.id, attendance_date=date(2026, 8, 2), cars=1)
    )
    with pytest.raises(IntegrityError):
        migrated_session.commit()
    migrated_session.rollback()


def test_update_duplicate_day_returns_conflict(migrated_session: Session) -> None:
    event = _event(migrated_session)
    first = SangatAttendance(event_id=event.id, attendance_date=date(2026, 8, 2))
    second = SangatAttendance(event_id=event.id, attendance_date=date(2026, 8, 3))
    migrated_session.add(first)
    migrated_session.add(second)
    migrated_session.commit()
    with pytest.raises(HTTPException) as error:
        update_sangat_attendance(
            db=migrated_session,
            current_user=User(username="tester"),
            access=_access(event),
            entry_id=second.id,
            body=SangatAttendanceUpdate(attendance_date=date(2026, 8, 2)),
        )

    assert error.value.status_code == 409


def test_create_duplicate_day_returns_conflict(migrated_session: Session) -> None:
    event = _event(migrated_session)
    migrated_session.add(SangatAttendance(event_id=event.id, attendance_date=date(2026, 8, 2)))
    migrated_session.commit()

    with pytest.raises(HTTPException) as error:
        create_sangat_attendance(
            db=migrated_session,
            current_user=User(username="tester"),
            access=_access(event),
            body=SangatAttendanceCreate(event_id=event.id, attendance_date=date(2026, 8, 2)),
        )

    assert error.value.status_code == 409


def test_integrity_migration_preserves_updated_at_trigger(migrated_session: Session) -> None:
    event_row = _event(migrated_session)
    attendance = SangatAttendance(
        event_id=event_row.id,
        attendance_date=date(2026, 8, 2),
        updated_at=datetime(2000, 1, 1),
    )
    migrated_session.add(attendance)
    migrated_session.commit()
    old_updated_at = attendance.updated_at
    migrated_session.execute(
        text("UPDATE sangat_attendance SET comments = 'changed' WHERE id = :id"),
        {"id": attendance.id},
    )
    migrated_session.commit()
    migrated_session.refresh(attendance)

    table_sql = migrated_session.execute(
        text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'sangat_attendance'")
    ).scalar_one()
    trigger = migrated_session.execute(
        text(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' "
            "AND name = 'trg_sangat_attendance_updated_at'"
        )
    ).scalar_one_or_none()
    assert attendance.updated_at > old_updated_at
    assert "ck_sangat_attendance_counts_non_negative" in table_sql
    assert "uq_sangat_attendance_event_date" in table_sql
    assert trigger == "trg_sangat_attendance_updated_at"


def test_integrity_migration_aborts_on_invalid_existing_rows(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'sangat-invalid.db'}"
    _run_migrations(db_url, "0043_tour_eoi_source_capture")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            event_row = _event(session)
            session.add(SangatAttendance(event_id=event_row.id, attendance_date=date(2026, 8, 2)))
            session.add(
                SangatAttendance(
                    event_id=event_row.id,
                    attendance_date=date(2026, 8, 3),
                    cars=-1,
                )
            )
            session.commit()
    finally:
        engine.dispose()

    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", db_url)
    previous_db_url = os.environ.get("DB_URL")
    try:
        os.environ["DB_URL"] = db_url
        with pytest.raises(RuntimeError, match="require reconciliation"):
            command.upgrade(config, "0044_sangat_attendance_integrity")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            version = session.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            rows = session.execute(text("SELECT COUNT(*) FROM sangat_attendance")).scalar_one()
            table_sql = session.execute(
                text(
                    "SELECT sql FROM sqlite_master WHERE type = 'table' "
                    "AND name = 'sangat_attendance'"
                )
            ).scalar_one()
        assert version == "0043_tour_eoi_source_capture"
        assert rows == 2
        assert "uq_sangat_attendance_event_date" in table_sql
    finally:
        engine.dispose()
