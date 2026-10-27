"""Database and request-boundary checks for centre/date headcount integrity."""

from __future__ import annotations

import asyncio
import importlib
import os
import uuid
from datetime import date, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import event, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, create_engine, select

import app.api.routes.sangat_attendance as sangat_attendance_route
from app.api.routes.sangat_attendance import (
    create_sangat_attendance,
    delete_sangat_attendance,
    update_sangat_attendance,
)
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
from app.tests.conftest import _run_migrations, insert_historical_centre

migrate_sangat_attendance = importlib.import_module("scripts.migrate_sangat_attendance")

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


def _centre(session: Session, name: str = "Melbourne", code: str = "MEL") -> Centre:
    columns = {column["name"] for column in inspect(session.connection()).get_columns("centre")}
    if "topology_version" not in columns:
        return insert_historical_centre(session, name=name, code=code, state=None)
    centre = Centre(name=name, code=code)
    session.add(centre)
    session.flush()
    return centre


def _actor(session: Session, centre_id: str) -> User:
    user = User(username=f"tester-{uuid.uuid7().hex[:8]}")
    session.add(user)
    session.flush()
    role = session.exec(select(Role).where(Role.name == "CENTRE_ADMIN")).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre_id))
    session.flush()
    return user


def _access(centre_id: str, *permissions: str) -> EffectiveAccess:
    return EffectiveAccess(
        national_permissions=frozenset(),
        centre_permissions={centre_id: frozenset(permissions or ("sangat_attendance.write",))},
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
                centre_id="centre", attendance_date=date(2026, 8, 2), **{field: -1}
            )


def test_headcount_update_rejects_explicit_null_values() -> None:
    for field in COUNT_FIELDS:
        with pytest.raises(ValidationError):
            SangatAttendanceUpdate(**{field: None})


def test_headcount_requests_reject_overlong_comments() -> None:
    comments = "x" * 251
    with pytest.raises(ValidationError):
        SangatAttendanceCreate(
            centre_id="centre", attendance_date=date(2026, 8, 2), comments=comments
        )
    with pytest.raises(ValidationError):
        SangatAttendanceUpdate(comments=comments)


def _legacy_row(event_id: str, *, event_date: date = date(2026, 8, 2), cars: int = 1) -> dict:
    return {
        "event_id": event_id,
        "event_date": event_date,
        "cars": cars,
        "adults_main_hall": 2,
        "adults_family_area": 3,
        "children_family_area": 4,
        "children_lwr_story_time": 5,
        "children_life_talk": 6,
        "sangat_in_buses": 7,
        "comments": "legacy",
    }


def test_legacy_import_rejects_unresolved_event_id() -> None:
    with pytest.raises(SystemExit, match="Unresolved legacy event IDs"):
        migrate_sangat_attendance._build_rows([_legacy_row("missing")], {})


def test_legacy_import_accepts_later_migration_revision() -> None:
    scripts = migrate_sangat_attendance.ScriptDirectory.from_config(
        migrate_sangat_attendance.Config("alembic.ini")
    )

    assert migrate_sangat_attendance._is_at_or_after(
        scripts, "0095_coordinator_event_read", "0094_sangat_attendance_drop_event"
    )
    assert migrate_sangat_attendance._is_at_or_after(
        scripts, "0120_sevadar_attendance_corrections", "0094_sangat_attendance_drop_event"
    )


def test_legacy_import_skips_empty_insert(migrated_session: Session) -> None:
    migrate_sangat_attendance._insert_rows(migrated_session, [])
    assert (
        migrated_session.execute(text("SELECT COUNT(*) FROM sangat_attendance")).scalar_one() == 0
    )


def test_legacy_import_rejects_duplicate_centre_days() -> None:
    rows = [_legacy_row("event-a"), _legacy_row("event-b")]
    with pytest.raises(SystemExit, match="Duplicate legacy centre/date rows"):
        migrate_sangat_attendance._build_rows(rows, {"event-a": "centre", "event-b": "centre"})


