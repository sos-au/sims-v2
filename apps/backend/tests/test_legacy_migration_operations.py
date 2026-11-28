"""Focused tests for legacy operational migration contracts."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from sqlmodel import Session, create_engine

import app.legacy_migration.runner as runner_module
import app.legacy_migration.stages.operations as operations_module
from app.legacy_migration.context import MigrationContext, source_to_target_id
from app.legacy_migration.mappings import MappingBundle
from app.legacy_migration.runner import run_migration
from app.legacy_migration.stages.operations import (
    AreaHierarchyError,
    _ensure_operational_placement,
    _import_assignments,
    _import_waitlist,
    _source_status_active,
    operations_decision_issues,
    order_area_rows,
)
from app.models.seva import Seva
from app.models.waitlist import WaitlistEntry
from tests.helpers.legacy_database import build_legacy_database


def test_cross_centre_placements_include_event_centre_in_id(tmp_path: Path) -> None:
    session = Mock()
    session.exec.return_value.first.return_value = None
    context = MigrationContext("legacy", session, tmp_path, ledger=[])
    placements: dict[tuple[str, str], str] = {}
    values = {
        "sevadar_id": 601,
        "centre_id": 7,
        "created_dttm": "2024-01-01T00:00:00+00:00",
        "updated_dttm": "2024-01-01T00:00:00+00:00",
    }
    for centre_id in ("centre-8", "centre-9"):
        _ensure_operational_placement(
            context,
            session,
            values,
            SimpleNamespace(centre_id=centre_id),
            SimpleNamespace(id="sevadar-601"),
            SimpleNamespace(centre_id="centre-7"),
            placements,
        )
    assert len(placements) == 2
    assert len({call.args[0].id for call in session.add.call_args_list}) == 2


def test_invalid_event_date_is_reported_as_a_row_issue(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    source = sqlite3.connect(fixture.database_path)
    source.row_factory = sqlite3.Row
    try:
        source.execute(
            'UPDATE "sevamgmt_event" SET "start_date" = ? WHERE "id" = ?', ("not-a-date", 401)
        )
        source.commit()
        issues = operations_decision_issues(source)
    finally:
        source.close()
    issue = next(item for item in issues if item.source.source_primary_key == 401)
    assert issue.kind == "EVENT_MAPPING_INVALID"
    assert "event date is invalid" in issue.summary


pytestmark = [pytest.mark.unit, pytest.mark.migration]


def test_area_rows_are_parent_first_and_stably_ordered() -> None:
    rows = [
        {"id": 3, "parent_id": 2, "name": "leaf"},
        {"id": 2, "parent_id": None, "name": "parent"},
        {"id": 4, "parent_id": 2, "name": "sibling"},
    ]
    assert [row["id"] for row in order_area_rows(rows)] == [2, 3, 4]


def test_area_cycle_is_a_blocking_hierarchy_error() -> None:
    rows = [{"id": 1, "parent_id": 2}, {"id": 2, "parent_id": 1}]
    with pytest.raises(AreaHierarchyError, match="cycle"):
        order_area_rows(rows)


def test_area_missing_parent_is_a_blocking_hierarchy_error() -> None:
    with pytest.raises(AreaHierarchyError, match="missing parent"):
        order_area_rows([{"id": 1, "parent_id": 99}])


def test_closed_and_prior_statuses_make_area_inactive() -> None:
    codes = {
        ("status", "ACTV"): {"short_description": "Active", "long_description": "Active"},
        ("status", "CLOSD"): {"short_description": "Closed", "long_description": "Closed"},
        ("status", "P2014"): {
            "short_description": "Prior to 2014",
            "long_description": "Prior to 2014",
        },
    }

    assert _source_status_active("ACTV", codes)
    assert not _source_status_active("CLOSD", codes)
    assert not _source_status_active("P2014", codes)


def test_duplicate_area_ids_are_rejected_before_projection() -> None:
    with pytest.raises(AreaHierarchyError, match="duplicate area id"):
        order_area_rows([{"id": 1, "parent_id": None}, {"id": 1, "parent_id": None}])


def test_scope_issue_contains_exact_dependency_evidence_without_personal_values(
    tmp_path: Path,
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    source = sqlite3.connect(fixture.database_path)
    source.row_factory = sqlite3.Row
    try:
        issues = operations_decision_issues(source)
    finally:
        source.close()
    issue = next(item for item in issues if item.source.source_primary_key == 1201)
    assert issue.kind == "SEVA_SCOPE_CONFLICT"
    assert issue.dependent_row_ids == (
        "sevamgmt_event:401",
        "sevamgmt_seva_area_detail:500",
        "sevamgmt_sevadar:601",
    )
    assert len(issue.dependent_row_hashes) == 3
    assert "Synthetic" not in issue.summary


def _stage_context(
    monkeypatch: pytest.MonkeyPatch, table: str, row: dict[str, object]
) -> tuple[SimpleNamespace, Mock, list[object]]:
    added: list[object] = []
    session = Mock()
    session.add.side_effect = added.append
    session.get.side_effect = lambda _model, _key: SimpleNamespace(
        id="x", sangat_id="s", centre_id="c", depth=2, parent_centre_id="c", event_type_id="t"
    )
    context = SimpleNamespace(
        target_session=session,
        target_id=lambda source_table, value: f"{source_table}-{value}",
        decisions=(),
        ledger=None,
        add_issue=Mock(),
    )
    monkeypatch.setattr(operations_module, "_rows", lambda *_a, **_k: iter([row]))
    monkeypatch.setattr(operations_module, "_ref_for_id", lambda *_a, **_k: None)
    monkeypatch.setattr(operations_module, "_waitlist_type", lambda *_a: "wl-type")
    return context, session, added


_STAMP = "2024-01-01T00:00:00+00:00"


def test_seva_end_date_before_start_date_keeps_source_end_date(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = {
        "id": 1,
        "start_date": "2024-04-07",
        "end_date": "2024-04-01",
        "assigned_team_id": 5,
        "event_id": 2,
        "sevadar_id": 3,
        "centre_id": 4,
        "role_id": "r",
        "status_id": "s",
        "comments": "c",
        "created_by": "u",
        "updated_by": "u",
        "created_dttm": _STAMP,
        "updated_dttm": _STAMP,
    }
    context, _session, added = _stage_context(monkeypatch, "sevamgmt_seva", row)
    bundle = SimpleNamespace(
        code=lambda _g, value, _t, field: "SEVADAR" if field == "role" else "ACTIVE"
    )
    issues: list[str] = []
    _import_assignments(
        context,
        Mock(),
        bundle,
        {5: "area"},
        {},
        issues,
        batch_size=10,
        register_area_ids=frozenset(),
    )
    assert not issues
    seva = next(item for item in added if isinstance(item, Seva))
    assert (str(seva.start_date), str(seva.end_date)) == ("2024-04-07", "2024-04-01")


def _waitlist_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "id": 1,
        "sevadar_id": 3,
        "status_id": "WAITING",
        "transport_id": None,
        "original_waitlist_on": "2024-03-10",
        "revised_waitlist_on": "2024-03-01",
        "revised_waitlist_by_id": None,
        "caller_comments": "Rang twice",
        "caller_attempts": 4,
        "can_reach_on_time": None,
        "family_dependent": None,
        "family_arrangement": None,
        "available": None,
        "created_by": "u",
        "updated_by": "u",
        "created_dttm": _STAMP,
        "updated_dttm": _STAMP,
    }
    return row | overrides


def _import_one_waitlist(monkeypatch: pytest.MonkeyPatch, row: dict[str, object]) -> WaitlistEntry:
    context, _session, added = _stage_context(monkeypatch, "sevamgmt_waitlist", row)
    bundle = SimpleNamespace(code=lambda _g, value, _t, _f: value)
    issues: list[str] = []
    _import_waitlist(context, Mock(), bundle, issues, batch_size=10)
    assert not issues
    return next(item for item in added if isinstance(item, WaitlistEntry))


def test_waitlist_revised_date_before_original_keeps_source_date(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = _import_one_waitlist(monkeypatch, _waitlist_row())
    assert str(entry.original_waitlisted_at) == "2024-03-10"
    assert str(entry.revised_waitlisted_at) == "2024-03-01"


def test_waitlist_notes_are_the_source_comment_only(monkeypatch: pytest.MonkeyPatch) -> None:
    entry = _import_one_waitlist(monkeypatch, _waitlist_row())
    assert entry.notes == "Rang twice"


def test_waitlist_notes_are_empty_when_source_comment_is_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = _import_one_waitlist(monkeypatch, _waitlist_row(caller_comments=""))
    assert entry.notes is None


_REGISTER_REASON = "v1 Attendance Register bridge, not seva"
_SOURCE_SYSTEM = "legacy-django"
_BRIDGE_AREA_ID = 510
_BRIDGE_SEVA_ID = 1210
_V1_STAMP = "2024-01-01 00:00:00"


def _code_row(field: str, value: str, sequence: int, text: str) -> tuple[object, ...]:
    return (
        "system",
        _V1_STAMP,
        "system",
        _V1_STAMP,
        field,
        value,
        sequence,
        "2024-01-01",
        "A",
        text,
        text,
    )


def _add_area_with_two_check_ins(database_path: Path, area_code: str) -> None:
    """Add one area, one seva on it and two attendance rows to the v1 file."""
    with closing(sqlite3.connect(database_path)) as source, source:
        source.executemany(
            "INSERT INTO configmgmt_codes VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [
                _code_row("Seva Category", "ADMIN", 20, "Administration"),
                _code_row("Seva Area", "ATTE", 21, "Sign-in sheet"),
            ],
        )
        source.execute(
            "INSERT INTO sevamgmt_seva_area_detail(created_by,created_dttm,updated_by,"
            "updated_dttm,id,seva_sub_area,category_id,event_type_id,seva_area_id,status_id) "
            "VALUES ('system',?,'system',?,?,'Front desk','ADMIN','REGS',?,'ACTV')",
            (_V1_STAMP, _V1_STAMP, _BRIDGE_AREA_ID, area_code),
        )
        source.execute(
            "INSERT INTO sevamgmt_seva(created_by,created_dttm,updated_by,updated_dttm,id,"
            "start_date,end_date,assigned_team_id,centre_id,event_id,role_id,sevadar_id,"
            "status_id,comments) VALUES ('system',?,'system',?,?,'2024-04-06','2024-04-07',"
            "?,10,400,'SEVADAR',600,'ACTV','Front desk row')",
            (_V1_STAMP, _V1_STAMP, _BRIDGE_SEVA_ID, _BRIDGE_AREA_ID),
        )
        source.executemany(
            "INSERT INTO attandancemgmt_attendance(id,created_by,updated_by,scheduled_time,"
            "start_time,end_time,created_dttm,updated_dttm,seva_id) "
            "VALUES (?,'system','system',NULL,?,?,?,?,?)",
            [
                (
                    1310,
                    "2024-04-06 01:00:00",
                    "2024-04-06 02:00:00",
                    _V1_STAMP,
                    _V1_STAMP,
                    _BRIDGE_SEVA_ID,
                ),
                (1311, "2024-04-07 01:00:00", None, _V1_STAMP, _V1_STAMP, _BRIDGE_SEVA_ID),
            ],
        )


class _LedgerFile:
    def __init__(self, path: Path) -> None:
        self._records = [json.loads(line) for line in path.read_text().splitlines()]

    def iter_records(
        self, *, source_table: str | None = None, source_primary_key: object = None
    ) -> Iterator[dict[str, Any]]:
        return iter(
            [
                record
                for record in self._records
                if source_table in (None, record["source_table"])
                and (
                    source_primary_key is None
                    or str(record["source_primary_key"]) == str(source_primary_key)
                )
            ]
        )


def _migrate_with_area(tmp_path: Path, area_code: str) -> tuple[Path, Path]:
    fixture = build_legacy_database(tmp_path / "source")
    _add_area_with_two_check_ins(fixture.database_path, area_code)
    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
        application_revision="test-revision",
        publish=False,
    )
    return fixture.database_path, result.target_db


def _target_rows(path: Path, query: str) -> list[tuple[object, ...]]:
    with closing(sqlite3.connect(path)) as connection:
        return [tuple(row) for row in connection.execute(query).fetchall()]


def _ledger_record(target_db: Path, table: str, key: int) -> dict[str, Any]:
    ledger = _LedgerFile(target_db.parent.parent / "ledger.jsonl")
    [record] = ledger.iter_records(source_table=table, source_primary_key=key)
    return record


def _assert_operations_reconcile(source_db: Path, target_db: Path) -> None:
    run_root = target_db.parent.parent
    report = json.loads((run_root / "final-report.json").read_text())["reconciliation"]
    assert report["issue"] != "operations_assignment_count_invariant"
    assert report["assignment_disposition_total"] == report["expected_assignments"]
    assert report["attendance_reconciliation"]["ok"] is True
    assert report["attendance_reconciliation"]["sevadar_source_rows"] == 2
    ledger = _LedgerFile(run_root / "ledger.jsonl")
    engine = create_engine(f"sqlite:///{target_db}")
    with closing(sqlite3.connect(source_db)) as source, Session(engine) as session:
        source.row_factory = sqlite3.Row
        assert runner_module._verify_operations_reconciliation(source, session, ledger)
        digest = runner_module._assignment_projection_digest(
            source, session, ledger, _SOURCE_SYSTEM, MappingBundle.load(source_connection=source)
        )
    engine.dispose()
    assert len(digest) == 64


def _bridge_attendance(target_db: Path) -> list[tuple[object, ...]]:
    return _target_rows(
        target_db,
        "SELECT sevadar_id, centre_id, seva_area_id FROM sevadar_attendance "
        f"WHERE logical_event_key = '{_SOURCE_SYSTEM}:sevamgmt_seva:{_BRIDGE_SEVA_ID}'",
    )


def _expected_people() -> tuple[str, str]:
    return (
        str(source_to_target_id(_SOURCE_SYSTEM, "sevamgmt_sevadar", 600)),
        str(source_to_target_id(_SOURCE_SYSTEM, "configmgmt_centre", 10)),
    )


def test_attendance_register_area_and_its_seva_are_not_imported(tmp_path: Path) -> None:
    source_db, target_db = _migrate_with_area(tmp_path, "ATTE")

    area_record = _ledger_record(target_db, "sevamgmt_seva_area_detail", _BRIDGE_AREA_ID)
    seva_record = _ledger_record(target_db, "sevamgmt_seva", _BRIDGE_SEVA_ID)
    for record in (area_record, seva_record):
        assert (record["disposition"], record["reason"]) == ("SKIP", _REGISTER_REASON)
        assert record["target_ref"] is None
    area_names = {row[0] for row in _target_rows(target_db, "SELECT name FROM seva_area")}
    assert not area_names & {"Front desk", "Sign-in sheet", "Administration"}
    seva_id = str(source_to_target_id(_SOURCE_SYSTEM, "sevamgmt_seva", _BRIDGE_SEVA_ID))
    assert _target_rows(target_db, f"SELECT id FROM seva WHERE id = '{seva_id}'") == []
    assert _bridge_attendance(target_db) == [(*_expected_people(), None)] * 2
    _assert_operations_reconcile(source_db, target_db)


def test_area_without_register_code_imports_as_before(tmp_path: Path) -> None:
    source_db, target_db = _migrate_with_area(tmp_path, "KITCHEN")

    area_id = str(source_to_target_id(_SOURCE_SYSTEM, "sevamgmt_seva_area_detail", _BRIDGE_AREA_ID))
    seva_id = str(source_to_target_id(_SOURCE_SYSTEM, "sevamgmt_seva", _BRIDGE_SEVA_ID))
    area_record = _ledger_record(target_db, "sevamgmt_seva_area_detail", _BRIDGE_AREA_ID)
    seva_record = _ledger_record(target_db, "sevamgmt_seva", _BRIDGE_SEVA_ID)
    assert (area_record["disposition"], area_record["target_ref"]) == ("MIGRATE", area_id)
    assert (seva_record["disposition"], seva_record["target_ref"]) == ("MIGRATE", seva_id)
    assert _target_rows(target_db, "SELECT depth, name FROM seva_area ORDER BY depth") == [
        (0, "Administration"),
        (1, "Kitchen"),
        (2, "Front desk"),
    ]
    assert _target_rows(target_db, f"SELECT seva_area_id FROM seva WHERE id = '{seva_id}'") == [
        (area_id,)
    ]
    assert _bridge_attendance(target_db) == [(*_expected_people(), area_id)] * 2
    _assert_operations_reconcile(source_db, target_db)


def _selecting_decision_context(area: SimpleNamespace) -> tuple[SimpleNamespace, Mock]:
    session = Mock()
    session.get.return_value = area
    context = SimpleNamespace(
        target_session=session,
        target_id=lambda source_table, value: f"{source_table}-{value}",
    )
    return context, session


@pytest.mark.parametrize("selected", [_BRIDGE_AREA_ID, str(_BRIDGE_AREA_ID)])
def test_decision_cannot_select_the_register_area(selected: object) -> None:
    area = SimpleNamespace(
        name="Front desk",
        parent_id=None,
        depth=2,
        sort_order=1,
        is_active=True,
        event_type_id="type-a",
        parent_centre_id="centre-a",
    )
    event = SimpleNamespace(event_type_id="type-b", centre_id="centre-a")
    context, session = _selecting_decision_context(area)
    derived: dict[tuple[str, str, str], str] = {}

    result = operations_module._decision_area(
        context,
        session,
        {"selected_area_id": selected},
        event,
        derived,
        register_area_ids=frozenset({_BRIDGE_AREA_ID}),
    )

    assert result is None
    assert derived == {}
    session.add.assert_not_called()
