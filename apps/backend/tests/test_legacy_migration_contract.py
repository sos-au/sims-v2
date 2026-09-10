"""Focused tests for deterministic and safe migration contracts."""

from __future__ import annotations

import json
import stat
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from app.legacy_migration.types import (
    DecisionDisposition,
    MigrationDecision,
    MigrationIssue,
    RunStatus,
    SourceRef,
    StageResult,
    canonical_media_manifest_digest,
    canonical_row_digest,
    retain_backups,
    source_identity_digest,
    write_issue_artifacts,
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
    assert first == source_identity_digest("schema-v1", second_rows, "media-v1")
    assert first != source_identity_digest("schema-v1", list(reversed(first_rows)), "media-v1")
    assert first != source_identity_digest("schema-v2", first_rows, "media-v1")
    changed_type = canonical_row_digest("sangat_person", 100, {"id": 100, "active": 1})
    assert first != source_identity_digest("schema-v1", [changed_type, first_rows[1]], "media-v1")
    assert first != source_identity_digest("schema-v1", first_rows, "media-v2")
    assert len(first) == 64


def test_media_manifest_digest_is_order_independent() -> None:
    entries = [("photos/a.bin", "a" * 64, 1), ("photos/b.bin", "b" * 64, 2)]
    assert canonical_media_manifest_digest(entries) == canonical_media_manifest_digest(
        list(reversed(entries))
    )


def test_issue_id_is_stable_and_source_reference_is_safe_to_publish() -> None:
    source = SourceRef.from_row(
        "sangat_person", 100, {"first_name": "Alex", "mobile": "0400000001"}
    )
    equivalent = SourceRef.from_row(
        "sangat_person", 100, {"mobile": "0400000001", "first_name": "Alex"}
    )
    issue = MigrationIssue("duplicate_identity", source, "Review Alex's repeated phone")
    same_issue = MigrationIssue("duplicate_identity", equivalent, "different operator wording")
    public = issue.public_record()
    public_json = json.dumps(public)
    assert issue.issue_id == same_issue.issue_id
    assert issue.issue_id.startswith("issue_")
    assert public["source_table"] == "sangat_person"
    assert public["source_primary_key"] == 100
    assert public["source_row_hash"] == source.source_row_hash
    assert "Alex" not in public_json and "0400000001" not in public_json
    assert issue.protected_record()["summary"] == "Review Alex's repeated phone"
    with pytest.raises(ValueError):
        SourceRef("sangat_person", 100, "not-a-hash")
    session_key = "synthetic-session-secret"
    session_issue = MigrationIssue(
        "session", SourceRef("django_session", session_key, "a" * 64), "session details"
    )
    public_session = session_issue.public_record()
    protected_session = session_issue.protected_record()
    assert session_key not in json.dumps(public_session)
    assert public_session["source_primary_key"] != session_key
    assert protected_session["source_primary_key"] == session_key


def test_contract_values_are_immutable_and_candidate_sealing_is_explicit() -> None:
    source = SourceRef("sangat_person", 100, "a" * 64)
    issue = MigrationIssue("duplicate_identity", source)
    decision = MigrationDecision(issue.issue_id, DecisionDisposition.REVIEW, "b" * 64)
    sealed = decision.seal_candidate()
    with pytest.raises(FrozenInstanceError):
        source.source_table = "other"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        decision.disposition = DecisionDisposition.SKIP  # type: ignore[misc]
    assert not decision.candidate_sealed and sealed.candidate_sealed
    assert sealed.decision_id == decision.decision_id


def test_changed_source_identity_changes_decision_identity() -> None:
    issue_id = MigrationIssue("unknown_code", SourceRef("configmgmt_codes", 2, "a" * 64)).issue_id
    first = MigrationDecision(issue_id, DecisionDisposition.REVIEW, "b" * 64)
    changed = MigrationDecision(issue_id, DecisionDisposition.REVIEW, "c" * 64)
    assert first.decision_id != changed.decision_id
    with pytest.raises(ValueError, match="source_identity_digest"):
        MigrationDecision(issue_id, DecisionDisposition.REVIEW, "invalid")


def test_stage_result_has_typed_status_and_normalises_issue_ids() -> None:
    result = StageResult("identity", RunStatus.SUCCEEDED, 3, ["issue_a", "issue_b"])
    assert result.status is RunStatus.SUCCEEDED and result.issue_ids == ("issue_a", "issue_b")
    with pytest.raises(ValueError):
        StageResult("identity", RunStatus.FAILED)


def test_production_artifact_writer_redacts_and_protects_details(tmp_path: Path) -> None:
    issue = MigrationIssue(
        "duplicate_identity", SourceRef("sangat_person", 100, "a" * 64), "Alex / 0400000001"
    )
    public_path, details_path = write_issue_artifacts(tmp_path / "evidence", [issue])
    public_text = public_path.read_text(encoding="utf-8")
    assert "Alex" not in public_text and "0400000001" not in public_text
    assert stat.S_IMODE(details_path.stat().st_mode) == 0o600
    assert json.loads(details_path.read_text(encoding="utf-8"))["summary"] == "Alex / 0400000001"


def test_artifact_writer_rejects_duplicate_issue_ids(tmp_path: Path) -> None:
    source = SourceRef("django_session", "session-key", "a" * 64)
    issues = [
        MigrationIssue("session", source, "first"),
        MigrationIssue("session", source, "second"),
    ]
    with pytest.raises(ValueError, match="duplicate migration issue IDs"):
        write_issue_artifacts(tmp_path / "evidence", issues)
    assert not (tmp_path / "evidence" / "issues.json").exists()
    assert not (tmp_path / "evidence" / "issue-details.jsonl").exists()


def test_backup_retention_rejects_duplicate_sequences(tmp_path: Path) -> None:
    backup_root = tmp_path / "backups"
    backup_root.mkdir()
    (backup_root / "run-1").mkdir()
    (backup_root / "run-001").mkdir()
    with pytest.raises(ValueError, match="duplicate backup sequence"):
        retain_backups(backup_root, keep=1)
    assert (backup_root / "run-1").exists() and (backup_root / "run-001").exists()


def test_production_backup_retention_keeps_newest_directories(tmp_path: Path) -> None:
    backup_root = tmp_path / "backups"
    backup_root.mkdir()
    for name in ("run-001", "run-002", "run-003"):
        (backup_root / name).mkdir()
    (backup_root / "operator-notes").mkdir()
    retained = retain_backups(backup_root, keep=2)
    assert [path.name for path in retained] == ["run-002", "run-003"]
    assert not (backup_root / "run-001").exists()
    assert (backup_root / "operator-notes").exists()
    with pytest.raises(ValueError):
        retain_backups(tmp_path, keep=1)