def test_legacy_import_rejects_conflicting_existing_row(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    migrated_session.add(
        SangatAttendance(centre_id=centre.id, attendance_date=date(2026, 8, 2), cars=99)
    )
    migrated_session.commit()
    rows = migrate_sangat_attendance._build_rows(
        [_legacy_row("event-a", cars=1)], {"event-a": centre.id}
    )

    with pytest.raises(SystemExit, match="differs from legacy row"):
        migrate_sangat_attendance._rows_to_insert(migrated_session, rows)


def test_legacy_import_uses_utc_timestamps(migrated_session: Session, monkeypatch) -> None:
    centre = _centre(migrated_session)
    expected = datetime(2026, 8, 2, 3, 4, 5)
    monkeypatch.setattr(migrate_sangat_attendance, "utc_now_naive", lambda: expected)
    rows = migrate_sangat_attendance._build_rows([_legacy_row("event-a")], {"event-a": centre.id})

    migrate_sangat_attendance._insert_rows(migrated_session, rows)
    migrated_session.commit()
    timestamps = migrated_session.execute(
        text("SELECT created_at, updated_at FROM sangat_attendance WHERE centre_id = :centre_id"),
        {"centre_id": centre.id},
    ).one()

    assert datetime.fromisoformat(str(timestamps[0])) == expected
    assert datetime.fromisoformat(str(timestamps[1])) == expected


@pytest.mark.parametrize("field", COUNT_FIELDS)
def test_database_rejects_negative_headcounts(migrated_session: Session, field: str) -> None:
    centre = _centre(migrated_session)
    migrated_session.add(
        SangatAttendance(centre_id=centre.id, attendance_date=date(2026, 8, 2), **{field: -1})
    )
    with pytest.raises(IntegrityError):
        migrated_session.commit()


def test_database_rejects_duplicate_days(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    migrated_session.add(SangatAttendance(centre_id=centre.id, attendance_date=date(2026, 8, 2)))
    migrated_session.commit()
    migrated_session.add(
        SangatAttendance(centre_id=centre.id, attendance_date=date(2026, 8, 2), cars=1)
    )

    with pytest.raises(IntegrityError):
        migrated_session.commit()


def test_database_allows_same_day_at_different_centres(migrated_session: Session) -> None:
    first = _centre(migrated_session)
    second = _centre(migrated_session, "Sydney", "SYD")
    migrated_session.add_all(
        [
            SangatAttendance(centre_id=first.id, attendance_date=date(2026, 8, 2)),
            SangatAttendance(centre_id=second.id, attendance_date=date(2026, 8, 2)),
        ]
    )
    migrated_session.commit()


def test_create_without_event_succeeds(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    actor = _actor(migrated_session, centre.id)
    record = create_sangat_attendance(
        db=migrated_session,
        current_user=actor,
        access=_access(centre.id),
        body=SangatAttendanceCreate(
            centre_id=centre.id, attendance_date=date(2026, 8, 2), adults_main_hall=200
        ),
    )

    assert record.centre_id == centre.id
    assert record.adults_main_hall == 200
    assert not hasattr(record, "event_id")
    assert not hasattr(record, "event_name")


def test_create_rejects_an_event_id() -> None:
    with pytest.raises(ValidationError):
        SangatAttendanceCreate(
            centre_id="centre", event_id="event-1", attendance_date=date(2026, 8, 2)
        )


def test_update_rejects_an_event_id() -> None:
    with pytest.raises(ValidationError):
        SangatAttendanceUpdate(event_id="event-1")


def test_create_rejects_all_zero_counts(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    actor = _actor(migrated_session, centre.id)

    with pytest.raises(HTTPException) as error:
        create_sangat_attendance(
            db=migrated_session,
            current_user=actor,
            access=_access(centre.id),
            body=SangatAttendanceCreate(centre_id=centre.id, attendance_date=date(2026, 8, 2)),
        )

    assert error.value.status_code == 422
    assert "non-zero headcount" in str(error.value.detail)


def test_create_duplicate_centre_day_returns_conflict(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    actor = _actor(migrated_session, centre.id)
    body = SangatAttendanceCreate(centre_id=centre.id, attendance_date=date(2026, 8, 2), cars=1)
    create_sangat_attendance(
        db=migrated_session, current_user=actor, access=_access(centre.id), body=body
    )

    with pytest.raises(HTTPException) as error:
        create_sangat_attendance(
            db=migrated_session, current_user=actor, access=_access(centre.id), body=body
        )

    assert error.value.status_code == 409
    assert "centre and date" in str(error.value.detail)


def test_update_duplicate_day_returns_conflict(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    actor = _actor(migrated_session, centre.id)
    first = SangatAttendance(centre_id=centre.id, attendance_date=date(2026, 8, 2), cars=1)
    second = SangatAttendance(centre_id=centre.id, attendance_date=date(2026, 8, 3), cars=2)
    migrated_session.add_all([first, second])
    migrated_session.commit()

    with pytest.raises(HTTPException) as error:
        update_sangat_attendance(
            db=migrated_session,
            current_user=actor,
            access=_access(centre.id),
            entry_id=second.id,
            body=SangatAttendanceUpdate(attendance_date=date(2026, 8, 2)),
        )

    assert error.value.status_code == 409


def test_update_rejects_inactive_centre(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    centre.is_active = False
    entry = SangatAttendance(centre_id=centre.id, attendance_date=date(2026, 8, 2), cars=1)
    actor = _actor(migrated_session, centre.id)
    migrated_session.add(entry)
    migrated_session.commit()

    with pytest.raises(HTTPException) as error:
        update_sangat_attendance(
            db=migrated_session,
            current_user=actor,
            access=_access(centre.id),
            entry_id=entry.id,
            body=SangatAttendanceUpdate(comments="No update"),
        )

    assert error.value.status_code == 422
    assert error.value.detail == "Centre is inactive"


def test_update_rejects_clearing_all_counts(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    actor = _actor(migrated_session, centre.id)
    entry = SangatAttendance(centre_id=centre.id, attendance_date=date(2026, 8, 2), cars=3)
    migrated_session.add(entry)
    migrated_session.commit()

    with pytest.raises(HTTPException) as error:
        update_sangat_attendance(
            db=migrated_session,
            current_user=actor,
            access=_access(centre.id),
            entry_id=entry.id,
            body=SangatAttendanceUpdate(cars=0),
        )

    assert error.value.status_code == 422
    assert "non-zero headcount" in str(error.value.detail)


def test_delete_removes_entry(migrated_session: Session) -> None:
    centre = _centre(migrated_session)
    actor = _actor(migrated_session, centre.id)
    entry = SangatAttendance(centre_id=centre.id, attendance_date=date(2026, 8, 2), cars=4)
    migrated_session.add(entry)
    migrated_session.commit()
    entry_id = entry.id

    delete_sangat_attendance(
        db=migrated_session,
        current_user=actor,
        access=_access(centre.id, "sangat_attendance.delete"),
        entry_id=entry_id,
    )

    assert migrated_session.get(SangatAttendance, entry_id) is None


def test_export_has_no_event_column(migrated_session: Session, monkeypatch) -> None:
    centre = _centre(migrated_session)
    actor = _actor(migrated_session, centre.id)
    migrated_session.add(
        SangatAttendance(centre_id=centre.id, attendance_date=date(2020, 1, 1), comments="=1+1")
    )
    migrated_session.commit()
    monkeypatch.setattr(
        sangat_attendance_route.audit_service, "record_audit", lambda *_args, **_kwargs: None
    )

    response = sangat_attendance_route.export_sangat_attendance_csv(
        db=migrated_session,
        current_user=actor,
        access=_access(centre.id, "sangat_attendance.export"),
        centre_id=centre.id,
        date_from=None,
        date_to=None,
    )

    body = asyncio.run(_stream_text(response))
    assert "Event" not in body.splitlines()[0]
    assert "'=1+1" in body


def test_migration_refuses_duplicate_centre_days(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'sangat-centre-clash.db'}"
    _run_migrations(db_url, "0093_hosted_guest_temporary_subjects")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            centre = _centre(session)
            event_type = EventType(code="regular_seva", name="Satsang")
            session.add(event_type)
            session.flush()
            now = datetime(2026, 8, 1)
            for index in range(2):
                event_row = Event(
                    centre_id=centre.id,
                    event_type_id=event_type.id,
                    name=f"Satsang {index}",
                )
                session.add(event_row)
                session.flush()
                session.execute(
                    text(
                        "INSERT INTO sangat_attendance "
                        "(id, centre_id, event_id, attendance_date, created_at, updated_at) "
                        "VALUES (:id, :centre_id, :event_id, :d, :created_at, :updated_at)"
                    ),
                    {
                        "id": str(uuid.uuid7()),
                        "centre_id": centre.id,
                        "event_id": event_row.id,
                        "d": date(2026, 8, 2),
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
        with pytest.raises(RuntimeError, match="need reconciliation"):
            command.upgrade(config, "0094_sangat_attendance_drop_event")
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
        command.downgrade(config, "0093_hosted_guest_temporary_subjects")
        engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
        event.listen(engine, "connect", configure_sqlite_connection)
        try:
            with Session(engine) as session:
                triggers = {
                    row[0]
                    for row in session.execute(
                        text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
                    )
                }
            assert {
                "trg_sangat_attendance_centre_insert",
                "trg_sangat_attendance_centre_update",
                "trg_event_centre_attendance_update",
            } <= triggers
        finally:
            engine.dispose()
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
        assert (
            not {
                "trg_sangat_attendance_centre_insert",
                "trg_sangat_attendance_centre_update",
                "trg_event_centre_attendance_update",
            }
            & triggers
        )
    finally:
        engine.dispose()


def test_migration_downgrade_accepts_event_scope_trigger_on_event_table(
    tmp_path: Path,
) -> None:
    db_url = f"sqlite:///{tmp_path / 'sangat-event-trigger.db'}"
    _run_migrations(db_url, "head")
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", db_url)
    previous_db_url = os.environ.get("DB_URL")
    try:
        os.environ["DB_URL"] = db_url
        command.downgrade(config, "0093_hosted_guest_temporary_subjects")
        engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
        event.listen(engine, "connect", configure_sqlite_connection)
        try:
            with Session(engine) as session:
                trigger_table = session.execute(
                    text(
                        "SELECT tbl_name FROM sqlite_master WHERE type = 'trigger' "
                        "AND name = 'trg_event_centre_attendance_update'"
                    )
                ).scalar_one()
                session.execute(
                    text(
                        "UPDATE alembic_version SET version_num = "
                        "'0094_sangat_attendance_drop_event'"
                    )
                )
                session.commit()
            assert trigger_table == "event"
        finally:
            engine.dispose()
        command.downgrade(config, "0093_hosted_guest_temporary_subjects")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url


def test_migration_downgrade_rejects_misplaced_event_scope_trigger(
    tmp_path: Path,
) -> None:
    db_url = f"sqlite:///{tmp_path / 'sangat-misplaced-trigger.db'}"
    _run_migrations(db_url, "head")
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", db_url)
    previous_db_url = os.environ.get("DB_URL")
    try:
        os.environ["DB_URL"] = db_url
        command.downgrade(config, "0093_hosted_guest_temporary_subjects")
        engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
        event.listen(engine, "connect", configure_sqlite_connection)
        try:
            with Session(engine) as session:
                session.execute(text('DROP TRIGGER "trg_event_centre_attendance_update"'))
                session.execute(
                    text(
                        'CREATE TRIGGER "trg_event_centre_attendance_update" '
                        'AFTER INSERT ON "sangat_attendance" BEGIN SELECT 1; END'
                    )
                )
                session.execute(
                    text(
                        "UPDATE alembic_version SET version_num = "
                        "'0094_sangat_attendance_drop_event'"
                    )
                )
                session.commit()
            with pytest.raises(RuntimeError, match="legacy schema is incomplete"):
                command.downgrade(config, "0093_hosted_guest_temporary_subjects")
        finally:
            engine.dispose()
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url


def test_migration_repairs_incomplete_target_schema(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'sangat-target-recovery.db'}"
    _run_migrations(db_url, "0094_sangat_attendance_drop_event")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            session.execute(text("DROP TRIGGER trg_sangat_attendance_updated_at"))
            session.execute(text("DROP TRIGGER trg_sangat_attendance_updated_at_not_null"))
            session.execute(
                text(
                    'CREATE TRIGGER "trg_sangat_attendance_centre_insert" '
                    'AFTER INSERT ON "sangat_attendance" BEGIN SELECT 1; END'
                )
            )
            session.execute(
                text("CREATE INDEX ix_sangat_attendance_event ON sangat_attendance (centre_id)")
            )
            session.execute(
                text(
                    "UPDATE alembic_version SET version_num = "
                    "'0093_hosted_guest_temporary_subjects'"
                )
            )
            session.commit()
    finally:
        engine.dispose()

    _run_migrations(db_url, "0094_sangat_attendance_drop_event")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            triggers = {
                row[0]
                for row in session.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
                )
            }
            indexes = {
                row[1] for row in session.execute(text("PRAGMA index_list('sangat_attendance')"))
            }
        assert {
            "trg_sangat_attendance_updated_at",
            "trg_sangat_attendance_updated_at_not_null",
        } <= triggers
        assert "trg_sangat_attendance_centre_insert" not in triggers
        assert "ix_sangat_attendance_event" not in indexes
    finally:
        engine.dispose()


def test_migration_downgrade_refuses_rows_with_removed_event_links(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'sangat-downgrade-rows.db'}"
    _run_migrations(db_url, "head")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            centre = _centre(session)
            session.add(SangatAttendance(centre_id=centre.id, attendance_date=date(2026, 8, 2)))
            session.commit()
    finally:
        engine.dispose()

    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", db_url)
    previous_db_url = os.environ.get("DB_URL")
    try:
        os.environ["DB_URL"] = db_url
        with pytest.raises(RuntimeError, match="their event links restored"):
            command.downgrade(config, "0093_hosted_guest_temporary_subjects")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url


def test_migration_preserves_populated_rows(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'sangat-populated.db'}"
    _run_migrations(db_url, "0093_hosted_guest_temporary_subjects")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            centre = _centre(session)
            _centre(session, name="Launceston", code="LST")
            _centre(session, name="Hobart", code="HBA")
            centre_id = centre.id
            event_type = EventType(code="regular_seva", name="Satsang")
            session.add(event_type)
            session.flush()
            event_row = Event(
                centre_id=centre.id,
                event_type_id=event_type.id,
                name="Regular Satsang",
            )
            session.add(event_row)
            session.flush()
            session.execute(
                text(
                    "INSERT INTO sangat_attendance "
                    "(id, centre_id, event_id, attendance_date, cars, adults_main_hall, "
                    "created_at, updated_at) VALUES (:id, :centre_id, :event_id, :day, "
                    ":cars, :adults, :created_at, :updated_at)"
                ),
                {
                    "id": str(uuid.uuid7()),
                    "centre_id": centre_id,
                    "event_id": event_row.id,
                    "day": date(2026, 8, 2),
                    "cars": 12,
                    "adults": 200,
                    "created_at": datetime(2026, 8, 1),
                    "updated_at": datetime(2026, 8, 1),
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
            row = session.execute(
                text(
                    "SELECT centre_id, attendance_date, cars, adults_main_hall "
                    "FROM sangat_attendance"
                )
            ).one()
        assert row == (centre_id, "2026-08-02", 12, 200)
    finally:
        engine.dispose()


def test_migration_rejects_mismatched_event_scope(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'sangat-mismatched-scope.db'}"
    _run_migrations(db_url, "0093_hosted_guest_temporary_subjects")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            centre = _centre(session)
            other = _centre(session, "Sydney", "SYD")
            event_type = EventType(code="regular_seva", name="Satsang")
            session.add(event_type)
            session.flush()
            event_row = Event(
                centre_id=other.id,
                event_type_id=event_type.id,
                name="Regular Satsang",
            )
            session.add(event_row)
            session.flush()
            session.execute(text('DROP TRIGGER "trg_sangat_attendance_centre_insert"'))
            session.execute(text('DROP TRIGGER "trg_sangat_attendance_centre_update"'))
            session.execute(
                text(
                    "INSERT INTO sangat_attendance "
                    "(id, centre_id, event_id, attendance_date, created_at, updated_at) "
                    "VALUES (:id, :centre_id, :event_id, :day, :created_at, :updated_at)"
                ),
                {
                    "id": str(uuid.uuid7()),
                    "centre_id": centre.id,
                    "event_id": event_row.id,
                    "day": date(2026, 8, 2),
                    "created_at": datetime(2026, 8, 1),
                    "updated_at": datetime(2026, 8, 1),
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
        with pytest.raises(RuntimeError, match="missing or mismatched event scope"):
            command.upgrade(config, "head")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url


def test_coordinator_event_read_permission_is_migration_backed(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'coordinator-event-read.db'}"
    _run_migrations(db_url, "0094_sangat_attendance_drop_event")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            session.execute(
                text(
                    "DELETE FROM role_permission WHERE role_id = "
                    "(SELECT id FROM role WHERE name = 'COORDINATOR') AND permission_id = "
                    "(SELECT id FROM permission WHERE code = 'event.read')"
                )
            )
            session.commit()
            before = session.execute(
                text(
                    "SELECT COUNT(*) FROM role_permission rp "
                    "JOIN role r ON r.id = rp.role_id "
                    "JOIN permission p ON p.id = rp.permission_id "
                    "WHERE r.name = 'COORDINATOR' AND p.code = 'event.read'"
                )
            ).scalar_one()
        assert before == 0
    finally:
        engine.dispose()

    _run_migrations(db_url, "head")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            after = session.execute(
                text(
                    "SELECT COUNT(*) FROM role_permission rp "
                    "JOIN role r ON r.id = rp.role_id "
                    "JOIN permission p ON p.id = rp.permission_id "
                    "WHERE r.name = 'COORDINATOR' AND p.code = 'event.read'"
                )
            ).scalar_one()
        assert after == 1
    finally:
        engine.dispose()


def test_coordinator_centre_read_permission_is_migration_backed(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'coordinator-centre-read.db'}"
    _run_migrations(db_url, "0095_coordinator_event_read")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            session.execute(
                text(
                    "DELETE FROM role_permission WHERE role_id = "
                    "(SELECT id FROM role WHERE name = 'COORDINATOR') AND permission_id = "
                    "(SELECT id FROM permission WHERE code = 'centre.read')"
                )
            )
            session.commit()
            before = session.execute(
                text(
                    "SELECT COUNT(*) FROM role_permission rp "
                    "JOIN role r ON r.id = rp.role_id "
                    "JOIN permission p ON p.id = rp.permission_id "
                    "WHERE r.name = 'COORDINATOR' AND p.code = 'centre.read'"
                )
            ).scalar_one()
        assert before == 0
    finally:
        engine.dispose()

    _run_migrations(db_url, "head")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            after = session.execute(
                text(
                    "SELECT COUNT(*) FROM role_permission rp "
                    "JOIN role r ON r.id = rp.role_id "
                    "JOIN permission p ON p.id = rp.permission_id "
                    "WHERE r.name = 'COORDINATOR' AND p.code = 'centre.read'"
                )
            ).scalar_one()
        assert after == 1
    finally:
        engine.dispose()
