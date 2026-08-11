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
from sqlmodel import Session, create_engine, select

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
from app.models.user import Role, User, UserCentreRole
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
            attendance_date=date(2026, 8, 2),
            **{field: -1},
        )
    )
    with pytest.raises(IntegrityError):
        migrated_session.commit()


def test_database_rejects_duplicate_days(migrated_session: Session) -> None:
    event = _event(migrated_session)
    migrated_session.add(
        SangatAttendance(centre_id=event.centre_id, attendance_date=date(2026, 8, 2))
    )
    migrated_session.commit()

    migrated_session.add(
        SangatAttendance(centre_id=event.centre_id, attendance_date=date(2026, 8, 2), cars=1)
    )
    with pytest.raises(IntegrityError):
        migrated_session.commit()
    migrated_session.rollback()


def test_update_duplicate_day_returns_conflict(migrated_session: Session) -> None:
    event = _event(migrated_session)
    first = SangatAttendance(centre_id=event.centre_id, attendance_date=date(2026, 8, 2))
    second = SangatAttendance(centre_id=event.centre_id, attendance_date=date(2026, 8, 3))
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


def test_create_rejects_future_attendance_date(migrated_session: Session) -> None:
    centre = _centre(migrated_session)

    with pytest.raises(HTTPException) as error:
        create_sangat_attendance(
            db=migrated_session,
            current_user=User(username="tester"),
            access=_centre_access(centre.id),
            body=SangatAttendanceCreate(
                centre_id=centre.id,
                attendance_date=date(2999, 1, 1),
            ),
        )

    assert error.value.status_code == 422
    assert error.value.detail == "Attendance date cannot be in the future"


