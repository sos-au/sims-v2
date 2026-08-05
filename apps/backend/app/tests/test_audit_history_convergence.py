"""Plan 10 Package 2 — legacy audit history convergence."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlmodel import Session, create_engine

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.services.audit_append_only import audit_log_mutation_window
from app.services.audit_history_convergence import (
    CONVERGED_SCHEMA_VERSION,
    assert_reconcile_invariants,
    converge_audit_history,
    legacy_action_map,
    reconcile_audit_history,
    resolve_legacy_action,
)
from app.services.audit_registry import ACTION_CATALOG
from app.tests.conftest import _run_migrations

pytestmark = [pytest.mark.integration, pytest.mark.regression]


def test_legacy_action_map_targets_are_registered() -> None:
    for target in legacy_action_map().values():
        assert target in ACTION_CATALOG


def test_resolve_legacy_action_maps_known_pairs() -> None:
    decision = resolve_legacy_action(
        entity_type="user", action="password_reset", field="local_credential"
    )
    assert decision is not None
    assert decision.mapped is True
    assert decision.target_action == "user.password_reset"

    waitlist = resolve_legacy_action(entity_type="waitlist_entry", action="update", field="status")
    assert waitlist is not None
    assert waitlist.target_action == "waitlist.status_update"

    rotation = resolve_legacy_action(
        entity_type="rotation_proposal", action="update", field="action"
    )
    assert rotation is not None
    assert rotation.target_action == "rotation.proposal_action"

    already = resolve_legacy_action(entity_type="user", action="user.role_grant")
    assert already is not None
    assert already.mapped is False

    unknown = resolve_legacy_action(entity_type="sangat", action="update", field="displayName")
    assert unknown is None


def test_converge_and_reconcile_preserves_row_count(migrated_session: Session) -> None:
    session = migrated_session
    session.execute(
        text(
            "INSERT INTO audit_log "
            "(id, entity_type, entity_id, action, event_class, source, schema_version, "
            "field, old_value, new_value, redaction_policy, created_at, updated_at) VALUES "
            "('c1', 'user', 'u1', 'password_reset', 'DOMAIN_CHANGE', 'UNKNOWN', 1, "
            "'local_credential', NULL, 'reset', 'legacy-unknown-v1', "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP), "
            "('c2', 'sevadar', 's1', 'qr_code.regenerate', 'DOMAIN_CHANGE', 'UNKNOWN', 1, "
            "'qr_code', '[REDACTED]', '[REDACTED]', 'legacy-redacted-v1', "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP), "
            "('c3', 'sangat', 'm1', 'update', 'DOMAIN_CHANGE', 'UNKNOWN', 1, "
            "'displayName', 'A', 'B', 'legacy-bounded-v1', "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP), "
            "('c4', 'rotation_proposal', 'r1', 'update', 'DOMAIN_CHANGE', 'UNKNOWN', 1, "
            "'status', 'DRAFT', 'APPROVED', 'legacy-bounded-v1', "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
    )
    session.commit()

    before = reconcile_audit_history(session)
    assert before.total_rows == 4
    assert before.legacy_unknown_rows == 4

    with audit_log_mutation_window(session.connection()):
        report = converge_audit_history(session)
    session.commit()
    assert_reconcile_invariants(report)
    assert report.total_rows == 4
    assert report.catalog_aligned_rows == 3
    assert report.legacy_unknown_rows == 1
    assert report.legacy_unknown_keys == ["sangat:update"]
    assert report.converged_rows == 3
    assert "audit_log (canonical)" in report.domain_projections

    rows = {
        r.id: r
        for r in session.execute(
            text(
                "SELECT id, action, event_class, schema_version, source, created_by "
                "FROM audit_log WHERE id IN ('c1','c2','c3','c4')"
            )
        ).all()
    }
    assert rows["c1"].action == "user.password_reset"
    assert rows["c1"].event_class == "SECURITY_DECISION"
    assert rows["c1"].schema_version == CONVERGED_SCHEMA_VERSION
    assert rows["c1"].source == "UNKNOWN"
    assert rows["c1"].created_by is None
    assert rows["c2"].action == "qr_credential.issue"
    assert rows["c4"].action == "rotation.proposal_status"
    assert rows["c3"].action == "update"
    assert rows["c3"].schema_version == 1


def test_audit_history_convergence_migration(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'audit-converge.db'}"
    _run_migrations(db_url, "0057_merge_qr_and_security_heads")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        session.execute(
            text(
                "INSERT INTO audit_log "
                "(id, entity_type, entity_id, action, event_class, source, schema_version, "
                "field, old_value, new_value, redaction_policy, created_at, updated_at) VALUES "
                "('m1', 'user', 'u1', 'grant', 'DOMAIN_CHANGE', 'UNKNOWN', 1, "
                "'role', NULL, 'CENTRE_ADMIN', 'legacy-unknown-v1', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP), "
                "('m2', 'waitlist_entry', 'w1', 'update', 'DOMAIN_CHANGE', 'UNKNOWN', 1, "
                "'status', 'WAITING', 'REMOVED', 'legacy-bounded-v1', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
        session.commit()
        before_total = session.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one()
    engine.dispose()

    _run_migrations(db_url, "0058_audit_history_convergence")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        assert session.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one() == before_total
        grant = session.execute(
            text(
                "SELECT action, event_class, schema_version, source FROM audit_log WHERE id = 'm1'"
            )
        ).one()
        assert grant == ("user.role_grant", "SECURITY_DECISION", 2, "UNKNOWN")
        waitlist = session.execute(
            text("SELECT action, event_class, schema_version FROM audit_log WHERE id = 'm2'")
        ).one()
        assert waitlist == ("waitlist.status_update", "DOMAIN_CHANGE", 2)
        report = reconcile_audit_history(session)
        assert_reconcile_invariants(report)
        assert report.legacy_unknown_rows == 0
    engine.dispose()

    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        with pytest.raises(RuntimeError, match="Cannot downgrade audit history convergence"):
            command.downgrade(config, "0057_merge_qr_and_security_heads")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url


def test_followup_migration_does_not_rewrite_immutable_history(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'audit-followup.db'}"
    _run_migrations(db_url, "0068_audit_denial_coalesce")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        session.execute(
            text(
                "INSERT INTO audit_log "
                "(id, entity_type, entity_id, action, event_class, source, schema_version, "
                "field, old_value, new_value, redaction_policy, created_at, updated_at) VALUES "
                "('immutable-1', 'user', 'u1', 'legacy.action', 'DOMAIN_CHANGE', 'UNKNOWN', 1, "
                "'field', 'old', 'new', 'legacy-unknown-v1', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
        session.commit()
        before = session.execute(
            text(
                "SELECT action, event_class, source, schema_version, field, old_value, new_value "
                "FROM audit_log WHERE id = 'immutable-1'"
            )
        ).one()
    engine.dispose()

    _run_migrations(db_url, "0069_audit_history_batch_followup")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        after = session.execute(
            text(
                "SELECT action, event_class, source, schema_version, field, old_value, new_value "
                "FROM audit_log WHERE id = 'immutable-1'"
            )
        ).one()
        assert after == before
    engine.dispose()
