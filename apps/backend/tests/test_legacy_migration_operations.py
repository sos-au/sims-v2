"""Focused tests for legacy operational migration contracts."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.legacy_migration.stages.operations import (
    AreaHierarchyError,
    operations_decision_issues,
    order_area_rows,
)
from tests.helpers.legacy_database import build_legacy_database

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
    assert issue.dependent_row_ids == (401, 500, 601)
    assert len(issue.dependent_row_hashes) == 3
    assert "Synthetic" not in issue.summary
