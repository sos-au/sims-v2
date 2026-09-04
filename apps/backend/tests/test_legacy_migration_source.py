"""Contract tests for the synthetic legacy source database."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.legacy_migration.types import Disposition, MigrationDecision, MigrationIssue, SourceRef, source_identity_digest
from tests.helpers.legacy_database import LEGACY_SOURCE_TABLES, build_legacy_database

pytestmark = [pytest.mark.unit, pytest.mark.migration]


def test_fixture_has_all_source_tables_and_generated_media(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    assert fixture.database_path.is_file()
    assert len(fixture.source_tables) == 34
    assert fixture.source_tables == LEGACY_SOURCE_TABLES
    assert fixture.media_root.is_dir()
    assert [entry.relative_path for entry in fixture.media_manifest] == ["photos/600.bin"]
    assert (fixture.media_root / "photos/600.bin").read_bytes() == b"synthetic-fixture-media-v1"
    with fixture.connect() as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name != 'sqlite_sequence'")}
    assert tables == set(LEGACY_SOURCE_TABLES)


def test_fixture_relationships_cover_people_cards_and_activity(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    with fixture.connect() as connection:
        repeated_phone = connection.execute("SELECT mobile, COUNT(*) FROM sangat_person GROUP BY mobile HAVING mobile IS NOT NULL AND COUNT(*) > 1").fetchone()
        family_members = connection.execute("SELECT sangat_member_id FROM sangat_family_member WHERE family_id = 200 ORDER BY sangat_member_id").fetchall()
        cards = connection.execute("SELECT COUNT(*) FROM sevamgmt_sevadar_idcard WHERE sevadar_id = 600").fetchone()
        joined_activity = connection.execute("SELECT p.id, sv.id, seva.id, seva.assigned_team_id, attendance.id FROM sangat_person AS p JOIN sevamgmt_sevadar AS sv ON sv.person_id = p.id JOIN sevamgmt_seva AS seva ON seva.sevadar_id = sv.id JOIN attandancemgmt_attendance AS attendance ON attendance.seva_id = seva.id WHERE p.id = 100").fetchone()
    assert repeated_phone is not None and repeated_phone[1] == 2
    assert [row[0] for row in family_members] == [100, 101]
    assert cards is not None and cards[0] == 2
    assert joined_activity is not None and tuple(joined_activity) == (100, 600, 1200, 500, 1300)


def test_fixture_contains_migration_edge_cases(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    with fixture.connect() as connection:
        missing_media = connection.execute("SELECT id, image FROM sevamgmt_sevadar WHERE image IS NOT NULL ORDER BY id").fetchall()
        unknown_codes = connection.execute("SELECT gender_id FROM sangat_person WHERE gender_id = 'UNKNOWN_CODE' UNION ALL SELECT codes_id FROM sevamgmt_sevadar_languages WHERE codes_id = 'UNKNOWN_LANGUAGE'").fetchall()
        dst_fold = connection.execute("SELECT scheduled_time FROM attandancemgmt_attendance WHERE id = 1300").fetchone()
        sevadar_statuses = connection.execute("SELECT id, status_id FROM sevamgmt_sevadar ORDER BY id").fetchall()
        document = connection.execute("SELECT document_path FROM sevamgmt_sevadar_document WHERE id = 901").fetchone()
    assert [(row[0], row[1]) for row in missing_media] == [(600, "photos/600.bin"), (601, "photos/missing.bin")]
    assert not (fixture.media_root / "photos/missing.bin").exists()
    missing_ref = SourceRef.from_row("sevamgmt_sevadar", 601, dict(missing_media[1]))
    missing_issue = MigrationIssue("MISSING_MEDIA", missing_ref)
    blocker = MigrationDecision(missing_issue.issue_id, Disposition.REVIEW, source_identity_digest("fixture-v1", (), fixture.media_manifest_digest))
    assert blocker.disposition is Disposition.REVIEW
    assert missing_issue.issue_id.startswith("issue_")
    assert missing_issue.public_record()["source_table"] == "sevamgmt_sevadar"
    assert {row[0] for row in unknown_codes} == {"UNKNOWN_CODE", "UNKNOWN_LANGUAGE"}
    assert dst_fold is not None
    local = datetime.fromisoformat(dst_fold[0]).replace(tzinfo=ZoneInfo("Australia/Melbourne"))
    candidates = [local.replace(fold=n).astimezone(ZoneInfo("UTC")) for n in (0, 1)]
    assert candidates[0] != candidates[1]
    assert [candidate.astimezone(ZoneInfo("Australia/Melbourne")).replace(tzinfo=None) for candidate in candidates] == [local.replace(tzinfo=None)] * 2
    gap = datetime(2024, 10, 6, 2, 30, tzinfo=ZoneInfo("Australia/Melbourne"))
    assert gap.astimezone(ZoneInfo("UTC")).astimezone(ZoneInfo("Australia/Melbourne")).replace(tzinfo=None) != gap.replace(tzinfo=None)
    assert [tuple(row) for row in sevadar_statuses] == [(600, "ACTIVE"), (601, "DRAFT"), (602, "CLOSED")]
    assert document is not None and document[0] == "docs/901.pdf"


def test_fixture_foreign_keys_are_enforced(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    with fixture.connect() as connection:
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    writable = sqlite3.connect(fixture.database_path)
    try:
        writable.execute("PRAGMA foreign_keys = ON")
        probes = [
            "INSERT INTO sangat_family_member(created_by, created_dttm, updated_by, updated_dttm, id, family_id, sangat_member_id) VALUES ('system', '2024-01-01', 'system', '2024-01-01', 999, '999', 102)",
            "INSERT INTO sevamgmt_sevadar_certificate(created_by, created_dttm, updated_by, updated_dttm, id, cert_name_id, sevadar_id) VALUES ('system', '2024-01-01', 'system', '2024-01-01', 999, 300, 999)",
            "INSERT INTO sevamgmt_seva(created_by, created_dttm, updated_by, updated_dttm, id, assigned_team_id, centre_id, event_id, role_id, sevadar_id, status_id, comments) VALUES ('system', '2024-01-01', 'system', '2024-01-01', 999, 500, 10, 999, 'SEVADAR', 600, 'ACTV', 'probe')",
            "INSERT INTO sevamgmt_waitlist(created_by, created_dttm, updated_by, updated_dttm, id, caller_attempts, original_waitlist_on, revised_waitlist_on, sevadar_id, status_id) VALUES ('system', '2024-01-01', 'system', '2024-01-01', 999, 0, '2024-01-01', '2024-01-01', 999, 'WAITING')",
            "INSERT INTO attandancemgmt_sangat_attendance(created_by, created_dttm, updated_by, updated_dttm, id, event_date, cars, adults_main_hall, adults_family_area, children_family_area, children_lwr_story_time, children_life_talk, event_id, sangat_in_buses) VALUES ('system', '2024-01-01', 'system', '2024-01-01', 999, '2024-01-01', 0, 0, 0, 0, 0, 0, 999, 0)",
        ]
        for statement in probes:
            try:
                writable.execute(statement)
                writable.commit()
            except sqlite3.IntegrityError as error:
                assert str(error) == "FOREIGN KEY constraint failed"
            else:
                pytest.fail("foreign-key probe unexpectedly committed")
            finally:
                writable.rollback()
    finally:
        writable.close()


def test_fixture_builds_same_source_rows_in_different_directories(tmp_path: Path) -> None:
    first = build_legacy_database(tmp_path / "first")
    second = build_legacy_database(tmp_path / "second")
    with first.connect() as left, second.connect() as right:
        for table in LEGACY_SOURCE_TABLES:
            left_rows = left.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
            right_rows = right.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
            assert [tuple(row) for row in left_rows] == [tuple(row) for row in right_rows]
    assert first.media_manifest_digest == second.media_manifest_digest
