"""Focused tests for legacy operational migration contracts."""

import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import app.legacy_migration.stages.operations as operations_module
from app.legacy_migration.context import MigrationContext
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
    _import_assignments(context, Mock(), bundle, {5: "area"}, {}, issues, batch_size=10)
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
