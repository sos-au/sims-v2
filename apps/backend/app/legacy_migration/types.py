"""Immutable values and safe evidence writers for legacy migration."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from uuid import UUID

_HEX_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_BACKUP_NAME = re.compile(r"^run-(?P<sequence>[0-9]+)$")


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
        return [
            "mapping",
            {
                str(k): _typed_value(v)
                for k, v in sorted(value.items(), key=lambda item: str(item[0]))
            },
        ]
    if isinstance(value, (list, tuple)):
        return ["sequence", [_typed_value(item) for item in value]]
    raise TypeError(f"unsupported source value type: {type(value).__name__}")


def _digest(payload: object) -> str:
    encoded = json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode()
    return hashlib.sha256(encoded).hexdigest()


def canonical_row_digest(
    source_table: str, source_primary_key: str | int, values: Mapping[str, object]
) -> str:
    """Digest a source row independently of SQLite pages and row order."""
    return _digest(
        [
            "legacy-row-v1",
            source_table,
            _typed_value(source_primary_key),
            _typed_value(dict(values)),
        ]
    )


def canonical_media_manifest_digest(
    media_manifest: Sequence[Mapping[str, object] | Sequence[object]],
) -> str:
    """Digest media entries in path order, independent of input ordering."""
    entries = [_typed_value(entry) for entry in media_manifest]
    return _digest(
        ["legacy-media-v1", sorted(entries, key=lambda entry: json.dumps(entry, sort_keys=True))]
    )


def source_identity_digest(
    schema_signature: str,
    ordered_row_digests: Sequence[str],
    media_manifest_digest: str | Sequence[Mapping[str, object] | Sequence[object]],
) -> str:
    """Digest the canonical semantic source identity."""
    media_digest = (
        media_manifest_digest
        if isinstance(media_manifest_digest, str)
        else canonical_media_manifest_digest(media_manifest_digest)
    )
    return _digest(["legacy-source-v1", schema_signature, list(ordered_row_digests), media_digest])


def issue_id_for(
    issue_kind: str, source_table: str, source_primary_key: str | int, source_row_hash: str
) -> str:
    """Create a stable non-PII issue identifier."""
    return "issue_" + _digest(
        [
            "legacy-issue-v1",
            issue_kind,
            source_table,
            _typed_value(source_primary_key),
            source_row_hash,
        ]
    )


def _public_source_primary_key(value: str | int) -> str | int:
    if isinstance(value, str):
        return "sha256:" + hashlib.sha256(("legacy-source-key-v1\0" + value).encode()).hexdigest()
    return value


class Disposition(StrEnum):
    MIGRATE = "MIGRATE"
    REVIEW = "REVIEW"
    SKIP = "SKIP"
    RETAIN = "RETAIN"
    TRANSFORMED = "TRANSFORMED"
    QUARANTINED = "QUARANTINED"
    ARCHIVED_EXCEPTION = "ARCHIVED_EXCEPTION"
    SECURITY_RETIRED = "SECURITY_RETIRED"


class DecisionDisposition(StrEnum):
    MIGRATE = "MIGRATE"
    REVIEW = "REVIEW"
    SKIP = "SKIP"
    RETAIN = "RETAIN"
    DEACTIVATE = "DEACTIVATE"
    ARCHIVE = "ARCHIVE"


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

    def __post_init__(self) -> None:
        if not _HEX_DIGEST.fullmatch(self.source_row_hash):
            raise ValueError("source_row_hash must be a lowercase SHA-256 digest")

    @classmethod
    def from_row(
        cls, source_table: str, source_primary_key: str | int, values: Mapping[str, object]
    ) -> SourceRef:
        return cls(
            source_table,
            source_primary_key,
            canonical_row_digest(source_table, source_primary_key, values),
        )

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
    dependent_row_ids: tuple[str | int, ...] = ()
    dependent_row_hashes: tuple[str, ...] = ()
    issue_id: str = field(init=False)

    def __post_init__(self) -> None:
        ids = tuple(self.dependent_row_ids)
        hashes = tuple(self.dependent_row_hashes)
        if (
            bool(ids) != bool(hashes)
            or len(ids) != len(hashes)
            or len(set(ids)) != len(ids)
            or len(set(hashes)) != len(hashes)
        ):
            raise ValueError("dependent issue evidence must contain matching unique IDs and hashes")
        if any(not isinstance(value, (str, int)) or isinstance(value, bool) for value in ids):
            raise ValueError("dependent issue IDs must be strings or integers")
        if any(not _HEX_DIGEST.fullmatch(value) for value in hashes):
            raise ValueError("dependent issue hashes must be lowercase SHA-256 digests")
        object.__setattr__(self, "dependent_row_ids", ids)
        object.__setattr__(self, "dependent_row_hashes", hashes)
        object.__setattr__(
            self,
            "issue_id",
            issue_id_for(
                self.kind,
                self.source.source_table,
                self.source.source_primary_key,
                self.source.source_row_hash,
            ),
        )

    @property
    def source_ref(self) -> SourceRef:
        return self.source

    @property
    def dependent_evidence(self) -> dict[str, tuple[str | int, ...] | tuple[str, ...]]:
        return {"ids": self.dependent_row_ids, "hashes": self.dependent_row_hashes}

    def public_record(self) -> dict[str, object]:
        """Return safe issue identity; operator wording stays protected."""
        return {
            "issue_id": self.issue_id,
            "kind": self.kind,
            "source_table": self.source.source_table,
            "source_primary_key": _public_source_primary_key(self.source.source_primary_key),
            "source_row_hash": self.source.source_row_hash,
        }

    def protected_record(self) -> dict[str, object]:
        return self.public_record() | {
            "summary": self.summary,
            "source_primary_key": self.source.source_primary_key,
            "dependent_row_ids": self.dependent_row_ids,
            "dependent_row_hashes": self.dependent_row_hashes,
        }


@dataclass(frozen=True, slots=True)
class MigrationDecision:
    issue_id: str
    disposition: DecisionDisposition
    source_identity_digest: str
    rationale: str = ""
    candidate_sealed: bool = False
    decision_id: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, DecisionDisposition):
            raise TypeError("disposition must use DecisionDisposition")
        if not _HEX_DIGEST.fullmatch(self.source_identity_digest):
            raise ValueError("source_identity_digest must be a lowercase SHA-256 digest")
        object.__setattr__(
            self,
            "decision_id",
            _digest(
                [
                    "legacy-decision-v1",
                    self.issue_id,
                    self.disposition.value,
                    self.source_identity_digest,
                ]
            ),
        )

    def seal_candidate(self) -> MigrationDecision:
        return replace(self, candidate_sealed=True)


@dataclass(frozen=True, slots=True)
class StageResult:
    stage: str
    status: RunStatus
    processed: int = 0
    issue_ids: tuple[str, ...] = ()
    error: str | None = None
    counts: tuple[tuple[str, int], ...] = ()

    def __post_init__(self) -> None:
        if self.processed < 0:
            raise ValueError("processed cannot be negative")
        if self.status is RunStatus.FAILED and not self.error:
            raise ValueError("failed stages require an error")
        if self.status is not RunStatus.FAILED and self.error is not None:
            raise ValueError("only failed stages can carry an error")
        counts = tuple(self.counts)
        names = [name for name, _ in counts]
        if len(set(names)) != len(names) or any(
            not isinstance(name, str)
            or not name
            or isinstance(value, bool)
            or not isinstance(value, int)
            or value < 0
            for name, value in counts
        ):
            raise ValueError("stage counts need unique names and whole numbers from 0")
        object.__setattr__(self, "issue_ids", tuple(self.issue_ids))
        object.__setattr__(self, "counts", counts)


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
    if len({issue.issue_id for issue in ordered}) != len(ordered):
        raise ValueError("duplicate migration issue IDs")
    _atomic_write(
        public_path,
        json.dumps([issue.public_record() for issue in ordered], sort_keys=True) + "\n",
        0o644,
    )
    _atomic_write(
        details_path,
        "".join(json.dumps(issue.protected_record(), sort_keys=True) + "\n" for issue in ordered),
        0o600,
    )
    return public_path, details_path


def retain_backups(root: Path, keep: int) -> tuple[Path, ...]:
    """Retain sequence-named backup directories under a dedicated backups root."""
    if keep < 1 or root.name != "backups":
        raise ValueError("root must be the dedicated backups directory")
    candidates: list[tuple[int, Path]] = []
    for path in root.iterdir():
        if not path.is_dir():
            continue
        match = _BACKUP_NAME.fullmatch(path.name)
        if match is not None:
            candidates.append((int(match.group("sequence")), path))
    sequences = [sequence for sequence, _ in candidates]
    if len(set(sequences)) != len(sequences):
        raise ValueError("duplicate backup sequence")
    candidates.sort(key=lambda item: (item[0], item[1].name))
    for _, path in candidates[:-keep]:
        shutil.rmtree(path)
    return tuple(path for _, path in candidates[-keep:])


__all__ = [
    "DecisionDisposition",
    "Disposition",
    "MigrationDecision",
    "MigrationIssue",
    "RunStatus",
    "SourceRef",
    "StageResult",
    "canonical_media_manifest_digest",
    "canonical_row_digest",
    "issue_id_for",
    "source_identity_digest",
    "write_issue_artifacts",
    "retain_backups",
]
