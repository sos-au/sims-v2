"""Cross-cutting database integrity coverage for Plan 12."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlmodel import Session, create_engine

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.models.centre import Centre
from app.tests.conftest import _run_migrations

pytestmark = [pytest.mark.integration, pytest.mark.regression]


def test_direct_update_refreshes_updated_at(migrated_session: Session) -> None:
    old_timestamp = datetime(2000, 1, 1)
    centre = Centre(name="Melbourne", code="MEL", updated_at=old_timestamp)
    migrated_session.add(centre)
    migrated_session.commit()

    migrated_session.execute(
        text("UPDATE centre SET name = :name WHERE id = :id"),
        {"name": "Melbourne Updated", "id": centre.id},
    )
    migrated_session.commit()

    updated_at = migrated_session.execute(
        text("SELECT updated_at FROM centre WHERE id = :id"), {"id": centre.id}
    ).scalar_one()
    assert datetime.fromisoformat(str(updated_at)) > old_timestamp


def test_updated_at_integrity_migration_rolls_back_and_reapplies(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'updated-at.db'}"
    _run_migrations(db_url)
    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        command.downgrade(config, "0040_attendance_provenance")

        engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
        event.listen(engine, "connect", configure_sqlite_connection)
        with Session(engine) as session:
            trigger_names = session.execute(
                text(
                    "SELECT name FROM sqlite_master WHERE type = 'trigger' "
                    "AND name = 'trg_centre_updated_at'"
                )
            ).all()
        engine.dispose()
        assert trigger_names == []

        command.upgrade(config, "head")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url
