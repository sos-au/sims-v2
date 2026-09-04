"""Immutable values and safe evidence writers for legacy migration."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from uuid import UUID


def _typed_value(value: object) -> object:
    if value is None:
        return ["null", None]
    if isinstance(value, bool):
        return ["bool", value]
    if isinstance(value, int):
        return ["int", value]
    if isinstance(value, float):
        if not value == value or value in (float("inf"), float("-inf")):
            raise ValueError("non-finite floats are not valid source values")
        return ["float", value]
    if isinstance(value, str):
        return ["str", value]
    if isinstance(value, bytes):
        return ["bytes", base64.b64encode(value).decode("ascii")]
    if isinstance(value, datetime):
        return ["datetime", value.isoformat()]
    if isinstance(value, date):
        return ["date", value.isoformat()]
    if isinstance(value, Decimal):
        return ["decimal", str(value)]
    if isinstance(value, UUID):
        return ["uuid", str(value)]
    if isinstance(value, Mapping):
        return ["mapping", {str(k): _typed_value(v) for k, v in sorted(value.items(), key=lambda item: str(item[0]))}]
    if isinstance(value, (list, tuple)):
        return ["sequence", [_typed_value(item) for item in value]]
    raise TypeError(f"unsupported source value type: {type(value).__name__}")


def _digest(payload: object) -> str:
    encoded = json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode()
    return hashlib.sha256(encoded).hexdigest()


def canonical_row_digest(source_table: str, source_primary_key: str | int, values: Mapping[str, object]) -> str:
    """Digest a source row independently of SQLite pages and row order."""
    return _digest(["legacy-row-v1", source_table, _typed_value(source_primary_key), _typed_value(dict(values))])


def source_identity_digest(schema_signature: str, ordered_row_digests: Sequence[str], media_manifest_digest: str) -> str:
    """Digest the canonical semantic source identity."""
    return _digest(["legacy-source-v1", schema_signature, list(ordered_row_digests), media_manifest_digest])


def issue_id_for(issue_kind: str, source_table: str, source_primary_key: str | int, source_row_hash: str) -> str:
    """Create a stable non-PII issue identifier."""
    return "issue_" + _digest(["legacy-issue-v1", issue_kind, source_table, _typed_value(source_primary_key), source_row_hash])


class Disposition(StrEnum):
    MIGRATE = "MIGRATE"
    REVIEW = "REVIEW"
    SKIP = "SKIP"
    RETAIN = "RETAIN"


class RunStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"
    SUCCEEDED = "SUCCEEDED"
    SEALED = "SEALED"


@dataclass(frozen=True, slots=True)
class SourceRef:
    source_table: str
    source_primary_key: str | int
    source_row_hash: str

    @classmethod
    def from_row(cls, source_table: str, source_primary_key: str | int, values: Mapping[str, object]) -> SourceRef:
        return cls(source_table, source_primary_key, canonical_row_digest(source_table, source_primary_key, values))

    @property
    def table(self) -> str:
        return self.source_table

    @property
    def primary_key(self) -> str | int:
        return self.source_primary_key

    @property
    def row_hash(self) -> str:
        return self.source_row_hash


@dataclass(frozen=True, slots=True)
class MigrationIssue:
    kind: str
    source: SourceRef
    summary: str = ""
    issue_id: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "issue_id", issue_id_for(self.kind, self.source.source_table, self.source.source_primary_key, self.source.source_row_hash))

    @property
    def source_ref(self) -> SourceRef:
        return self.source

    def public_record(self) -> dict[str, object]:
        """Return safe issue identity; operator wording stays protected."""
        return {"issue_id": self.issue_id, "kind": self.kind, "source_table": self.source.source_table, "source_primary_key": self.source.source_primary_key, "source_row_hash": self.source.source_row_hash}

    def protected_record(self) -> dict[str, object]:
        return self.public_record() | {"summary": self.summary}


@dataclass(frozen=True, slots=True)
class MigrationDecision:
    issue_id: str
    disposition: Disposition
    source_identity_digest: str
    rationale: str = ""
    candidate_sealed: bool = False
    decision_id: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "decision_id", _digest(["legacy-decision-v1", self.issue_id, self.disposition.value, self.source_identity_digest]))

    def seal_candidate(self) -> MigrationDecision:
        return replace(self, candidate_sealed=True)


@dataclass(frozen=True, slots=True)
class StageResult:
    stage: str
    status: RunStatus
    processed: int = 0
    issue_ids: tuple[str, ...] = ()
    error: str | None = None

    def __post_init__(self) -> None:
        if self.processed < 0:
            raise ValueError("processed cannot be negative")
        if self.status is RunStatus.FAILED and not self.error:
            raise ValueError("failed stages require an error")
        if self.status is not RunStatus.FAILED and self.error is not None:
            raise ValueError("only failed stages can carry an error")
        object.__setattr__(self, "issue_ids", tuple(self.issue_ids))


def _atomic_write(path: Path, content: str, mode: int) -> None:
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary_path = Path(temporary_name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, path)
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        temporary_path.unlink(missing_ok=True)
        raise


def write_issue_artifacts(root: Path, issues: Sequence[MigrationIssue]) -> tuple[Path, Path]:
    """Write redacted public issues and owner-only protected details atomically."""
    root.mkdir(parents=True, exist_ok=True)
    public_path = root / "issues.json"
    details_path = root / "issue-details.jsonl"
    ordered = sorted(issues, key=lambda item: item.issue_id)
    _atomic_write(public_path, json.dumps([issue.public_record() for issue in ordered], sort_keys=True) + "\n", 0o644)
    _atomic_write(details_path, "".join(json.dumps(issue.protected_record(), sort_keys=True) + "\n" for issue in ordered), 0o600)
    return public_path, details_path


def retain_backups(root: Path, keep: int) -> tuple[Path, ...]:
    """Retain the newest backup directories and remove older directories."""
    if keep < 1:
        raise ValueError("keep must be positive")
    backups = sorted((path for path in root.iterdir() if path.is_dir()), key=lambda path: path.name)
    for path in backups[:-keep]:
        shutil.rmtree(path)
    return tuple(backups[-keep:])


__all__ = ["Disposition", "MigrationDecision", "MigrationIssue", "RunStatus", "SourceRef", "StageResult", "canonical_row_digest", "issue_id_for", "source_identity_digest", "write_issue_artifacts", "retain_backups"]
