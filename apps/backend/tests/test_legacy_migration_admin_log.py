"""v1 Django admin change history becomes v2 audit_log rows, one for one."""

from __future__ import annotations

import json
import sqlite3
import stat
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import event
from sqlmodel import Session, create_engine, select

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.core.time import as_utc
from app.legacy_migration.archive import verify_archive
from app.legacy_migration.context import MigrationContext, source_to_target_id
from app.legacy_migration.ledger import DispositionLedger
from app.legacy_migration.mappings import MappingBundle
from app.legacy_migration.reconcile import reconcile_ledgers
from app.legacy_migration.runner import (
    _enable_sqlite_foreign_keys,
    _stage_sources,
    initialise_target,
    run_migration,
)
from app.legacy_migration.source import SourceConfig
from app.legacy_migration.stages import STAGE_ORDER
from app.legacy_migration.stages.admin_log import migrate_admin_log
from app.legacy_migration.stages.reference import migrate_reference
from app.legacy_migration.types import RunStatus, StageResult
from app.models.audit_log import AuditLog
from app.services.audit_explorer import AuditQueryFilters, query_audit_rows, row_to_plain
from tests.helpers.legacy_database import LegacyDatabaseFixture, build_legacy_database

pytestmark = [pytest.mark.unit, pytest.mark.migration]

_SYSTEM = "legacy-django"
_TIME = "2024-03-05 06:07:08.123456"
_INSTANT = datetime(2024, 3, 5, 6, 7, 8, 123456, tzinfo=UTC)
_CONTENT_TYPES = (
    (2, "sangat", "person"),
    (3, "sangat", "family"),
    (4, "configmgmt", "codes"),
    (5, "attandancemgmt", "attendance"),
    (6, "sevamgmt", "skill"),
    (7, "legacyappwithaverylongname", "modelwithalongername"),
    (8, "configmgmt", "centre"),
    (9, "configmgmt", "address"),
    (10, "sevamgmt", "sevadar_idcard"),
)


def _source(tmp_path: Path, rows: list[tuple[Any, ...]]) -> LegacyDatabaseFixture:
    fixture = build_legacy_database(tmp_path / "source")
    with closing(sqlite3.connect(fixture.database_path)) as connection, connection:
        connection.executemany(
            "INSERT INTO django_content_type(id,app_label,model) VALUES (?,?,?)", _CONTENT_TYPES
        )
        connection.executemany(
            "INSERT INTO django_admin_log(id,action_time,object_id,object_repr,change_message,"
            "content_type_id,user_id,action_flag) VALUES (?,?,?,?,?,?,?,?)",
            rows,
        )
    return fixture


def _run_stage(
    tmp_path: Path, fixture: LegacyDatabaseFixture, name: str = "target"
) -> tuple[StageResult, dict[str, dict[str, Any]], list[dict[str, Any]], list[Any]]:
    target = initialise_target(tmp_path / f"{name}.sqlite")
    engine = create_engine(f"sqlite:///{target}")
    event.listen(engine, "connect", _enable_sqlite_foreign_keys)
    try:
        with fixture.connect() as source, Session(engine) as session:
            ledger = DispositionLedger(expected_sources=_stage_sources(source, SourceConfig()))
            context = MigrationContext(_SYSTEM, session, tmp_path / f"{name}-media", ledger)
            # v2 centres and codes give the stage real records to point at.
            assert migrate_reference(context, source).status is RunStatus.SUCCEEDED
            result = migrate_admin_log(context, source, batch_size=2)
            imported = select(AuditLog).where(AuditLog.source == "MIGRATION")
            rows = {
                str(row.correlation_id): row.model_dump() for row in session.exec(imported).all()
            }
            records = list(ledger.iter_records(source_table="django_admin_log"))
            issues = list(context.issues)
    finally:
        engine.dispose()
    return result, rows, records, issues


def _target(table: str, key: str | int) -> str:
    return str(source_to_target_id(_SYSTEM, table, key))


