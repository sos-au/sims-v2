"""Append-only protected ledgers for migration row and media dispositions."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.legacy_migration.types import Disposition, SourceRef


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.close(descriptor)
        except OSError:
            pass
        Path(temporary).unlink(missing_ok=True)
        raise


def _json_line(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n"


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    source: SourceRef
    disposition: Disposition
    target_ref: str | None = None
    archive_ref: str | None = None
    reason: str = ""

    def record(self) -> dict[str, Any]:
        return {
            "source_table": self.source.source_table,
            "source_primary_key": self.source.source_primary_key,
            "source_row_hash": self.source.source_row_hash,
            "disposition": self.disposition.value,
            "target_ref": self.target_ref,
            "archive_ref": self.archive_ref,
            "reason": self.reason,
        }


class DispositionLedger:
    """Collect one immutable disposition for each canonical source row."""

    def __init__(self, entries: Iterable[LedgerEntry] = ()) -> None:
        self._entries: dict[tuple[str, str | int], LedgerEntry] = {}
        for entry in entries:
            self.add(entry)

    def add(self, entry: LedgerEntry) -> None:
        if not isinstance(entry.disposition, Disposition):
            raise ValueError("row disposition must be a Disposition")
        key = (entry.source.source_table, entry.source.source_primary_key)
        if key in self._entries:
            raise ValueError(f"duplicate row ledger entry: {key!r}")
        if entry.disposition is Disposition.MIGRATE and not entry.target_ref:
            raise ValueError("MIGRATE rows require a target_ref")
        if entry.disposition in {Disposition.SKIP, Disposition.RETAIN} and not entry.archive_ref:
            raise ValueError(f"{entry.disposition.value} rows require an archive_ref")
        self._entries[key] = entry

    def add_entry(self, entry: LedgerEntry) -> None:
        self.add(entry)

    append = add

    def __iter__(self) -> Iterator[LedgerEntry]:
        return iter(self.entries)

    @property
    def entries(self) -> tuple[LedgerEntry, ...]:
        return tuple(sorted(self._entries.values(), key=lambda item: (item.source.source_table, str(item.source.source_primary_key))))

    def records(self) -> tuple[dict[str, Any], ...]:
        return tuple(entry.record() for entry in self.entries)

    def write(self, root: Path) -> Path:
        path = Path(root) / "ledger.jsonl"
        _atomic_write(path, "".join(_json_line(record) for record in self.records()))
        return path


@dataclass(frozen=True, slots=True)
class MediaLedgerEntry:
    source_kind: str
    source_reference: str | None
    relative_path: str
    sha256: str
    size: int
    disposition: str

    def __post_init__(self) -> None:
        if self.source_kind not in {"database", "blob", "unreferenced"}:
            raise ValueError(f"unknown media source kind: {self.source_kind}")
        if len(self.sha256) != 64 or any(char not in "0123456789abcdef" for char in self.sha256):
            raise ValueError("media sha256 must be a lowercase SHA-256 digest")
        if self.size < 0:
            raise ValueError("media size cannot be negative")
        parts = self.relative_path.replace("\\", "/").split("/")
        if not self.relative_path or self.relative_path.startswith("/") or ".." in parts or "." in parts:
            raise ValueError("media path must be relative and normalised")
        if self.disposition not in {"MIGRATE", "REUSE", "RETAIN", "SKIP", "REVIEW"}:
            raise ValueError(f"unknown media disposition: {self.disposition}")

    def record(self) -> dict[str, Any]:
        return {
            "source_kind": self.source_kind,
            "source_reference": self.source_reference,
            "relative_path": self.relative_path,
            "sha256": self.sha256,
            "size": self.size,
            "disposition": self.disposition,
        }


class MediaLedger:
    """Collect every database reference, unique blob and unreferenced file."""

    def __init__(self, entries: Iterable[MediaLedgerEntry] = ()) -> None:
        self._entries: dict[tuple[str, str | None, str, str], MediaLedgerEntry] = {}
        for entry in entries:
            self.add(entry)

    def add(self, entry: MediaLedgerEntry) -> None:
        key = (entry.source_kind, entry.source_reference, entry.relative_path, entry.sha256)
        if key in self._entries:
            raise ValueError(f"duplicate media ledger entry: {key!r}")
        self._entries[key] = entry
    def add_entry(self, entry: MediaLedgerEntry) -> None:
        self.add(entry)

    append = add
    def __iter__(self) -> Iterator[MediaLedgerEntry]:
        return iter(self.entries)

    @property
    def entries(self) -> tuple[MediaLedgerEntry, ...]:
        return tuple(sorted(self._entries.values(), key=lambda item: (item.relative_path, item.source_kind, item.source_reference or "")))

    def records(self) -> tuple[dict[str, Any], ...]:
        return tuple(entry.record() for entry in self.entries)

    def write(self, root: Path) -> Path:
        path = Path(root) / "media-ledger.jsonl"
        _atomic_write(path, "".join(_json_line(record) for record in self.records()))
        return path


def write_disposition_summary(root: Path, rows: DispositionLedger, media: MediaLedger) -> Path:
    """Write only counts and ledger digests; never repeat source identifiers or paths."""
    row_bytes = "".join(_json_line(record) for record in rows.records()).encode()
    media_bytes = "".join(_json_line(record) for record in media.records()).encode()
    row_counts = Counter(entry.disposition.value for entry in rows)
    media_counts = Counter(entry.disposition for entry in media)
    summary = {
        "format": "legacy-disposition-v1",
        "rows": dict(sorted(row_counts.items())),
        "media": dict(sorted(media_counts.items())),
        "row_count": len(rows.entries),
        "media_count": len(media.entries),
        "ledger_sha256": hashlib.sha256(row_bytes + media_bytes).hexdigest(),
        "rows_sha256": hashlib.sha256(row_bytes).hexdigest(),
        "media_sha256": hashlib.sha256(media_bytes).hexdigest(),
    }
    path = Path(root) / "disposition.json"
    _atomic_write(path, json.dumps(summary, sort_keys=True, separators=(",", ":")) + "\n")
    return path


def write_ledgers(root: Path, rows: DispositionLedger, media: MediaLedger) -> tuple[Path, Path, Path]:
    row_path = rows.write(root)
    media_path = media.write(root)
    summary_path = write_disposition_summary(root, rows, media)
    return row_path, media_path, summary_path


ProtectedLedger = DispositionLedger
MediaDispositionLedger = MediaLedger
disposition_summary = write_disposition_summary


__all__ = [
    "DispositionLedger", "LedgerEntry", "MediaLedger", "MediaLedgerEntry", "MediaDispositionLedger",
    "ProtectedLedger", "disposition_summary", "write_disposition_summary", "write_ledgers",
]
