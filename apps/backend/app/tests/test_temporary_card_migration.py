"""Temporary-card expiry migration coverage."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import event, text
from sqlmodel import Session, create_engine

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.tests.conftest import _run_migrations

pytestmark = [pytest.mark.integration, pytest.mark.migration]


def test_temporary_card_expiry_migration_preserves_legacy_active_cards(
    tmp_path: Path,
) -> None:
    db_url = f"sqlite:///{tmp_path / 'temporary-card-expiry.db'}"
    _run_migrations(db_url, "0103_certificate_gate_review_state")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    assigned_from = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=7)
    with Session(engine) as session:
        session.execute(
            text(
                "INSERT INTO centre (id, name, code, state, created_at, updated_at) "
                "VALUES ('legacy-card-centre', 'Legacy Card Centre', 'LEGACY-CARD', 'VIC', "
                ":now, :now)"
            ),
            {"now": assigned_from},
        )
        session.execute(
            text(
                "INSERT INTO temporary_attendance_subject "
                "(id, created_by, created_at, updated_by, updated_at, centre_id, status, "
                "collected_at) VALUES ('legacy-card-subject', NULL, :now, NULL, :now, "
                "'legacy-card-centre', 'ACTIVE', :now)"
            ),
            {"now": assigned_from},
        )
        session.execute(
            text(
                "INSERT INTO temporary_card_assignment "
                "(id, created_by, created_at, updated_by, updated_at, centre_id, "
                "temporary_subject_id, display_code, bearer_digest, status, assigned_from) "
                "VALUES ('legacy-card-assignment', NULL, :now, NULL, :now, "
                "'legacy-card-centre', 'legacy-card-subject', 'TLEGACY', :digest, "
                "'ASSIGNED', :assigned_from)"
            ),
            {
                "now": assigned_from,
                "assigned_from": assigned_from,
                "digest": "a" * 64,
            },
        )
        session.commit()
    engine.dispose()

    before_upgrade = datetime.now(UTC).replace(tzinfo=None)
    _run_migrations(db_url, "0104_attendance_intake_reconciliation")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        expires_at = session.execute(
            text(
                "SELECT expires_at FROM temporary_card_assignment "
                "WHERE id = 'legacy-card-assignment'"
            )
        ).scalar_one()
    engine.dispose()

    parsed_expires_at = datetime.fromisoformat(str(expires_at))
    assert parsed_expires_at >= before_upgrade
    assert parsed_expires_at <= before_upgrade + timedelta(hours=24, seconds=5)