def test_each_action_flag_maps_to_one_audit_row_with_v1_values(tmp_path: Path) -> None:
    changed = '[{"changed": {"fields": ["Mobile"]}}]'
    fixture = _source(
        tmp_path,
        [
            (1801, _TIME, "REGS", "Example code", '[{"added": {}}]', 4, 1, 1),
            (1802, _TIME, "REGS", "Example code", changed, 4, 1, 2),
            (1803, _TIME, "REGS", "Example code", "", 4, 1, 3),
        ],
    )

    result, rows, records, issues = _run_stage(tmp_path, fixture)

    assert (result.stage, result.status, result.processed, issues) == (
        "admin_log",
        RunStatus.SUCCEEDED,
        4,
        [],
    )
    actor = _target("configmgmt_sotsuser", 1)
    for source_id, action, message in (
        (1801, "v1.addition", '[{"added": {}}]'),
        (1802, "v1.change", changed),
        (1803, "v1.deletion", ""),
    ):
        assert rows[f"legacy-admin-log:{source_id}"] == {
            "id": _target("django_admin_log", source_id),
            "created_by": actor,
            "created_at": _INSTANT,
            "updated_by": actor,
            "updated_at": _INSTANT,
            "entity_type": "legacy_configuration_code",
            "entity_id": _target("configmgmt_codes", "REGS"),
            "action": action,
            "event_class": "SYSTEM_IMPORT",
            "source": "MIGRATION",
            "schema_version": 1,
            "field": None,
            "old_value": None,
            "new_value": message,
            "correlation_id": f"legacy-admin-log:{source_id}",
            "reason": "Example code",
            "subject_version": None,
            "redaction_policy": "default-v1",
            "centre_id": None,
        }, action
    assert {(r["source_primary_key"], r["disposition"], r["target_ref"]) for r in records} == {
        (key, "MIGRATE", _target("django_admin_log", key)) for key in (1700, 1801, 1802, 1803)
    }


def test_content_type_with_no_v2_table_keeps_v1_name_and_object_id(tmp_path: Path) -> None:
    fixture = _source(tmp_path, [(1810, _TIME, "SK1", "Synthetic skill", "", 6, 1, 2)])

    result, rows, _, _ = _run_stage(tmp_path, fixture)

    assert result.status is RunStatus.SUCCEEDED
    # Fixture row 1700 names content type sots.user, which has no v1 table in the registry.
    assert (
        rows["legacy-admin-log:1700"]["entity_type"],
        rows["legacy-admin-log:1700"]["entity_id"],
    ) == (
        "sots.user",
        "100",
    )
    assert (
        rows["legacy-admin-log:1810"]["entity_type"],
        rows["legacy-admin-log:1810"]["entity_id"],
    ) == (
        "sevamgmt.skill",
        "SK1",
    )


def test_row_for_a_deleted_v1_object_still_imports(tmp_path: Path) -> None:
    fixture = _source(tmp_path, [(1820, _TIME, "999999", "Removed person", "", 2, 1, 3)])

    result, rows, records, _ = _run_stage(tmp_path, fixture)

    assert result.status is RunStatus.SUCCEEDED
    row = rows["legacy-admin-log:1820"]
    assert (row["entity_type"], row["entity_id"]) == ("sangat.person", "999999")
    assert any(r["source_primary_key"] == 1820 and r["disposition"] == "MIGRATE" for r in records)


def test_object_whose_v2_record_exists_points_at_that_record(tmp_path: Path) -> None:
    fixture = _source(
        tmp_path,
        [
            (1830, _TIME, "REGS", "Example code", "", 4, 1, 2),
            (1831, _TIME, "11", "Example Centre", "", 8, 1, 2),
        ],
    )

    result, rows, _, _ = _run_stage(tmp_path, fixture)

    assert result.status is RunStatus.SUCCEEDED
    entities = {key: (row["entity_type"], row["entity_id"]) for key, row in rows.items()}
    # A text key stays text and an integer key becomes an integer, as in the stage that
    # made the v2 record.
    assert entities["legacy-admin-log:1830"] == (
        "legacy_configuration_code",
        _target("configmgmt_codes", "REGS"),
    )
    assert entities["legacy-admin-log:1831"] == ("centre", _target("configmgmt_centre", 11))


def test_object_with_no_v2_record_keeps_v1_values(tmp_path: Path) -> None:
    fixture = _source(
        tmp_path,
        [
            (1835, _TIME, "7QXRT2", "Example family", "", 3, 1, 2),
            (1836, _TIME, "ZZ_TEST", "Example code", "", 4, 1, 2),
            (1837, _TIME, "12345", "Example Centre", "", 8, 1, 2),
        ],
    )

    result, rows, _, _ = _run_stage(tmp_path, fixture)

    assert result.status is RunStatus.SUCCEEDED
    entities = {key: (row["entity_type"], row["entity_id"]) for key, row in rows.items()}
    assert entities["legacy-admin-log:1835"] == ("sangat.family", "7QXRT2")
    assert entities["legacy-admin-log:1836"] == ("configmgmt.codes", "ZZ_TEST")
    assert entities["legacy-admin-log:1837"] == ("configmgmt.centre", "12345")