def test_update_rejects_future_attendance_date(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    entry = SangatAttendance(centre_id=centre.id, attendance_date=date(2020, 1, 1))
    migrated_session.add(entry)
    migrated_session.commit()

    with pytest.raises(HTTPException) as error:
        update_sangat_attendance(
            db=migrated_session,
            current_user=User(username="tester"),
            access=_centre_access(centre.id),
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
                attendance_date=date(2020, 1, 1),
            ),
            SangatAttendance(
                centre_id=event.centre_id,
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


def test_integrity_migration_preserves_updated_at_trigger(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    attendance = SangatAttendance(
        centre_id=centre.id,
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
    assert "uq_sangat_attendance_centre_date" in table_sql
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
        # Stopped before 0044, so the original event/date constraint is still in place.
        assert "uq_sangat_attendance_event_date" in table_sql
    finally:
        engine.dispose()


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
        assert (
            not {
                "trg_sangat_attendance_centre_insert",
                "trg_sangat_attendance_centre_update",
                "trg_event_centre_attendance_update",
            }
            & trigger_names
        )
        assert "trg_sangat_attendance_updated_at" in trigger_names
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# Plan 100 — attendance belongs to a centre and a date, never an event
# ---------------------------------------------------------------------------


def _centre(session: Session, name: str = "Melbourne", code: str = "MEL") -> Centre:
    centre = Centre(name=name, code=code)
    session.add(centre)
    session.flush()
    return centre


def _actor(session: Session, centre_id: str) -> User:
    """Audit rejects an actor with no role in the centre it writes against."""
    user = User(username=f"tester-{uuid.uuid7().hex[:8]}")
    session.add(user)
    session.flush()
    role = session.exec(select(Role).where(Role.name == "CENTRE_ADMIN")).first()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre_id))
    session.flush()
    return user


def _centre_access(centre_id: str, *permissions: str) -> EffectiveAccess:
    return EffectiveAccess(
        national_permissions=frozenset(),
        centre_permissions={centre_id: frozenset(permissions or ("sangat_attendance.write",))},
        role_names=(),
        is_national=False,
    )


def test_attendance_table_has_no_event_column(migrated_session: Session) -> None:
    columns = {
        row[1]
        for row in migrated_session.execute(text("PRAGMA table_info(sangat_attendance)")).all()
    }
    table_sql = migrated_session.execute(
        text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'sangat_attendance'")
    ).scalar_one()

    assert "event_id" not in columns
    assert "uq_sangat_attendance_centre_date" in table_sql
    assert "uq_sangat_attendance_event_date" not in table_sql


def test_database_rejects_two_headcounts_for_one_centre_and_day(
    migrated_session: Session,
) -> None:
    centre = _centre(migrated_session)
    migrated_session.add(SangatAttendance(centre_id=centre.id, attendance_date=date(2026, 8, 2)))
    migrated_session.commit()

    migrated_session.add(
        SangatAttendance(centre_id=centre.id, attendance_date=date(2026, 8, 2), cars=1)
    )
    with pytest.raises(IntegrityError):
        migrated_session.commit()
    migrated_session.rollback()


def test_database_allows_same_day_at_different_centres(migrated_session: Session) -> None:
    first = _centre(migrated_session)
    second = _centre(migrated_session, name="Sydney", code="SYD")
    migrated_session.add(SangatAttendance(centre_id=first.id, attendance_date=date(2026, 8, 2)))
    migrated_session.add(SangatAttendance(centre_id=second.id, attendance_date=date(2026, 8, 2)))
    migrated_session.commit()

    assert (
        migrated_session.execute(text("SELECT COUNT(*) FROM sangat_attendance")).scalar_one() == 2
    )


def test_database_allows_one_centre_on_different_days(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    migrated_session.add(SangatAttendance(centre_id=centre.id, attendance_date=date(2026, 8, 2)))
    migrated_session.add(SangatAttendance(centre_id=centre.id, attendance_date=date(2026, 8, 9)))
    migrated_session.commit()

    assert (
        migrated_session.execute(text("SELECT COUNT(*) FROM sangat_attendance")).scalar_one() == 2
    )


def test_create_without_event_succeeds(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    record = create_sangat_attendance(
        db=migrated_session,
        current_user=_actor(migrated_session, centre.id),
        access=_centre_access(centre.id),
        body=SangatAttendanceCreate(
            centre_id=centre.id,
            attendance_date=date(2026, 8, 2),
            adults_main_hall=200,
        ),
    )

    assert record.centre_id == centre.id
    assert record.adults_main_hall == 200
    assert not hasattr(record, "event_id")
    assert not hasattr(record, "event_name")


def test_create_rejects_an_event_id(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    with pytest.raises(ValidationError):
        SangatAttendanceCreate(
            centre_id=centre.id,
            event_id="event-1",
            attendance_date=date(2026, 8, 2),
        )


def test_create_duplicate_centre_day_returns_conflict(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    actor = _actor(migrated_session, centre.id)
    body = SangatAttendanceCreate(centre_id=centre.id, attendance_date=date(2026, 8, 2))
    create_sangat_attendance(
        db=migrated_session,
        current_user=actor,
        access=_centre_access(centre.id),
        body=body,
    )
    with pytest.raises(HTTPException) as error:
        create_sangat_attendance(
            db=migrated_session,
            current_user=actor,
            access=_centre_access(centre.id),
            body=body,
        )

    assert error.value.status_code == 409
    assert "centre and date" in str(error.value.detail)


def test_create_denies_another_centre(migrated_session: Session) -> None:
    allowed = _centre(migrated_session)
    other = _centre(migrated_session, name="Sydney", code="SYD")
    with pytest.raises(HTTPException) as error:
        create_sangat_attendance(
            db=migrated_session,
            current_user=User(username="tester"),
            access=_centre_access(allowed.id),
            body=SangatAttendanceCreate(
                centre_id=other.id,
                attendance_date=date(2026, 8, 2),
            ),
        )

    assert error.value.status_code == 403


def test_list_returns_entries_without_an_event(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    actor = _actor(migrated_session, centre.id)
    create_sangat_attendance(
        db=migrated_session,
        current_user=actor,
        access=_centre_access(centre.id),
        body=SangatAttendanceCreate(centre_id=centre.id, attendance_date=date(2026, 8, 2)),
    )
    response = sangat_attendance_route.list_sangat_attendance(
        db=migrated_session,
        current_user=actor,
        access=_centre_access(centre.id, "sangat_attendance.read"),
        centre_id=centre.id,
        date_from=None,
        date_to=None,
        limit=100,
        offset=0,
    )

    assert response.total == 1
    assert response.items[0].centre_id == centre.id


def test_export_has_no_event_column(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    actor = _actor(migrated_session, centre.id)
    create_sangat_attendance(
        db=migrated_session,
        current_user=actor,
        access=_centre_access(centre.id),
        body=SangatAttendanceCreate(centre_id=centre.id, attendance_date=date(2026, 8, 2)),
    )
    response = sangat_attendance_route.export_sangat_attendance_csv(
        db=migrated_session,
        current_user=actor,
        access=_centre_access(centre.id, "sangat_attendance.export"),
        centre_id=centre.id,
        date_from=None,
        date_to=None,
    )
    body = asyncio.run(_stream_text(response))
    header = body.splitlines()[0]

    assert "Event" not in header


def test_migration_refuses_duplicate_centre_days(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'sangat-centre-clash.db'}"
    _run_migrations(db_url, "0091_id_card_placeholder_photos")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            centre = _centre(session)
            event_type = EventType(code="REGS", name="Satsang", is_active=True)
            session.add(event_type)
            session.flush()
            now = datetime(2026, 8, 1)
            for name in ("Regular Satsang", "Second Satsang"):
                event_row = Event(
                    centre_id=centre.id,
                    event_type_id=event_type.id,
                    name=name,
                    is_active=True,
                )
                session.add(event_row)
                session.flush()
                session.execute(
                    text(
                        "INSERT INTO sangat_attendance "
                        "(id, centre_id, event_id, attendance_date, created_at, updated_at) "
                        "VALUES (:id, :centre_id, :event_id, :d, :now, :now)"
                    ),
                    {
                        "id": str(uuid.uuid7()),
                        "centre_id": centre.id,
                        "event_id": event_row.id,
                        "d": date(2026, 8, 2),
                        "now": now,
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
        with pytest.raises(RuntimeError, match="need reconciliation"):
            command.upgrade(config, "0092_sangat_attendance_drop_event")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            columns = {
                row[1]
                for row in session.execute(text("PRAGMA table_info(sangat_attendance)")).all()
            }
        assert "event_id" in columns
    finally:
        engine.dispose()


def test_migration_round_trip_keeps_constraints_and_triggers(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'sangat-round-trip.db'}"
    _run_migrations(db_url, "head")
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", db_url)
    previous_db_url = os.environ.get("DB_URL")
    try:
        os.environ["DB_URL"] = db_url
        command.downgrade(config, "0091_id_card_placeholder_photos")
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
            columns = {
                row[1]
                for row in session.execute(text("PRAGMA table_info(sangat_attendance)")).all()
            }
            table_sql = session.execute(
                text(
                    "SELECT sql FROM sqlite_master WHERE type = 'table' "
                    "AND name = 'sangat_attendance'"
                )
            ).scalar_one()
            triggers = {
                row[0]
                for row in session.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
                )
            }
        assert "event_id" not in columns
        assert "uq_sangat_attendance_centre_date" in table_sql
        assert "ck_sangat_attendance_counts_non_negative" in table_sql
        assert "trg_sangat_attendance_updated_at" in triggers
        assert "trg_sangat_attendance_updated_at_not_null" in triggers
    finally:
        engine.dispose()
