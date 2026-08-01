"""Tests for the Plan 18 backend test harness."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, create_engine

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.tests.conftest import _run_migrations

pytestmark = pytest.mark.integration


def test_migrated_session_has_alembic_version(migrated_session):
    version = migrated_session.exec(text("select version_num from alembic_version")).one()
    assert version


def test_migrated_sqlite_enables_foreign_keys(migrated_session):
    enabled = migrated_session.exec(text("pragma foreign_keys")).one()
    assert enabled[0] == 1


def test_migrated_sqlite_uses_local_runtime_pragmas(migrated_session):
    expected = {
        "busy_timeout": 10000,
        "synchronous": 1,
        "temp_store": 2,
        "cache_size": -32000,
    }

    for pragma, value in expected.items():
        row = migrated_session.exec(text(f"pragma {pragma}")).one()
        assert row[0] == value


def test_identifier_migration_preserves_populated_centre_references(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'identifier-migration.db'}"
    _run_migrations(db_url, "0033_username_login_identity")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    now = datetime(2026, 1, 1)
    with Session(engine) as session:
        session.execute(
            text(
                "INSERT INTO centre "
                "(id, name, code, is_active, created_at, updated_at) "
                "VALUES (:id, :name, :code, 1, :now, :now)"
            ),
            {"id": "centre-1", "name": "Melbourne", "code": "mel", "now": now},
        )
        session.execute(
            text(
                "INSERT INTO member "
                "(id, centre_id, status, contact_preference, created_at, updated_at) "
                "VALUES (:id, :centre_id, 'ACTIVE', 'UNSPECIFIED', :now, :now)"
            ),
            {"id": "member-1", "centre_id": "centre-1", "now": now},
        )
        session.execute(
            text(
                "INSERT INTO file "
                "(id, entity_type, entity_id, document_type, storage_key, content_type, "
                "size_bytes, created_at, updated_at) "
                "VALUES (:id, 'member', 'member-1', 'profile_photo', 'member/master.jpg', "
                "'image/jpeg', 1, :now, :now)"
            ),
            {"id": "file-1", "now": now},
        )
        session.execute(text("UPDATE member SET photo_file_id = 'file-1' WHERE id = 'member-1'"))
        session.commit()
    engine.dispose()

    _run_migrations(db_url)

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        assert (
            session.execute(text("SELECT code FROM centre WHERE id = 'centre-1'")).scalar_one()
            == "MEL"
        )
        assert (
            session.execute(text("SELECT centre_id FROM member WHERE id = 'member-1'")).scalar_one()
            == "centre-1"
        )
        assert (
            session.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == "0039_site_scope_recovery"
        )
    engine.dispose()


def test_site_scope_migration_recovers_partial_sqlite_state(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'partial-site-scope.db'}"
    _run_migrations(db_url, "0035_attendance_day_index")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO centre "
                "(id, name, code, is_active, created_at, updated_at) "
                "VALUES ('centre-1', 'Melbourne', 'MEL', 1, :now, :now)"
            ),
            {"now": datetime(2026, 1, 1)},
        )
        connection.execute(
            text("ALTER TABLE centre ADD COLUMN centre_type VARCHAR(9) DEFAULT 'PARENT' NOT NULL")
        )
        connection.execute(text("ALTER TABLE centre ADD COLUMN parent_centre_id VARCHAR(36)"))
        connection.execute(
            text(
                "ALTER TABLE centre ADD COLUMN timezone VARCHAR(64) "
                "DEFAULT 'Australia/Melbourne' NOT NULL"
            )
        )
        connection.execute(
            text("UPDATE centre SET timezone = 'Pacific/Auckland' WHERE id = 'centre-1'")
        )
        connection.execute(
            text(
                "INSERT INTO centre "
                "(id, name, code, state, is_active, centre_type, timezone, created_at, updated_at) "
                "VALUES ('centre-2', 'Sydney', 'SYD', 'NSW', 1, 'PARENT', "
                "'Australia/Melbourne', :now, :now)"
            ),
            {"now": datetime(2026, 1, 1)},
        )
        connection.execute(text("ALTER TABLE user_centre_role ADD COLUMN valid_from DATETIME"))
        connection.execute(text("ALTER TABLE user_centre_role ADD COLUMN revoked_at DATETIME"))
        connection.execute(text("ALTER TABLE user_centre_role ADD COLUMN revoked_by VARCHAR(36)"))
        connection.execute(text("ALTER TABLE user_centre_role ADD COLUMN grant_source VARCHAR(32)"))
    engine.dispose()

    _run_migrations(db_url)

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        version = session.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert version == "0039_site_scope_recovery"
        assert (
            session.execute(text("SELECT timezone FROM centre WHERE id = 'centre-1'")).scalar_one()
            == "Pacific/Auckland"
        )
        assert (
            session.execute(text("SELECT timezone FROM centre WHERE id = 'centre-2'")).scalar_one()
            == "Australia/Sydney"
        )
        role_columns = {
            row[1]
            for row in session.execute(text("PRAGMA table_info(user_centre_role)")).all()
        }
        assert {"valid_from", "revoked_at", "revoked_by", "grant_source"} <= role_columns
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO centre "
                    "(id, name, code, is_active, centre_type, parent_centre_id, timezone, "
                    "created_at, updated_at) VALUES "
                    "('centre-3', 'Satellite', 'SAT', 1, 'SATELLITE', 'missing', "
                    "'Australia/Melbourne', :now, :now)"
                ),
                {"now": datetime(2026, 1, 1)},
            )
    engine.dispose()