def test_object_id_that_does_not_fit_the_v1_key_type_keeps_v1_values(tmp_path: Path) -> None:
    fixture = _source(tmp_path, [(1840, _TIME, "None", "Attendance", "", 5, 1, 2)])

    result, rows, _, _ = _run_stage(tmp_path, fixture)

    assert result.status is RunStatus.SUCCEEDED
    row = rows["legacy-admin-log:1840"]
    assert (row["entity_type"], row["entity_id"]) == ("attandancemgmt.attendance", "None")


def test_rows_that_cannot_be_imported_unchanged_are_quarantined(tmp_path: Path) -> None:
    bad_rows = {
        1850: ((_TIME, "100", "Synthetic person", "", None, 1, 2), "content_type_id is empty"),
        1851: ((_TIME, None, "Synthetic person", "", 2, 1, 2), "object_id is empty"),
        1852: ((_TIME, "100", "Synthetic person", "", 2, 1, 0), "action_flag 0"),
        1853: ((_TIME, "100", "Synthetic person", "", 2, 1, 4), "action_flag 4"),
        1854: ((_TIME, "100", "Synthetic person", "", 99, 1, 2), "content type 99"),
        1855: ((_TIME, "x" * 37, "Synthetic user", "", 1, 1, 2), "entity_id needs 37"),
        1856: ((_TIME, "100", "r" * 501, "", 2, 1, 2), "reason needs 501"),
        1857: ((_TIME, "1", "Synthetic row", "", 7, 1, 2), "entity_type needs 47"),
        1858: (("not a time", "100", "Synthetic person", "", 2, 1, 2), "action_time"),
    }
    good = (1859, _TIME, "100", "Synthetic person", "", 2, 1, 2)
    fixture = _source(tmp_path, [*((key, *row) for key, (row, _) in bad_rows.items()), good])

    result, rows, records, issues = _run_stage(tmp_path, fixture)

    assert result.status is RunStatus.BLOCKED
    assert result.processed == 2
    assert set(rows) == {"legacy-admin-log:1700", "legacy-admin-log:1859"}
    quarantined = {r["source_primary_key"] for r in records if r["disposition"] == "QUARANTINED"}
    assert quarantined == set(bad_rows)
    assert all(r["target_ref"] is None for r in records if r["disposition"] == "QUARANTINED")
    assert {issue.kind for issue in issues} == {"ADMIN_LOG_MAPPING_INVALID"}
    for issue in issues:
        assert bad_rows[issue.source.source_primary_key][1] in issue.summary, issue.summary
    assert len(issues) == len(bad_rows)
    assert set(result.issue_ids) == {issue.issue_id for issue in issues}


def test_same_v1_row_gives_the_same_audit_row_on_a_fresh_run(tmp_path: Path) -> None:
    fixture = _source(tmp_path, [(1860, _TIME, "200", "Example family", "", 3, 1, 1)])

    first = _run_stage(tmp_path, fixture, "first")
    second = _run_stage(tmp_path, fixture, "second")

    assert first[1] == second[1]
    assert first[1]["legacy-admin-log:1860"]["id"] == _target("django_admin_log", 1860)
    assert first[2] == second[2]


def test_admin_log_rows_are_expected_without_an_archive(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with fixture.connect() as source:
        refs = [
            ref
            for ref in _stage_sources(source, SourceConfig())
            if ref.source_table == "django_admin_log"
        ]
    assert [ref.source_primary_key for ref in refs] == [1700]


def test_field_contract_migrates_every_admin_log_column() -> None:
    fields = MappingBundle.load().fields["django_admin_log"]
    assert {name: (field.action, field.target_column) for name, field in fields.items()} == {
        "id": ("migrate", "id"),
        "action_time": ("migrate", "created_at"),
        "object_id": ("migrate", "entity_id"),
        "object_repr": ("migrate", "reason"),
        "change_message": ("migrate", "new_value"),
        "content_type_id": ("migrate", "entity_type"),
        "user_id": ("migrate", "created_by"),
        "action_flag": ("migrate", "action"),
    }
    assert STAGE_ORDER.index("attendance") < STAGE_ORDER.index("admin_log")
    assert STAGE_ORDER.index("admin_log") < STAGE_ORDER.index("archive")


def _rows(path: Path, query: str, *args: object) -> list[tuple[object, ...]]:
    with closing(sqlite3.connect(path)) as connection:
        return [tuple(row) for row in connection.execute(query, args).fetchall()]


def _migrate_with_archive(tmp_path: Path, fixture: LegacyDatabaseFixture) -> tuple[Any, Path]:
    password = tmp_path / "passphrase"
    password.write_bytes(b"test-passphrase")
    password.chmod(stat.S_IRUSR | stat.S_IWUSR)
    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
        archive_destination=tmp_path / "retired.zip",
        passphrase_file=password,
        publish=False,
    )
    return result, password


