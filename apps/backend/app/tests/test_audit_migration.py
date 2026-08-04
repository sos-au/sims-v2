"""Audit contract migration rollback coverage."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlmodel import Session, create_engine

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.models.audit_log import AuditLog
from app.tests.conftest import _run_migrations

pytestmark = [pytest.mark.integration, pytest.mark.regression]


def test_audit_contract_downgrade_refuses_metadata_loss(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'audit-contract.db'}"
    _run_migrations(db_url, "0036_site_scope_foundation")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        session.execute(
            text(
                "INSERT INTO audit_log "
                "(id, entity_type, entity_id, action, field, old_value, new_value, "
                "created_at, updated_at) VALUES "
                "('audit-legacy', 'sevadar', 'sevadar-1', 'update', 'qr-code', "
                "'old-secret', 'new-secret', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP), "
                "('audit-fieldless', 'sangat', 'sangat-1', 'update', NULL, "
                "'raw-secret', 'raw-secret-2', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP), "
                "('audit-null', 'sangat', 'sangat-1', 'update', 'token', NULL, "
                "'token-secret', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP), "
                "('audit-tab', 'sangat', 'sangat-1', 'update', CHAR(9), "
                "'tab-secret', 'tab-secret-2', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP), "
                "('audit-raw', 'sangat', 'sangat-1', 'update', 'raw-secret', "
                "'raw-secret', 'raw-secret-2', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP), "
                "('audit-safe', 'sangat', 'sangat-1', 'update', 'displayName', "
                "'Safe', 'Safer', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
        session.execute(
            text(
                "INSERT INTO audit_log "
                "(id, entity_type, entity_id, action, field, old_value, new_value, "
                "created_at, updated_at) VALUES "
                "('audit-long', 'sangat', 'sangat-1', 'update', 'displayName', "
                ":old_value, :new_value, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"old_value": "x" * 600, "new_value": "y" * 600},
        )
        session.commit()
    engine.dispose()

    _run_migrations(db_url, "0053_utc_datetime_authority")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        row = session.execute(
            text(
                "SELECT old_value, new_value, event_class, source, schema_version, "
                "redaction_policy FROM audit_log "
                "WHERE id = 'audit-legacy'"
            )
        ).one()
        assert row == (
            "[REDACTED]",
            "[REDACTED]",
            "DOMAIN_CHANGE",
            "UNKNOWN",
            1,
            "legacy-redacted-v1",
        )
        fieldless = session.execute(
            text("SELECT old_value, new_value FROM audit_log WHERE id = 'audit-fieldless'")
        ).one()
        assert fieldless == ("[REDACTED]", "[REDACTED]")
        null_value = session.execute(
            text("SELECT old_value, new_value FROM audit_log WHERE id = 'audit-null'")
        ).one()
        assert null_value == (None, "[REDACTED]")
        tab_value = session.execute(
            text("SELECT old_value, new_value FROM audit_log WHERE id = 'audit-tab'")
        ).one()
        assert tab_value == ("[REDACTED]", "[REDACTED]")
        raw_value = session.execute(
            text("SELECT old_value, new_value FROM audit_log WHERE id = 'audit-raw'")
        ).one()
        assert raw_value == ("[REDACTED]", "[REDACTED]")
        safe_value = session.execute(
            text(
                "SELECT old_value, new_value, redaction_policy FROM audit_log "
                "WHERE id = 'audit-safe'"
            )
        ).one()
        assert safe_value == ("Safe", "Safer", "legacy-bounded-v1")
        long_value = session.execute(
            text(
                "SELECT old_value, new_value, redaction_policy FROM audit_log "
                "WHERE id = 'audit-long'"
            )
        ).one()
        assert len(long_value[0]) == 500
        assert len(long_value[1]) == 500
        assert long_value[2] == "legacy-bounded-v1"
        session.add(
            AuditLog(
                entity_type="sangat",
                entity_id="sangat-1",
                action="update",
                correlation_id="request-1",
                reason="test rollback",
            )
        )
        session.commit()
    engine.dispose()

    clean_url = f"sqlite:///{tmp_path / 'audit-clean.db'}"
    _run_migrations(clean_url, "0053_utc_datetime_authority")
    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = clean_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", clean_url)
        command.downgrade(config, "0036_site_scope_foundation")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url

    clean_engine = create_engine(clean_url, connect_args=engine_connect_args(clean_url))
    event.listen(clean_engine, "connect", configure_sqlite_connection)
    with Session(clean_engine) as session:
        assert session.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            "0036_site_scope_foundation"
        )
        columns = session.execute(text("PRAGMA table_info('audit_log')")).all()
        assert "schema_version" not in {row[1] for row in columns}
    clean_engine.dispose()

    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        with pytest.raises(RuntimeError, match="without losing event metadata"):
            command.downgrade(config, "0036_site_scope_foundation")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url
