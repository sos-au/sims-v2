"""State shared by the manually invoked legacy migration stages."""
from __future__ import annotations

from collections.abc import MutableSequence
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

# A literal UUIDv5 namespace makes IDs stable across machines and runs.
LEGACY_MIGRATION_NAMESPACE = UUID("8d5f0fd7-7a8f-5f24-8c62-8ee49d99e3c0")
MIGRATION_NAMESPACE = LEGACY_MIGRATION_NAMESPACE


def source_to_target_id(source_system: str, source_table: str, primary_key: str | int) -> UUID:
    """Return the deterministic target UUID for one source identity."""
    if not source_system or not source_table or "\x00" in source_system or "\x00" in source_table:
        raise ValueError("source_system and source_table are required safe names")
    if isinstance(primary_key, bool) or not isinstance(primary_key, (str, int)):
        raise TypeError("primary_key must be a string or integer")
    key_type = "int" if isinstance(primary_key, int) else "str"
    return uuid5(LEGACY_MIGRATION_NAMESPACE, f"{source_system}\x00{source_table}\x00{key_type}:{primary_key}")

deterministic_source_id = source_to_target_id
stable_target_uuid = source_to_target_id
target_id_for = source_to_target_id


class MigrationContext:
    """The sole owner of source IDs, target session, staging and migration evidence."""

    __slots__ = (
        "source_system",
        "target_session",
        "media_staging_root",
        "source_media_root",
        "ledger",
        "media_ledger",
        "issues",
        "media_references",
        "mapping_bundle",
        "decisions",
        "_ids",
    )

    def __init__(
        self,
        source_system: str,
        target_session: Any,
        media_staging_root: str | Path,
        ledger: Any,
        issue_collector: MutableSequence[Any] | None = None,
        mapping_bundle: Any | None = None,
        decisions: tuple[Any, ...] = (),
        source_media_root: str | Path | None = None,
        media_ledger: Any | None = None,
    ) -> None:
        if not source_system:
            raise ValueError("source_system is required")
        self.source_system = source_system
        self.target_session = target_session
        self.media_staging_root = Path(media_staging_root)
        self.source_media_root = (
            Path(source_media_root) if source_media_root is not None else None
        )
        self.ledger = ledger
        self.media_ledger = media_ledger
        self.issues = issue_collector if issue_collector is not None else []
        self.media_references: dict[str, list[dict[str, object]]] = {}
        self.decisions = tuple(decisions)
        self.mapping_bundle = mapping_bundle
        self._ids: dict[tuple[str, str | int], UUID] = {}

    def target_id(self, source_table: str, primary_key: str | int) -> UUID:
        """Return and cache one target ID owned by this run context."""
        if not isinstance(source_table, str) or not source_table or "\x00" in source_table:
            raise ValueError("source_table is required as a safe name")
        if isinstance(primary_key, bool) or not isinstance(primary_key, (str, int)):
            raise TypeError("primary_key must be a string or integer")
        key = (source_table, primary_key)
        cached = self._ids.get(key)
        if cached is None:
            cached = source_to_target_id(self.source_system, source_table, primary_key)
            self._ids[key] = cached
        return cached

    source_id = target_id
    map_id = target_id

    @property
    def source_to_target_ids(self) -> dict[tuple[str, str | int], UUID]:
        """Return a snapshot, not mutable context-owned state."""
        return dict(self._ids)

    def add_issue(self, issue: Any) -> None:
        self.issues.append(issue)

    @property
    def issue_collector(self) -> MutableSequence[Any]:
        return self.issues


__all__ = [
    "LEGACY_MIGRATION_NAMESPACE",
    "MIGRATION_NAMESPACE",
    "MigrationContext",
    "deterministic_source_id",
    "source_to_target_id",
    "stable_target_uuid",
    "target_id_for",
]
