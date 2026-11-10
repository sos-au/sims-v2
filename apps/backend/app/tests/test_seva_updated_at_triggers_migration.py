"""Revision 0142: restore the seva updated_at triggers that 0141 dropped."""

from __future__ import annotations

import os
from importlib import import_module
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, create_engine

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.models.centre import Centre
from app.models.sangat import Sangat
from app.models.seva import Seva, SevaRole
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Sevadar
from app.tests.conftest import _run_migrations

pytestmark = pytest.mark.unit

SECONDARY_ROLES_REVISION = "0141_seva_secondary_roles"
RESTORE_REVISION = "0142_restore_seva_triggers"
STALE_UPDATED_AT = "2000-01-01 00:00:00"


def _engine(db_url: str):
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    return engine


def _alembic(db_url: str, action: str, revision: str) -> None:
    previous = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        getattr(command, action)(config, revision)
    finally:
        if previous is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous


def _expected_triggers() -> dict[str, str]:
    updated_at = import_module("app.alembic.versions.0049_updated_at_authority")
    return {
        "trg_seva_updated_at": updated_at._sqlite_trigger("seva", strict=True),
        "trg_seva_updated_at_not_null": updated_at._sqlite_null_trigger("seva"),
    }


def _normalised(sql: str) -> str:
    # SQLite stores trigger SQL without the IF NOT EXISTS clause.
    return sql.replace("CREATE TRIGGER IF NOT EXISTS ", "CREATE TRIGGER ")


def _seva_triggers(db_url: str) -> dict[str, str]:
    engine = _engine(db_url)
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT name, sql FROM sqlite_master "
                    "WHERE type = 'trigger' AND name IN "
                    "('trg_seva_updated_at', 'trg_seva_updated_at_not_null')"
                )
            ).all()
    finally:
        engine.dispose()
    return {name: _normalised(sql) for name, sql in rows}


def _seed_seva(db_url: str) -> str:
    engine = _engine(db_url)
    try:
        with Session(engine) as session:
            centre = Centre(name="Trigger Centre", code="TRG", state="NSW")
            event_type = EventType(code="ET-TRG", name="Trigger type")
            session.add_all([centre, event_type])
            session.flush()
            area = SevaArea(
                parent_centre_id=centre.id,
                event_type_id=event_type.id,
                name="Trigger Area",
                code="TRG.AREA",
                depth=0,
            )
            sangat = Sangat(centre_id=centre.id, first_name="Trigger", last_name="Sevadar")
            session.add_all([area, sangat])
            session.flush()
            sevadar = Sevadar(sangat_id=sangat.id, simsv1_sevadar_id=914201)
            seva_event = Event(
                centre_id=centre.id,
                event_type_id=event_type.id,
                name="Trigger Event",
                is_active=True,
            )
            session.add_all([sevadar, seva_event])
            session.flush()
            seva = Seva(
                sevadar_id=sevadar.id,
                event_id=seva_event.id,
                seva_area_id=area.id,
                role=SevaRole.SEVADAR,
            )
            session.add(seva)
            session.commit()
            return seva.id
    finally:
        engine.dispose()


def _assert_triggers_enforce_updated_at(db_url: str, seva_id: str) -> None:
    engine = _engine(db_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE seva SET comments = 'moved', updated_at = :stale WHERE id = :id"),
                {"stale": STALE_UPDATED_AT, "id": seva_id},
            )
            updated_at = connection.execute(
                text("SELECT updated_at FROM seva WHERE id = :id"), {"id": seva_id}
            ).scalar_one()
        assert str(updated_at) != STALE_UPDATED_AT

        with pytest.raises(IntegrityError, match="updated_at cannot be NULL"):
            with engine.begin() as connection:
                connection.execute(
                    text("UPDATE seva SET updated_at = NULL WHERE id = :id"), {"id": seva_id}
                )
    finally:
        engine.dispose()


@pytest.mark.migration
def test_restore_seva_triggers_after_secondary_roles_rebuild(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'seva-triggers.db'}"
    _run_migrations(db_url, SECONDARY_ROLES_REVISION)
    assert _seva_triggers(db_url) == {}

    _run_migrations(db_url, RESTORE_REVISION)
    expected = {name: _normalised(sql) for name, sql in _expected_triggers().items()}
    assert _seva_triggers(db_url) == expected

    _run_migrations(db_url)
    seva_id = _seed_seva(db_url)
    _assert_triggers_enforce_updated_at(db_url, seva_id)

    _alembic(db_url, "downgrade", SECONDARY_ROLES_REVISION)
    assert _seva_triggers(db_url) == expected

    _alembic(db_url, "upgrade", "head")
    assert _seva_triggers(db_url) == expected
    _assert_triggers_enforce_updated_at(db_url, seva_id)
