"""Focused tests for physical card history migration."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from sqlmodel import Session, create_engine

import app.legacy_migration.runner as runner_module
from app.legacy_migration.context import source_to_target_id
from app.legacy_migration.runner import reconciliation_digest, run_migration
from app.legacy_migration.types import RunStatus
from app.services.id_cards import get_id_card_detail
from tests.helpers.legacy_database import build_legacy_database

pytestmark = [pytest.mark.unit, pytest.mark.migration]


def _rows(path: Path, query: str) -> list[tuple[object, ...]]:
    with closing(sqlite3.connect(path)) as connection, connection:
        return [tuple(row) for row in connection.execute(query).fetchall()]


def test_card_history_creates_current_card_and_all_events(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )
    report = json.loads((result.target_db.parent.parent / "final-report.json").read_text())
    card_reconciliation = report["reconciliation"]["card_reconciliation"]
    assert card_reconciliation["source_event_rows"] == 2
    assert card_reconciliation["ledger_event_rows"] == 2
    assert card_reconciliation["target_event_rows"] == 3
    assert card_reconciliation["draft_card_rows"] == 1
    assert card_reconciliation["expected_current_cards"] == 1
    assert card_reconciliation["target_current_cards"] == 2
    assert (
        report["counts"]["target:migration_provenance"]
        == _rows(
            result.target_db,
            "SELECT COUNT(*) FROM migration_provenance",
        )[0][0]
    )

    assert next(stage for stage in result.stages if stage.stage == "cards").processed == 2
    engine = create_engine(f"sqlite:///{result.target_db}")
    try:
        with Session(engine) as session:
            assert len(reconciliation_digest(session)) == 64
    finally:
        engine.dispose()
    assert _rows(
        result.target_db,
        "SELECT s.card_id, c.status, c.qr_credential_id FROM id_card c "
        "JOIN sevadar s ON s.id = c.sevadar_id WHERE c.status <> 'DRAFT'",
    ) == [("3600", "ACTIVE", str(source_to_target_id("legacy-django", "qr_credential", 600)))]
    assert (
        len(_rows(result.target_db, "SELECT id FROM id_card_event WHERE event_type <> 'ISSUED'"))
        == 2
    )
    assert len(_rows(result.target_db, "SELECT id FROM id_card WHERE status <> 'DRAFT'")) == 1


def test_expiry_before_issue_is_retained_as_history_exception(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with closing(sqlite3.connect(fixture.database_path)) as connection, connection:
        connection.execute(
            "UPDATE sevamgmt_sevadar_idcard SET expiry_date = '2020-01-01' WHERE id = 1001"
        )
        connection.commit()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )
    cards_stage = next(stage for stage in result.stages if stage.stage == "cards")
    assert cards_stage.status is RunStatus.SUCCEEDED
    reasons = _rows(result.target_db, "SELECT reason FROM id_card_event")
    assert any('"chronology_exception":"expiry_precedes_issue"' in str(row[0]) for row in reasons)


def test_failed_report_counts_include_terminal_runner_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = build_legacy_database(tmp_path / "source")

    def fail_foreign_keys(*_: object, **__: object) -> None:
        raise RuntimeError("integrity failure")

    monkeypatch.setattr(runner_module, "_verify_foreign_keys", fail_foreign_keys)
    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        application_revision="test-revision",
        database_centre_code="EC",
        publish=False,
    )
    report = json.loads((result.target_db.parent.parent / "final-report.json").read_text())
    assert result.status is RunStatus.FAILED
    assert report["status"] == RunStatus.FAILED.value
    assert report["counts"]["stage:runner:processed"] == 0
    assert any(
        stage["stage"] == "runner" and stage["status"] == "FAILED" for stage in report["stages"]
    )


def test_card_events_keep_order_and_hide_card_number_references(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with closing(sqlite3.connect(fixture.database_path)) as connection, connection:
        connection.execute("UPDATE sevamgmt_sevadar_idcard SET card_number = '' WHERE id = 1001")
        connection.commit()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    events = _rows(
        result.target_db,
        "SELECT event_type, occurred_at, evidence_ref, reason "
        "FROM id_card_event WHERE event_type <> 'ISSUED' ORDER BY occurred_at, id",
    )
    assert [row[0] for row in events] == ["MARKED_PRINTED", "HANDED_OVER"]
    assert events[0][2].startswith("legacy-card:1000:sha256:")
    assert "CARD-600-OLD" not in events[0][2]
    assert events[1][2] == "legacy-card:1001:blank"
    assert "CARD-600-CURRENT" not in str(events[1])
    assert "legacy-card:1001:blank" in str(events[1][3])


def test_invalid_card_timestamp_quarantines_every_row_in_history(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with closing(sqlite3.connect(fixture.database_path)) as connection, connection:
        connection.execute(
            "UPDATE sevamgmt_sevadar_idcard SET updated_dttm = 'not-a-timestamp' WHERE id = 1001"
        )
        connection.commit()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    assert result.status is RunStatus.BLOCKED
    card_ledger = [
        row
        for row in (result.target_db.parent.parent / "ledger.jsonl").read_text().splitlines()
        if "sevamgmt_sevadar_idcard" in row
    ]
    assert len(card_ledger) == 2
    assert all('"disposition":"QUARANTINED"' in row for row in card_ledger)


def test_malformed_card_date_is_quarantined(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with closing(sqlite3.connect(fixture.database_path)) as connection, connection:
        connection.execute(
            "UPDATE sevamgmt_sevadar_idcard SET expiry_date = '2024-12-31 trailing' WHERE id = 1001"
        )
        connection.commit()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    assert _rows(result.target_db, "SELECT id FROM id_card WHERE status <> 'DRAFT'") == []
    assert (
        _rows(result.target_db, "SELECT id FROM id_card_event WHERE event_type <> 'ISSUED'") == []
    )
    card_stage = next(stage for stage in result.stages if stage.stage == "cards")
    assert card_stage.processed == 2
    assert card_stage.status is RunStatus.BLOCKED


def test_repeated_source_card_numbers_are_audited_without_target_collision(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with closing(sqlite3.connect(fixture.database_path)) as connection, connection:
        connection.execute(
            "UPDATE sevamgmt_sevadar_idcard SET card_number = 'CARD-600-OLD' WHERE id = 1001"
        )
        connection.commit()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    cards = _rows(
        result.target_db,
        "SELECT s.card_id FROM id_card c JOIN sevadar s ON s.id = c.sevadar_id "
        "WHERE c.status <> 'DRAFT'",
    )
    reasons = _rows(
        result.target_db,
        "SELECT reason FROM id_card_event WHERE event_type <> 'ISSUED' ORDER BY id",
    )
    assert cards == [("3600",)]
    assert all('"card_number_state":"repeated"' in str(row[0]) for row in reasons)


def test_card_detail_orders_equal_issue_dates_by_stable_event_id(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with closing(sqlite3.connect(fixture.database_path)) as connection, connection:
        connection.execute(
            "UPDATE sevamgmt_sevadar_idcard SET issue_date = '2023-01-01' WHERE sevadar_id = 600"
        )
        connection.commit()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )
    engine = create_engine(f"sqlite:///{result.target_db}")
    try:
        with Session(engine) as session:
            detail = get_id_card_detail(
                session,
                str(source_to_target_id("legacy-django", "id_card", 600)),
            )
    finally:
        engine.dispose()
    ids = [
        row[0]
        for row in _rows(
            result.target_db,
            "SELECT id FROM id_card_event WHERE event_type <> 'ISSUED' "
            "ORDER BY occurred_at DESC, id DESC",
        )
    ]
    assert [event.id for event in detail.events] == ids


def test_other_handover_requires_details(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with closing(sqlite3.connect(fixture.database_path)) as connection, connection:
        connection.execute(
            "UPDATE sevamgmt_sevadar_idcard "
            "SET handed_to = 'other', handover_details = '' WHERE id = 1001"
        )
        connection.commit()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    assert _rows(result.target_db, "SELECT id FROM id_card WHERE status <> 'DRAFT'") == []
    card_stage = next(stage for stage in result.stages if stage.stage == "cards")
    assert card_stage.processed == 2
    assert card_stage.status is RunStatus.BLOCKED


def test_unhanded_latest_card_clears_previous_handover_fields(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with closing(sqlite3.connect(fixture.database_path)) as connection, connection:
        connection.execute(
            "UPDATE sevamgmt_sevadar_idcard SET distribution_status = 0 WHERE id = 1001"
        )
        connection.commit()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    assert _rows(
        result.target_db,
        "SELECT status, handed_over_at, handed_to, handover_details FROM id_card "
        "WHERE status <> 'DRAFT'",
    ) == [("PRINTED", None, None, None)]


def test_v1_import_makes_draft_for_sevadars_without_print_records(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with closing(sqlite3.connect(fixture.database_path)) as connection, connection:
        connection.execute("DELETE FROM sevamgmt_sevadar_idcard")
        connection.commit()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    report = json.loads((result.target_db.parent.parent / "final-report.json").read_text())
    assert report["reconciliation"]["card_reconciliation"]["ok"] is True
    cards = _rows(
        result.target_db,
        "SELECT s.card_id, c.status, c.qr_credential_id IS NOT NULL, "
        "c.active_key = c.sevadar_id, s.card_id FROM id_card c "
        "JOIN sevadar s ON s.id = c.sevadar_id ORDER BY s.card_id",
    )
    assert cards == [("3600", "DRAFT", 1, 1, "3600"), ("3601", "DRAFT", 1, 1, "3601")]
    assert (
        _rows(result.target_db, "SELECT event_type, source FROM id_card_event")
        == [("ISSUED", "MIGRATION")] * 2
    )
    assert _rows(
        result.target_db,
        "SELECT COUNT(*) FROM sevadar s WHERE NOT EXISTS "
        "(SELECT 1 FROM id_card c WHERE c.sevadar_id = s.id)",
    ) == [(0,)]
