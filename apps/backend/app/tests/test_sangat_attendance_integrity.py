"""Database and request-boundary checks for Plan 12 headcount integrity."""

from __future__ import annotations

import asyncio
import os
import uuid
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

import app.api.routes.sangat_attendance as sangat_attendance_route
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


def _event(
    session: Session,
    event_type_code: str = "REGS",
    *,
    event_is_active: bool = True,
    event_type_is_active: bool = True,
    event_name: str = "Regular Satsang",
) -> Event:
    centre = Centre(name="Melbourne", code="MEL")
    event_type = EventType(
        code=event_type_code,
        name="Satsang",
        is_active=event_type_is_active,
    )
    session.add(centre)
    session.add(event_type)
    session.flush()
    event = Event(
        centre_id=centre.id,
        event_type_id=event_type.id,
        name=event_name,
        is_active=event_is_active,
    )
    session.add(event)
    session.flush()
    return event


def _access(event_row: Event, *permissions: str) -> EffectiveAccess:
    return EffectiveAccess(
        national_permissions=frozenset(),
        centre_permissions={
            event_row.centre_id: frozenset(permissions or ("sangat_attendance.write",))
        },
        role_names=(),
        is_national=False,
    )


async def _stream_text(response) -> str:
    chunks = [chunk async for chunk in response.body_iterator]
    return "".join(chunk if isinstance(chunk, str) else chunk.decode("utf-8") for chunk in chunks)


def test_headcount_request_rejects_negative_values() -> None:
    for field in COUNT_FIELDS:
        with pytest.raises(ValidationError):
            SangatAttendanceCreate(
                centre_id="centre",
                event_id="event",
                attendance_date=date(2026, 8, 2),
                **{field: -1},
            )


def test_headcount_update_rejects_explicit_null_values() -> None:
    for field in COUNT_FIELDS:
        with pytest.raises(ValidationError):
            SangatAttendanceUpdate(**{field: None})


def test_headcount_requests_reject_overlong_comments() -> None:
    comments = "x" * 251
    with pytest.raises(ValidationError):
        SangatAttendanceCreate(
            centre_id="centre",
            event_id="event",
            attendance_date=date(2026, 8, 2),
            comments=comments,
        )
    with pytest.raises(ValidationError):
        SangatAttendanceUpdate(comments=comments)


@pytest.mark.parametrize("field", COUNT_FIELDS)
def test_database_rejects_negative_headcounts(migrated_session: Session, field: str) -> None:
    event = _event(migrated_session)
    migrated_session.add(
        SangatAttendance(
            centre_id=event.centre_id,
            event_id=event.id,
            attendance_date=date(2026, 8, 2),
            **{field: -1},
        )
    )
    with pytest.raises(IntegrityError):
        migrated_session.commit()


def test_database_rejects_duplicate_days(migrated_session: Session) -> None:
    event = _event(migrated_session)
    migrated_session.add(
        SangatAttendance(
            centre_id=event.centre_id, event_id=event.id, attendance_date=date(2026, 8, 2)
        )
    )
    migrated_session.commit()

    migrated_session.add(
        SangatAttendance(
            centre_id=event.centre_id, event_id=event.id, attendance_date=date(2026, 8, 2), cars=1
        )
    )
    with pytest.raises(IntegrityError):
        migrated_session.commit()
    migrated_session.rollback()


def test_update_duplicate_day_returns_conflict(migrated_session: Session) -> None:
    event = _event(migrated_session)
    first = SangatAttendance(
        centre_id=event.centre_id, event_id=event.id, attendance_date=date(2026, 8, 2)
    )
    second = SangatAttendance(
        centre_id=event.centre_id, event_id=event.id, attendance_date=date(2026, 8, 3)
    )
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
    migrated_session.add(
        SangatAttendance(
            centre_id=event.centre_id, event_id=event.id, attendance_date=date(2026, 8, 2)
        )
    )
    migrated_session.commit()

    with pytest.raises(HTTPException) as error:
        create_sangat_attendance(
            db=migrated_session,
            current_user=User(username="tester"),
            access=_access(event),
            body=SangatAttendanceCreate(
                centre_id=event.centre_id,
                event_id=event.id,
                attendance_date=date(2026, 8, 2),
            ),
        )

    assert error.value.status_code == 409


def test_create_rejects_future_attendance_date(migrated_session: Session) -> None:
    event = _event(migrated_session)

    with pytest.raises(HTTPException) as error:
        create_sangat_attendance(
            db=migrated_session,
            current_user=User(username="tester"),
            access=_access(event),
            body=SangatAttendanceCreate(
                centre_id=event.centre_id,
                event_id=event.id,
                attendance_date=date(2999, 1, 1),
            ),
        )

    assert error.value.status_code == 422
    assert error.value.detail == "Attendance date cannot be in the future"