def test_runner_imports_admin_log_with_migrate_disposition(tmp_path: Path) -> None:
    fixture = _source(tmp_path, [(1870, _TIME, "200", "Example family", "", 3, 1, 2)])

    result, password = _migrate_with_archive(tmp_path, fixture)

    names = [stage.stage for stage in result.stages]
    assert result.status is not RunStatus.FAILED, [stage.error for stage in result.stages]
    assert names.index("attendance") < names.index("admin_log") < names.index("archive")
    stage = result.stages[names.index("admin_log")]
    assert (stage.status, stage.processed, stage.issue_ids) == (RunStatus.SUCCEEDED, 2, ())
    run_root = result.target_db.parent.parent
    ledger = [json.loads(line) for line in (run_root / "ledger.jsonl").read_text().splitlines()]
    admin = [record for record in ledger if record["source_table"] == "django_admin_log"]
    assert sorted(
        (r["source_primary_key"], r["disposition"], r["target_ref"], r["archive_ref"])
        for r in admin
    ) == [
        (1700, "MIGRATE", _target("django_admin_log", 1700), None),
        (1870, "MIGRATE", _target("django_admin_log", 1870), None),
    ]
    summary = reconcile_ledgers(admin)
    assert (summary["archive_references_missing"], summary["quarantined_count"]) == ([], 0)
    assert summary["publishable"] is True
    assert (run_root / "disposition.json").is_file()
    manifest = verify_archive(
        run_root / "retired-archive.zip", password, extract_to=tmp_path / "extract"
    )
    assert "django_admin_log" not in manifest["counts"]
    assert "django_admin_log" not in (tmp_path / "extract" / "retired_history.jsonl").read_text()


def test_runner_points_rows_only_at_v2_records_that_exist(tmp_path: Path) -> None:
    fixture = _source(
        tmp_path,
        [
            (1880, _TIME, "200", "Example family", "", 3, 1, 2),
            (1881, _TIME, "1", "Example address", "", 9, 1, 2),
            (1882, _TIME, "1000", "Example card", "", 10, 1, 2),
        ],
    )

    result, _ = _migrate_with_archive(tmp_path, fixture)

    # The v1 family key "200" is text, so the importer made the family under the text key.
    family_id = _target("sangat_family", "200")
    assert family_id != _target("sangat_family", 200)
    assert _rows(result.target_db, "SELECT id FROM family WHERE id = ?", family_id) == [
        (family_id,)
    ]
    entities = _rows(
        result.target_db,
        "SELECT correlation_id, entity_type, entity_id FROM audit_log "
        "WHERE source = 'MIGRATION' ORDER BY correlation_id",
    )
    # The v1 address and card rows reached v2 under other keys, so their IDs are not used.
    assert entities == [
        ("legacy-admin-log:1700", "sots.user", "100"),
        ("legacy-admin-log:1880", "family", family_id),
        ("legacy-admin-log:1881", "configmgmt.address", "1"),
        ("legacy-admin-log:1882", "sevamgmt.sevadar_idcard", "1000"),
    ]
    db_url = f"sqlite:///{result.target_db}"
    # The app's own connection set-up, so the history query runs as it does in the app.
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as db:
            total, found = query_audit_rows(
                db,
                filters=AuditQueryFilters(entity_type="family", entity_id=family_id),
                scoped=None,
                limit=10,
            )
            shown = row_to_plain(found[0], zone=ZoneInfo("UTC"))
    finally:
        engine.dispose()
    assert total == 1
    assert (shown.action, shown.source, shown.reason) == (
        "v1.change",
        "MIGRATION",
        "Example family",
    )
    assert as_utc(shown.created_at) == _INSTANT
