"""Plan 10 Package 3 — audit_log append-only database enforcement."""

from __future__ import annotations

import pytest
from sqlalchemy import delete, text, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.user import User
from app.services.audit_append_only import (
    APPEND_ONLY_ABORT_MESSAGE,
    APPEND_ONLY_DELETE_TRIGGER,
    APPEND_ONLY_TRIGGERS,
    APPEND_ONLY_UPDATE_TRIGGER,
    UPDATED_AT_TRIGGERS,
    append_only_triggers_installed,
    audit_log_mutation_window,
    create_append_only_triggers,
    drop_append_only_triggers,
)
from app.services.audit_history_convergence import converge_audit_history
from app.services.audit_service import record_registered

pytestmark = [pytest.mark.integration, pytest.mark.regression]

_DB_ERROR = (IntegrityError, OperationalError)


def _insert_row(session: Session, row_id: str = "ao-1") -> None:
    session.execute(
        text(
            "INSERT INTO audit_log "
            "(id, entity_type, entity_id, action, event_class, source, schema_version, "
            "field, redaction_policy, created_at, updated_at) VALUES "
            "(:id, 'user', 'u1', 'user.password_reset', 'SECURITY_DECISION', 'API', 2, "
            "'local_credential', 'security-v2', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"id": row_id},
    )
    session.commit()


def test_append_only_triggers_are_installed(migrated_session: Session) -> None:
    assert append_only_triggers_installed(migrated_session) is True
    names = {
        r[0]
        for r in migrated_session.execute(
            text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
        ).all()
    }
    assert set(APPEND_ONLY_TRIGGERS) <= names
    assert not (set(UPDATED_AT_TRIGGERS) & names)


def test_direct_sql_update_and_delete_are_rejected(migrated_session: Session) -> None:
    _insert_row(migrated_session)
    with pytest.raises(_DB_ERROR, match=APPEND_ONLY_ABORT_MESSAGE):
        migrated_session.execute(
            text("UPDATE audit_log SET action = 'user.role_grant' WHERE id = 'ao-1'")
        )
        migrated_session.commit()
    migrated_session.rollback()

    with pytest.raises(_DB_ERROR, match=APPEND_ONLY_ABORT_MESSAGE):
        migrated_session.execute(text("DELETE FROM audit_log WHERE id = 'ao-1'"))
        migrated_session.commit()
    migrated_session.rollback()

    assert (
        migrated_session.execute(
            text("SELECT COUNT(*) FROM audit_log WHERE id = 'ao-1'")
        ).scalar_one()
        == 1
    )


def test_orm_and_bulk_mutations_are_rejected(migrated_session: Session) -> None:
    _insert_row(migrated_session, "ao-2")
    row = migrated_session.exec(select(AuditLog).where(AuditLog.id == "ao-2")).one()
    row.action = "user.role_revoke"
    migrated_session.add(row)
    with pytest.raises(_DB_ERROR, match=APPEND_ONLY_ABORT_MESSAGE):
        migrated_session.commit()
    migrated_session.rollback()

    with pytest.raises(_DB_ERROR, match=APPEND_ONLY_ABORT_MESSAGE):
        migrated_session.execute(
            update(AuditLog).where(AuditLog.id == "ao-2").values(action="user.role_grant")
        )
        migrated_session.commit()
    migrated_session.rollback()

    with pytest.raises(_DB_ERROR, match=APPEND_ONLY_ABORT_MESSAGE):
        migrated_session.execute(delete(AuditLog).where(AuditLog.id == "ao-2"))
        migrated_session.commit()
    migrated_session.rollback()


def test_insert_via_writer_still_works(migrated_session: Session) -> None:
    migrated_session.add(User(id="actor-ao", username="actor-ao"))
    migrated_session.flush()
    record_registered(
        migrated_session,
        action="mfa.enrol",
        entity_type="mfa_factor",
        entity_id="factor-ao",
        actor_id="actor-ao",
        field="totp",
        new_value="confirmed",
    )
    migrated_session.commit()
    assert (
        migrated_session.execute(
            text("SELECT COUNT(*) FROM audit_log WHERE entity_id = 'factor-ao'")
        ).scalar_one()
        == 1
    )


def test_converge_fails_closed_when_append_only(migrated_session: Session) -> None:
    with pytest.raises(RuntimeError, match="audit_log is append-only"):
        converge_audit_history(migrated_session)


def test_trigger_disabled_path_allows_update_then_restores(migrated_session: Session) -> None:
    _insert_row(migrated_session, "ao-3")
    connection = migrated_session.connection()
    with audit_log_mutation_window(connection):
        migrated_session.execute(
            text("UPDATE audit_log SET action = 'user.role_grant' WHERE id = 'ao-3'")
        )
        migrated_session.flush()
    migrated_session.commit()

    assert (
        migrated_session.execute(
            text("SELECT action FROM audit_log WHERE id = 'ao-3'")
        ).scalar_one()
        == "user.role_grant"
    )
    assert append_only_triggers_installed(migrated_session) is True

    with pytest.raises(_DB_ERROR, match=APPEND_ONLY_ABORT_MESSAGE):
        migrated_session.execute(
            text("UPDATE audit_log SET action = 'user.role_revoke' WHERE id = 'ao-3'")
        )
        migrated_session.commit()
    migrated_session.rollback()


def test_manual_drop_and_recreate_helpers(migrated_session: Session) -> None:
    connection = migrated_session.connection()
    drop_append_only_triggers(connection)
    assert append_only_triggers_installed(migrated_session) is False
    create_append_only_triggers(connection)
    assert append_only_triggers_installed(migrated_session) is True
    assert APPEND_ONLY_UPDATE_TRIGGER and APPEND_ONLY_DELETE_TRIGGER