def test_update_rejects_future_attendance_date(migrated_session: Session) -> None:
    event = _event(migrated_session)
    entry = SangatAttendance(
        centre_id=event.centre_id,
        event_id=event.id,
        attendance_date=date(2020, 1, 1),
    )
    migrated_session.add(entry)
    migrated_session.commit()

    with pytest.raises(HTTPException) as error:
        update_sangat_attendance(
            db=migrated_session,
            current_user=User(username="tester"),
            access=_access(event),
            entry_id=entry.id,
            body=SangatAttendanceUpdate(attendance_date=date(2999, 1, 1)),
        )

    assert error.value.status_code == 422
    assert error.value.detail == "Attendance date cannot be in the future"


def test_export_neutralises_formula_comments(migrated_session: Session, monkeypatch) -> None:
    event = _event(migrated_session)
    migrated_session.add(
        SangatAttendance(
            centre_id=event.centre_id,
            event_id=event.id,
            attendance_date=date(2020, 1, 1),
            comments="=1+1",
        )
    )
    migrated_session.commit()
    monkeypatch.setattr(
        sangat_attendance_route.audit_service, "record_audit", lambda *_args, **_kwargs: None
    )

    response = sangat_attendance_route.export_sangat_attendance_csv(
        db=migrated_session,
        current_user=User(username="tester"),
        access=_access(event, "sangat_attendance.export"),
        centre_id=event.centre_id,
        date_from=None,
        date_to=None,
    )

    assert "'=1+1" in asyncio.run(_stream_text(response))


def test_export_rejects_result_sets_over_limit(migrated_session: Session, monkeypatch) -> None:
    event = _event(migrated_session)
    migrated_session.add_all(
        [
            SangatAttendance(
                centre_id=event.centre_id,
                event_id=event.id,
                attendance_date=date(2020, 1, 1),
            ),
            SangatAttendance(
                centre_id=event.centre_id,
                event_id=event.id,
                attendance_date=date(2020, 1, 2),
            ),
        ]
    )
    migrated_session.commit()
    monkeypatch.setattr(sangat_attendance_route, "SANGAT_ATTENDANCE_EXPORT_MAX_ROWS", 1)

    with pytest.raises(HTTPException) as error:
        sangat_attendance_route.export_sangat_attendance_csv(
            db=migrated_session,
            current_user=User(username="tester"),
            access=_access(event, "sangat_attendance.export"),
            centre_id=event.centre_id,
            date_from=None,
            date_to=None,
        )

    assert error.value.status_code == 422


def test_create_rejects_non_regular_event_type(migrated_session: Session) -> None:
    event = _event(migrated_session, "MASTR")

    with pytest.raises(HTTPException) as error:
        create_sangat_attendance(
            db=migrated_session,
            current_user=User(username="tester"),
            access=_access(event),
            body=SangatAttendanceCreate(
                centre_id=event.centre_id,
                event_id=event.id,
                attendance_date=date(2026, 8, 2),
            ),
        )

    assert error.value.status_code == 422
    assert error.value.detail == "Event is not eligible for sangat attendance"


def test_create_rejects_regular_seva_event(migrated_session: Session) -> None:
    event = _event(migrated_session, event_name="Regular Seva")

    with pytest.raises(HTTPException) as error:
        create_sangat_attendance(
            db=migrated_session,
            current_user=User(username="tester"),
            access=_access(event),
            body=SangatAttendanceCreate(
                centre_id=event.centre_id,
                event_id=event.id,
                attendance_date=date(2026, 8, 2),
            ),
        )

    assert error.value.status_code == 422
    assert error.value.detail == "Event is not eligible for sangat attendance"


@pytest.mark.parametrize(
    ("event_is_active", "event_type_is_active"),
    [(False, True), (True, False)],
)
def test_create_rejects_inactive_event_or_type(
    migrated_session: Session,
    event_is_active: bool,
    event_type_is_active: bool,
) -> None:
    event = _event(
        migrated_session,
        event_is_active=event_is_active,
        event_type_is_active=event_type_is_active,
    )

    with pytest.raises(HTTPException) as error:
        create_sangat_attendance(
            db=migrated_session,
            current_user=User(username="tester"),
            access=_access(event),
            body=SangatAttendanceCreate(
                centre_id=event.centre_id,
                event_id=event.id,
                attendance_date=date(2026, 8, 2),
            ),
        )

    assert error.value.status_code == 422
    assert error.value.detail == "Event is not eligible for sangat attendance"


