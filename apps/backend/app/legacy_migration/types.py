"""Immutable values shared by legacy migration stages.

These values intentionally contain digests and source references rather than raw
source payloads.  This keeps public reports safe to retain and makes decisions
portable across SQLite copies with different page layouts.
"""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from collections.abc import Mapping, Sequence


_HEX_DIGEST_LENGTH = 64


def _typed_value(value: object) -> object:
    """Return a JSON-safe value that preserves scalar type information."""
    if value is None:
        return ["null", None]
    if isinstance(value, bool):
        return ["bool", value]
    if isinstance(value, int):
        return ["int", value]
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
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
            {str(key): _typed_value(item) for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))},
        ]
    if isinstance(value, (list, tuple)):
        return ["sequence", [_typed_value(item) for item in value]]
    raise TypeError(f"unsupported source value type: {type(value).__name__}")


def _digest(payload: object) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def canonical_row_digest(
    source_table: str,
    source_primary_key: str | int,
    values: Mapping[str, object],
) -> str:
    """Digest one source row without depending on SQLite storage layout."""
    return _digest(
        [
            "legacy-row-v1",
            source_table,
            _typed_value(source_primary_key),
            _typed_value(dict(values)),
        ]
    )


def source_identity_digest(
    schema_signature: str,
    ordered_row_digests: Sequence[str],
    media_manifest_digest: str,
) -> str:
    """Digest the canonical source identity used to bind migration decisions."""
    return _digest(
        [
            "legacy-source-v1",
            schema_signature,
            list(ordered_row_digests),
            media_manifest_digest,
        ]
    )


def issue_id_for(
    issue_kind: str,
    source_table: str,
    source_primary_key: str | int,
    source_row_hash: str,
) -> str:
    """Return a stable, non-PII identifier for a source issue."""
    return "issue_" + _digest(
        [
            "legacy-issue-v1",
            issue_kind,
            source_table,
            _typed_value(source_primary_key),
            source_row_hash,
        ]
    )


class Disposition(StrEnum):
    """Allowed outcomes for a migration issue or candidate row."""

    MIGRATE = "MIGRATE"
    REVIEW = "REVIEW"
    SKIP = "SKIP"
    RETAIN = "RETAIN"


class RunStatus(StrEnum):
    """Lifecycle states that can be represented in a migration report."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"
    SUCCEEDED = "SUCCEEDED"
    SEALED = "SEALED"


@dataclass(frozen=True, slots=True)
class SourceRef:
    """Stable reference to one source row."""

    source_table: str
    source_primary_key: str | int
    source_row_hash: str

    @classmethod
    def from_row(
        cls,
        source_table: str,
        source_primary_key: str | int,
        values: Mapping[str, object],
    ) -> SourceRef:
        return cls(
            source_table=source_table,
            source_primary_key=source_primary_key,
            source_row_hash=canonical_row_digest(source_table, source_primary_key, values),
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
    """One deterministic issue found while reading a source row."""

    kind: str
    source: SourceRef
    summary: str = ""
    issue_id: str = field(init=False)

    def __post_init__(self) -> None:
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

    def public_record(self) -> dict[str, str]:
        """Return the non-PII representation suitable for ``issues.json``."""
        return {"issue_id": self.issue_id, "kind": self.kind}

    def protected_record(self) -> dict[str, object]:
        """Return minimum source values required to resolve this issue."""
        return {
            "issue_id": self.issue_id,
            "source_table": self.source.source_table,
            "source_primary_key": self.source.source_primary_key,
            "source_row_hash": self.source.source_row_hash,
            "summary": self.summary,
        }


@dataclass(frozen=True, slots=True)
class MigrationDecision:
    """Immutable decision bound to a canonical source identity."""

    issue_id: str
    disposition: Disposition
    source_identity_digest: str
    rationale: str = ""
    candidate_sealed: bool = False
    decision_id: str = field(init=False)

    def __post_init__(self) -> None:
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
        """Return a sealed copy without mutating this decision."""
        return replace(self, candidate_sealed=True)


@dataclass(frozen=True, slots=True)
class StageResult:
    """Immutable summary emitted by one migration stage."""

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


__all__ = [
    "Disposition",
    "MigrationDecision",
    "MigrationIssue",
    "RunStatus",
    "SourceRef",
    "StageResult",
    "canonical_row_digest",
    "issue_id_for",
    "source_identity_digest",
]
