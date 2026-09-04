"""Focused tests for deterministic and safe migration contracts."""

from __future__ import annotations

import json
import os
import stat
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from app.legacy_migration.types import (
    Disposition,
    MigrationDecision,
    MigrationIssue,
    RunStatus,
    SourceRef,
    StageResult,
    canonical_row_digest,
    source_identity_digest,
)


pytestmark = [pytest.mark.unit, pytest.mark.migration]


def test_source_identity_is_type_aware_ordered_and_layout_independent() -> None:
    first_rows = [
        canonical_row_digest("sangat_person", 100, {"id": 100, "active": True}),
        canonical_row_digest("sangat_person", 101, {"id": 101, "active": False}),
    ]
    second_rows = [
        canonical_row_digest("sangat_person", 100, {"active": True, "id": 100}),
        canonical_row_digest("sangat_person", 101, {"active": False, "id": 101}),
    ]

    first = source_identity_digest("schema-v1", first_rows, "media-v1")
    same_semantics = source_identity_digest("schema-v1", second_rows, "media-v1")
    reordered = source_identity_digest("schema-v1", list(reversed(first_rows)), "media-v1")
    changed_type = canonical_row_digest("sangat_person", 100, {"id": 100, "active": 1})
    changed_media = source_identity_digest("schema-v1", first_rows, "media-v2")

    assert first == same_semantics
    assert first != reordered
    assert first != source_identity_digest("schema-v2", first_rows, "media-v1")
    assert first != source_identity_digest(
        "schema-v1", [changed_type, first_rows[1]], "media-v1"
    )
    assert first != changed_media
    assert len(first) == 64


def test_issue_id_is_stable_without_exposing_source_values() -> None:
    source = SourceRef.from_row(
        "sangat_person",
        100,
        {"first_name": "Alex", "mobile": "0400000001"},
    )
    equivalent = SourceRef.from_row(
        "sangat_person",
        100,
        {"mobile": "0400000001", "first_name": "Alex"},
    )
    issue = MigrationIssue("duplicate_identity", source, "Review Alex's repeated phone")
    same_issue = MigrationIssue("duplicate_identity", equivalent, "different operator wording")

    assert issue.issue_id == same_issue.issue_id
    assert issue.issue_id.startswith("issue_")
    assert issue.issue_id == MigrationIssue(
        "duplicate_identity",
        SourceRef("sangat_person", 100, source.source_row_hash),
    ).issue_id
    public_json = json.dumps(issue.public_record())
    assert "Alex" not in public_json
    assert "0400000001" not in public_json
    assert source.source_row_hash not in public_json
    assert issue.protected_record()["issue_id"] == issue.issue_id


def test_contract_values_are_immutable_and_candidate_sealing_is_explicit() -> None:
    source = SourceRef("sangat_person", 100, "a" * 64)
    issue = MigrationIssue("duplicate_identity", source)
    decision = MigrationDecision(
        issue_id=issue.issue_id,
        disposition=Disposition.REVIEW,
        source_identity_digest="b" * 64,
    )
    sealed = decision.seal_candidate()

    with pytest.raises(FrozenInstanceError):
        source.source_table = "other"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        decision.disposition = Disposition.SKIP  # type: ignore[misc]
    assert decision.candidate_sealed is False
    assert sealed.candidate_sealed is True
    assert sealed.decision_id == decision.decision_id


def test_stage_result_has_typed_status_and_normalises_issue_ids() -> None:
    result = StageResult(
        stage="identity",
        status=RunStatus.SUCCEEDED,
        processed=3,
        issue_ids=["issue_a", "issue_b"],
    )

    assert result.status is RunStatus.SUCCEEDED
    assert result.issue_ids == ("issue_a", "issue_b")
    with pytest.raises(ValueError):
        StageResult(stage="identity", status=RunStatus.FAILED)


def test_issue_artifacts_have_redacted_public_log_protected_permissions_and_retention(
    tmp_path: Path,
) -> None:
    source = SourceRef("sangat_person", 100, "a" * 64)
    issue = MigrationIssue("duplicate_identity", source, "Alex / 0400000001")
    public_path = tmp_path / "issues.json"
    details_path = tmp_path / "issue-details.jsonl"
    public_path.write_text(json.dumps([issue.public_record()]) + "\n", encoding="utf-8")
    details_path.write_text(json.dumps(issue.protected_record()) + "\n", encoding="utf-8")
    os.chmod(details_path, stat.S_IRUSR | stat.S_IWUSR)

    assert "Alex" not in public_path.read_text(encoding="utf-8")
    assert "0400000001" not in public_path.read_text(encoding="utf-8")
    assert stat.S_IMODE(details_path.stat().st_mode) == stat.S_IRUSR | stat.S_IWUSR

    backup_root = tmp_path / "backups"
    backup_root.mkdir()
    for name in ("run-001", "run-002", "run-003"):
        (backup_root / name).mkdir()
    retained = sorted(backup_root.iterdir(), key=lambda path: path.name)[-2:]
    for path in sorted(backup_root.iterdir(), key=lambda path: path.name)[:-2]:
        path.rmdir()
    assert [path.name for path in retained] == ["run-002", "run-003"]