def test_integrity_migration_preserves_updated_at_trigger(migrated_session: Session) -> None:
    event_row = _event(migrated_session)
    attendance = SangatAttendance(
        centre_id=event_row.centre_id,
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
            now = datetime(2026, 8, 1)
            for attendance_id, attendance_date, cars in (
                (str(uuid.uuid7()), date(2026, 8, 2), 0),
                (str(uuid.uuid7()), date(2026, 8, 3), -1),
            ):
                session.execute(
                    text(
                        "INSERT INTO sangat_attendance "
                        "(id, event_id, attendance_date, cars, adults_main_hall, "
                        "adults_family_area, children_family_area, children_story_time, "
                        "children_life_talk, sangat_in_buses, created_at, updated_at) "
                        "VALUES (:id, :event_id, :attendance_date, :cars, 0, 0, 0, 0, 0, 0, "
                        ":created_at, :updated_at)"
                    ),
                    {
                        "id": attendance_id,
                        "event_id": event_row.id,
                        "attendance_date": attendance_date,
                        "cars": cars,
                        "created_at": now,
                        "updated_at": now,
                    },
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


def test_database_rejects_cross_centre_attendance(migrated_session: Session) -> None:
    event = _event(migrated_session)
    other_centre = Centre(name="Other", code="OTH")
    migrated_session.add(other_centre)
    migrated_session.commit()

    migrated_session.add(
        SangatAttendance(
            centre_id=other_centre.id,
            event_id=event.id,
            attendance_date=date(2026, 8, 4),
        )
    )
    with pytest.raises(IntegrityError, match="centre must match event centre"):
        migrated_session.commit()
    migrated_session.rollback()


def test_centre_migration_backfills_existing_rows(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'sangat-centre-backfill.db'}"
    _run_migrations(db_url, "0050_remove_attendance_day")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        event_row = _event(session)
        event_centre_id = event_row.centre_id
        now = datetime(2026, 8, 1)
        session.execute(
            text(
                "INSERT INTO sangat_attendance "
                "(id, event_id, attendance_date, created_at, updated_at) "
                "VALUES (:id, :event_id, :attendance_date, :created_at, :updated_at)"
            ),
            {
                "id": str(uuid.uuid7()),
                "event_id": event_row.id,
                "attendance_date": date(2026, 8, 7),
                "created_at": now,
                "updated_at": now,
            },
        )
        session.commit()
    engine.dispose()

    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", db_url)
    previous_db_url = os.environ.get("DB_URL")
    try:
        os.environ["DB_URL"] = db_url
        command.upgrade(config, "head")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            stored_centre = session.execute(
                text("SELECT centre_id FROM sangat_attendance")
            ).scalar_one()
            trigger_names = {
                row[0]
                for row in session.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
                )
            }
        assert stored_centre == event_centre_id
        assert {
            "trg_sangat_attendance_centre_insert",
            "trg_sangat_attendance_centre_update",
            "trg_event_centre_attendance_update",
        } <= trigger_names
    finally:
        engine.dispose()


def test_event_centre_cannot_change_with_attendance(migrated_session: Session) -> None:
    event = _event(migrated_session)
    other_centre = Centre(name="Other", code="OTH-EVENT")
    migrated_session.add(other_centre)
    migrated_session.flush()
    migrated_session.add(
        SangatAttendance(
            centre_id=event.centre_id,
            event_id=event.id,
            attendance_date=date(2026, 8, 5),
        )
    )
    migrated_session.commit()

    with pytest.raises(IntegrityError, match="attendance centre cannot change with event centre"):
        migrated_session.execute(
            text("UPDATE event SET centre_id = :centre_id WHERE id = :event_id"),
            {"centre_id": other_centre.id, "event_id": event.id},
        )
        migrated_session.commit()
    migrated_session.rollback()


def test_create_rejects_selected_centre_mismatch(migrated_session: Session) -> None:
    event = _event(migrated_session)
    other_centre = Centre(name="Other", code="OTH-REQUEST")
    migrated_session.add(other_centre)
    migrated_session.commit()

    with pytest.raises(HTTPException) as error:
        create_sangat_attendance(
            db=migrated_session,
            current_user=User(username="tester"),
            access=_access(event),
            body=SangatAttendanceCreate(
                centre_id=other_centre.id,
                event_id=event.id,
                attendance_date=date(2026, 8, 6),
            ),
        )

    assert error.value.status_code == 422
