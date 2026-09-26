"""Plan 15 QR migration preserves current and legacy card credentials."""

from __future__ import annotations

import hashlib
import hmac
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlmodel import Session, create_engine

from app.core.config import Settings
from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.tests.conftest import _run_migrations

pytestmark = [pytest.mark.integration, pytest.mark.migration]

_LEGACY_MIGRATION_SECRET = "legacy-migration-test-secret"


def _legacy_migration_digest(token: str) -> str:
    return hmac.new(
        _LEGACY_MIGRATION_SECRET.encode("utf-8"),
        token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def test_qr_migration_hashes_current_and_legacy_tokens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = f"sqlite:///{tmp_path / 'qr-credentials.db'}"
    _run_migrations(db_url, "0053_utc_datetime_authority")
    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
        event.listen(engine, "connect", configure_sqlite_connection)
        now = datetime.now(UTC)
        with Session(engine) as session:
            session.execute(
                text(
                    "INSERT INTO centre (id, name, code, created_at, updated_at) "
                    "VALUES ('centre-qr', 'QR Centre', 'QRC', :now, :now)"
                ),
                {"now": now},
            )
            session.execute(
                text(
                    "INSERT INTO sangat (id, centre_id, first_name, last_name, status, "
                    "created_at, updated_at) "
                    "VALUES ('sangat-qr', 'centre-qr', 'QR', 'Kaur', 'ACTIVE', :now, :now)"
                ),
                {"now": now},
            )
            session.execute(
                text(
                    "INSERT INTO sevadar (id, sangat_id, status, qr_code, previous_qr_code, "
                    "created_at, updated_at) VALUES "
                    "('sevadar-qr', 'sangat-qr', 'ACTIVE', 'current-token', "
                    "'previous-token', :now, :now)"
                ),
                {"now": now},
            )
            session.execute(
                text(
                    "INSERT INTO external_identifier_alias "
                    "(id, source_system, namespace, identifier_type, entity_type, external_id, "
                    "site_scope, entity_uuid, valid_from, provenance, active_key, created_at, "
                    "updated_at) VALUES "
                    "('alias-qr', 'legacy_qr', 'qr', 'CARD_CODE', 'sevadar', "
                    "'current-token', 'centre-qr', 'sevadar-qr', :now, '{}', 'alias-key', "
                    ":now, :now)"
                ),
                {"now": now},
            )
            session.commit()
        engine.dispose()

        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        # Revision 0054 is frozen and needs its historical secret for populated data.
        monkeypatch.setattr(Settings, "SECRET_KEY", _LEGACY_MIGRATION_SECRET, raising=False)
        command.upgrade(config, "head")

        engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
        event.listen(engine, "connect", configure_sqlite_connection)
        with Session(engine) as session:
            rows = session.execute(
                text("SELECT kind, status, token_digest, replacement_for_id FROM qr_credential")
            ).all()
            columns = {row[1] for row in session.execute(text("PRAGMA table_info('sevadar')"))}
            aliases = session.execute(
                text(
                    "SELECT identifier_type, external_id FROM external_identifier_alias "
                    "WHERE entity_uuid = 'sevadar-qr' ORDER BY identifier_type"
                )
            ).all()
            triggers = {
                row[0]
                for row in session.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
                )
            }
        engine.dispose()
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url

    by_digest = {row[2]: row for row in rows}
    previous = by_digest[_legacy_migration_digest("previous-token")]
    current = by_digest[_legacy_migration_digest("current-token")]
    assert {row[0] for row in rows} == {"OPAQUE", "LEGACY"}
    assert previous[1] == "REPLACED"
    assert current[0] == "LEGACY"
    assert current[1] == "ACTIVE"
    assert current[3] is not None
    assert "qr_code" not in columns
    assert "previous_qr_code" not in columns
    assert aliases == [
        ("CARD_CODE", "current-token"),
        ("CARD_CODE_DIGEST", _legacy_migration_digest("current-token")),
    ]
    assert {
        "trg_sevadar_updated_at",
        "trg_sevadar_updated_at_not_null",
        "trg_sevadar_seva_scope_update",
    } <= triggers


def test_qr_migration_rejects_cross_owner_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = f"sqlite:///{tmp_path / 'qr-collision.db'}"
    _run_migrations(db_url, "0053_utc_datetime_authority")
    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
        event.listen(engine, "connect", configure_sqlite_connection)
        now = datetime.now(UTC)
        with Session(engine) as session:
            session.execute(
                text(
                    "INSERT INTO centre (id, name, code, created_at, updated_at) "
                    "VALUES ('centre-collision', 'Collision Centre', 'COL', :now, :now)"
                ),
                {"now": now},
            )
            session.execute(
                text(
                    "INSERT INTO sangat (id, centre_id, first_name, last_name, status, "
                    "created_at, updated_at) VALUES "
                    "('sangat-owner', 'centre-collision', 'Owner', 'Kaur', 'ACTIVE', :now, :now), "
                    "('sangat-other', 'centre-collision', 'Other', 'Kaur', 'ACTIVE', :now, :now)"
                ),
                {"now": now},
            )
            session.execute(
                text(
                    "INSERT INTO sevadar (id, sangat_id, status, qr_code, created_at, updated_at) "
                    "VALUES ('sevadar-owner', 'sangat-owner', 'ACTIVE', NULL, :now, :now), "
                    "('sevadar-other', 'sangat-other', 'ACTIVE', 'shared-token', :now, :now)"
                ),
                {"now": now},
            )
            session.execute(
                text(
                    "INSERT INTO external_identifier_alias "
                    "(id, source_system, namespace, identifier_type, entity_type, external_id, "
                    "site_scope, entity_uuid, valid_from, provenance, active_key, created_at, "
                    "updated_at) VALUES "
                    "('alias-collision', 'legacy_qr', 'qr', 'CARD_CODE', 'sevadar', "
                    "'shared-token', 'centre-collision', 'sevadar-owner', :now, '{}', "
                    "'alias-collision-key', :now, :now)"
                ),
                {"now": now},
            )
            session.commit()
        engine.dispose()

        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        with pytest.raises(RuntimeError, match="belongs to another sevadar"):
            monkeypatch.setattr(Settings, "SECRET_KEY", _LEGACY_MIGRATION_SECRET, raising=False)
            command.upgrade(config, "head")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url
