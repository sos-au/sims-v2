"""Contract tests for the synthetic legacy source database."""

# ruff: noqa: E501
# Long SQL literals preserve the legacy schema and row shapes used by tests.
from __future__ import annotations

import os
import sqlite3
import stat
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import app.legacy_migration.manifest as manifest_module
import app.legacy_migration.source as source_module
from app.legacy_migration.manifest import build_media_manifest, media_manifest_digest
from app.legacy_migration.source import (
    SourceConfig,
    SourceError,
    build_source_manifest,
    iter_row_manifests,
    open_source,
    source_file_sha256,
    validate_source,
)
from app.legacy_migration.types import (
    DecisionDisposition,
    MigrationDecision,
    MigrationIssue,
    SourceRef,
    source_identity_digest,
)
from app.legacy_migration.workspace import create_run_directory, create_run_file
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
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name != 'sqlite_sequence'"
            )
        }
    assert tables == set(LEGACY_SOURCE_TABLES)


def test_fixture_relationships_cover_people_cards_and_activity(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    with fixture.connect() as connection:
        repeated_phone = connection.execute(
            "SELECT mobile, COUNT(*) FROM sangat_person GROUP BY mobile HAVING mobile IS NOT NULL AND COUNT(*) > 1"
        ).fetchone()
        family_members = connection.execute(
            "SELECT sangat_member_id FROM sangat_family_member WHERE family_id = 200 ORDER BY sangat_member_id"
        ).fetchall()
        cards = connection.execute(
            "SELECT COUNT(*) FROM sevamgmt_sevadar_idcard WHERE sevadar_id = 600"
        ).fetchone()
        joined_activity = connection.execute(
            "SELECT p.id, sv.id, seva.id, seva.assigned_team_id, attendance.id FROM sangat_person AS p JOIN sevamgmt_sevadar AS sv ON sv.person_id = p.id JOIN sevamgmt_seva AS seva ON seva.sevadar_id = sv.id JOIN attandancemgmt_attendance AS attendance ON attendance.seva_id = seva.id WHERE p.id = 100"
        ).fetchone()
    assert repeated_phone is not None and repeated_phone[1] == 2
    assert [row[0] for row in family_members] == [100, 101]
    assert cards is not None and cards[0] == 2
    assert joined_activity is not None and tuple(joined_activity) == (100, 600, 1200, 500, 1300)


def test_fixture_contains_migration_edge_cases(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    with fixture.connect() as connection:
        missing_media = connection.execute(
            "SELECT id, image FROM sevamgmt_sevadar WHERE image IS NOT NULL ORDER BY id"
        ).fetchall()
        unknown_codes = connection.execute(
            "SELECT gender_id FROM sangat_person WHERE gender_id = 'UNKNOWN_CODE' UNION ALL SELECT codes_id FROM sevamgmt_sevadar_languages WHERE codes_id = 'UNKNOWN_LANGUAGE'"
        ).fetchall()
        dst_fold = connection.execute(
            "SELECT scheduled_time FROM attandancemgmt_attendance WHERE id = 1300"
        ).fetchone()
        sevadar_statuses = connection.execute(
            "SELECT id, status_id FROM sevamgmt_sevadar ORDER BY id"
        ).fetchall()
        document = connection.execute(
            "SELECT document_path FROM sevamgmt_sevadar_document WHERE id = 901"
        ).fetchone()
    assert [(row[0], row[1]) for row in missing_media] == [
        (600, "photos/600.bin"),
        (601, "photos/missing.bin"),
    ]
    assert not (fixture.media_root / "photos/missing.bin").exists()
    missing_ref = SourceRef.from_row("sevamgmt_sevadar", 601, dict(missing_media[1]))
    missing_issue = MigrationIssue("MISSING_MEDIA", missing_ref)
    blocker = MigrationDecision(
        missing_issue.issue_id,
        DecisionDisposition.REVIEW,
        source_identity_digest("fixture-v1", (), fixture.media_manifest_digest),
    )
    assert blocker.disposition is DecisionDisposition.REVIEW
    assert missing_issue.issue_id.startswith("issue_")
    assert missing_issue.public_record()["source_table"] == "sevamgmt_sevadar"
    assert {row[0] for row in unknown_codes} == {"UNKNOWN_CODE", "UNKNOWN_LANGUAGE"}
    assert dst_fold is not None
    local = datetime.fromisoformat(dst_fold[0]).replace(tzinfo=ZoneInfo("Australia/Melbourne"))
    candidates = [local.replace(fold=n).astimezone(ZoneInfo("UTC")) for n in (0, 1)]
    assert candidates[0] != candidates[1]
    assert [
        candidate.astimezone(ZoneInfo("Australia/Melbourne")).replace(tzinfo=None)
        for candidate in candidates
    ] == [local.replace(tzinfo=None)] * 2
    gap = datetime(2024, 10, 6, 2, 30, tzinfo=ZoneInfo("Australia/Melbourne"))
    assert gap.astimezone(ZoneInfo("UTC")).astimezone(ZoneInfo("Australia/Melbourne")).replace(
        tzinfo=None
    ) != gap.replace(tzinfo=None)
    assert [tuple(row) for row in sevadar_statuses] == [
        (600, "ACTIVE"),
        (601, "DRAFT"),
        (602, "CLOSED"),
    ]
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


def test_foreign_key_validation_fetches_one_violation(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    seen_sizes: list[int] = []

    class CursorSpy:
        def __init__(self, cursor: object) -> None:
            self._cursor = cursor

        def fetchone(self) -> sqlite3.Row | None:
            return self._cursor.fetchone()  # type: ignore[attr-defined]

        def fetchmany(self, size: int) -> list[sqlite3.Row]:
            seen_sizes.append(size)
            return self._cursor.fetchmany(size)  # type: ignore[attr-defined]

    class ConnectionSpy:
        def __init__(self, connection: sqlite3.Connection) -> None:
            self._connection = connection

        def execute(self, query: str) -> CursorSpy:
            return CursorSpy(self._connection.execute(query))

    with open_source(fixture.database_path) as connection:
        source_module._validate_integrity(ConnectionSpy(connection))  # type: ignore[arg-type]
    assert seen_sizes == [1]


def test_fixture_builds_same_source_rows_in_different_directories(tmp_path: Path) -> None:
    first = build_legacy_database(tmp_path / "first")
    second = build_legacy_database(tmp_path / "second")
    with first.connect() as left, second.connect() as right:
        for table in LEGACY_SOURCE_TABLES:
            left_rows = left.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
            right_rows = right.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
            assert [tuple(row) for row in left_rows] == [tuple(row) for row in right_rows]
    assert first.media_manifest_digest == second.media_manifest_digest


def test_immutable_source_rejects_dml_and_preserves_digest(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    before = source_file_sha256(fixture.database_path)
    with open_source(fixture.database_path) as connection:
        for statement in (
            "INSERT INTO auth_group(id, name) VALUES (999, 'blocked')",
            "UPDATE auth_group SET name = 'blocked' WHERE id = 1",
            "DELETE FROM auth_group WHERE id = 1",
        ):
            with pytest.raises(sqlite3.OperationalError):
                connection.execute(statement)
    assert source_file_sha256(fixture.database_path) == before


def test_source_validation_and_manifest_are_deterministic(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    signature = validate_source(fixture.database_path)
    media = build_media_manifest(fixture.media_root, chunk_size=3)
    source = build_source_manifest(
        fixture.database_path,
        config=SourceConfig(batch_size=2, hash_chunk_size=3),
        media_manifest_digest=media_manifest_digest(media),
    )
    assert source.schema_signature == signature
    assert len(source.tables) == 34
    assert source.tables == tuple(sorted(source.tables, key=lambda table: table.name))
    assert source.tables[0].row_count == 1
    assert source.source_sha256 == source_file_sha256(fixture.database_path)


def test_unregistered_source_tables_are_ignored(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    baseline_signature = validate_source(fixture.database_path)
    connection = sqlite3.connect(fixture.database_path)
    try:
        connection.execute(
            "CREATE TABLE allocation_sevademand (id INTEGER PRIMARY KEY, demand INTEGER)"
        )
        connection.execute("INSERT INTO allocation_sevademand(id, demand) VALUES (1, 42)")
        connection.commit()
    finally:
        connection.close()
    assert validate_source(fixture.database_path) == baseline_signature
    manifest = build_source_manifest(fixture.database_path)
    assert len(manifest.tables) == len(LEGACY_SOURCE_TABLES)
    assert all(table.name in LEGACY_SOURCE_TABLES for table in manifest.tables)


def test_row_manifest_stream_uses_small_batches(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    seen_sizes: list[int] = []

    class CursorSpy:
        def __init__(self, cursor: object) -> None:
            self._cursor = cursor

        def fetchmany(self, size: int) -> list[sqlite3.Row]:
            seen_sizes.append(size)
            assert size <= 2
            return self._cursor.fetchmany(size)  # type: ignore[attr-defined]

        def fetchall(self) -> list[sqlite3.Row]:
            return self._cursor.fetchall()  # type: ignore[attr-defined]

    class ConnectionSpy:
        def __init__(self, connection: sqlite3.Connection) -> None:
            self._connection = connection

        def execute(self, query: str) -> CursorSpy:
            return CursorSpy(self._connection.execute(query))

    with open_source(fixture.database_path) as connection:
        rows = list(iter_row_manifests(ConnectionSpy(connection), "configmgmt_codes", batch_size=2))  # type: ignore[arg-type]
    assert len(rows) == 23
    assert len(seen_sizes) > 1
    assert [row.primary_key for row in rows] == sorted(row.primary_key for row in rows)
    assert all(len(row.digest) == 64 for row in rows)


def test_source_sidecars_and_size_limit_are_rejected(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    sidecar = Path(f"{fixture.database_path}-wal")
    sidecar.write_bytes(b"sidecar")
    with pytest.raises(SourceError, match="sidecar"):
        source_file_sha256(fixture.database_path)
    sidecar.unlink()
    with pytest.raises(SourceError, match="maximum size"):
        source_file_sha256(fixture.database_path, config=SourceConfig(max_source_size_bytes=1))


def test_media_manifest_rejects_symlinks_and_hashes_in_chunks(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    manifest = build_media_manifest(fixture.media_root, chunk_size=1)
    assert (
        build_media_manifest(fixture.media_root, max_files=1)[0].relative_path == "photos/600.bin"
    )
    assert manifest[0].relative_path == "photos/600.bin"
    assert manifest[0].size == len(b"synthetic-fixture-media-v1")
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"outside")
    (fixture.media_root / "outside-link").symlink_to(outside)
    with pytest.raises(SourceError, match="symlink"):
        build_media_manifest(fixture.media_root)


def test_media_manifest_enforces_entry_and_depth_limits(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    with pytest.raises(SourceError, match="entry count"):
        build_media_manifest(fixture.media_root, max_entries=1)
    with pytest.raises(SourceError, match="depth"):
        build_media_manifest(fixture.media_root, max_depth=0)


def test_media_hash_ignores_access_time_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = build_legacy_database(tmp_path)
    real_fstat = manifest_module.os.fstat
    calls = 0

    class AccessTimeShiftedStat:
        def __init__(self, result: os.stat_result) -> None:
            self._result = result

        @property
        def st_atime(self) -> float:
            return self._result.st_atime + 1

        def __getattr__(self, name: str) -> object:
            return getattr(self._result, name)

    def fstat_with_access_time_change(descriptor: int) -> object:
        nonlocal calls
        calls += 1
        result = real_fstat(descriptor)
        return AccessTimeShiftedStat(result) if calls == 2 else result

    monkeypatch.setattr(manifest_module.os, "fstat", fstat_with_access_time_change)
    assert build_media_manifest(fixture.media_root)[0].relative_path == "photos/600.bin"
    assert calls >= 4


def test_run_workspace_is_restrictive_and_fresh(tmp_path: Path) -> None:
    run = create_run_directory(tmp_path / "runs", "run-001")
    assert stat.S_IMODE(run.stat().st_mode) == 0o700
    artifact = create_run_file(run, "manifest.json")
    assert stat.S_IMODE(artifact.stat().st_mode) == 0o600
    with pytest.raises(ValueError, match="owner-readable"):
        create_run_file(run, "write-only", mode=0o200)
    assert not (run / "write-only").exists()
    with pytest.raises(SourceError, match="already exists"):
        create_run_file(run, "manifest.json")
    with pytest.raises(SourceError, match="already exists"):
        create_run_directory(tmp_path / "runs", "run-001")
