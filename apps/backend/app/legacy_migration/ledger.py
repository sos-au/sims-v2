"""Append-only protected ledgers for migration row and media dispositions."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.legacy_migration.types import Disposition, SourceRef


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)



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
        _fsync_directory(path.parent)
    except BaseException:
        try:
            os.close(descriptor)
        except OSError:
            pass
        Path(temporary).unlink(missing_ok=True)
        raise


def _exclusive_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        _fsync_directory(path.parent)
    except BaseException:
        path.unlink(missing_ok=True)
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


def _source_key(source: SourceRef) -> tuple[str, str | int, str]:
    return (source.source_table, source.source_primary_key, source.source_row_hash)


class DispositionLedger:
    """Collect one immutable disposition for each canonical source row."""

    def __init__(
        self,
        entries: Iterable[LedgerEntry] = (),
        *,
        expected_sources: Iterable[SourceRef],
    ) -> None:
        materialised = tuple(entries)
        self._entries: dict[tuple[str, str | int, str], LedgerEntry] = {}
        self._expected_connection: sqlite3.Connection | None = None
        self._expected_bound = False
        self._sealed = False
        self.bind(expected_sources)
        for entry in materialised:
            self.add(entry)

    @staticmethod
    def _inventory_values(source: SourceRef) -> tuple[str, str, str, str]:
        primary_key = source.source_primary_key
        key_type = (
            "int"
            if isinstance(primary_key, int) and not isinstance(primary_key, bool)
            else "str"
        )
        return source.source_table, key_type, str(primary_key), source.source_row_hash

    def bind(self, sources: Iterable[SourceRef]) -> None:
        if self._sealed:
            raise ValueError("sealed ledger cannot be rebound")
        if self._expected_bound:
            raise ValueError("source inventory is immutable")
        connection = sqlite3.connect("")
        try:
            connection.execute(
                "CREATE TABLE expected_sources ("
                "source_table TEXT NOT NULL, key_type TEXT NOT NULL, "
                "source_primary_key TEXT NOT NULL, source_row_hash TEXT NOT NULL, "
                "PRIMARY KEY (source_table, key_type, source_primary_key, source_row_hash), "
                "UNIQUE (source_table, key_type, source_primary_key))"
            )
            for source in sources:
                try:
                    connection.execute(
                        "INSERT INTO expected_sources VALUES (?, ?, ?, ?)",
                        self._inventory_values(source),
                    )
                except sqlite3.IntegrityError as error:
                    raise ValueError(
                        "expected source inventory must be non-empty and unique"
                    ) from error
            if connection.execute(
                "SELECT count(*) FROM expected_sources"
            ).fetchone()[0] == 0:
                raise ValueError(
                    "expected source inventory must be non-empty and unique"
                )
            connection.commit()
        except BaseException:
            connection.close()
            raise
        self._expected_connection = connection
        self._expected_bound = True

    def add(self, entry: LedgerEntry) -> None:
        if self._sealed:
            raise ValueError("sealed ledger cannot be changed")
        key = _source_key(entry.source)
        logical_key = (key[0], key[1])
        if any((existing_key[0], existing_key[1]) == logical_key for existing_key in self._entries):
            raise ValueError(f"duplicate row ledger entry: {logical_key!r}")
        if key in self._entries:
            raise ValueError(f"duplicate row ledger entry: {key!r}")
        connection = self._expected_connection
        if connection is not None:
            if connection.execute(
                "SELECT 1 FROM expected_sources WHERE source_table = ? "
                "AND key_type = ? AND source_primary_key = ? AND source_row_hash = ?",
                self._inventory_values(entry.source),
            ).fetchone() is None:
                raise ValueError(f"unexpected source row: {key!r}")
        requires_target = entry.disposition in {Disposition.MIGRATE, Disposition.TRANSFORMED}
        requires_archive = entry.disposition in {
            Disposition.REVIEW,
            Disposition.SKIP,
            Disposition.RETAIN,
            Disposition.TRANSFORMED,
            Disposition.ARCHIVED_EXCEPTION,
        }
        target_present = isinstance(entry.target_ref, str) and bool(entry.target_ref.strip())
        archive_present = isinstance(entry.archive_ref, str) and bool(entry.archive_ref.strip())
        if entry.disposition is Disposition.QUARANTINED:
            if target_present or archive_present:
                raise ValueError("QUARANTINED rows cannot carry target/archive references")
        elif (target_present, archive_present) != (requires_target, requires_archive):
            raise ValueError(f"{entry.disposition.value} rows require exact target/archive references")
        self._entries[key] = entry
        connection = self._expected_connection
        if connection is not None:
            connection.execute(
                "DELETE FROM expected_sources WHERE source_table = ? "
                "AND key_type = ? AND source_primary_key = ? AND source_row_hash = ?",
                self._inventory_values(entry.source),
            )

    def add_entry(self, entry: LedgerEntry) -> None:
        self.add(entry)

    append = add


    def seal(self) -> None:
        if self._sealed:
            return
        connection = self._expected_connection
        if not self._entries:
            if connection is not None:
                connection.close()
                self._expected_connection = None
            raise ValueError("cannot seal an empty ledger")
        if connection is not None:
            remaining = connection.execute(
                "SELECT 1 FROM expected_sources LIMIT 1"
            ).fetchone()
            if remaining is not None:
                connection.close()
                self._expected_connection = None
                raise ValueError("ledger source inventory mismatch")
            connection.commit()
            connection.close()
            self._expected_connection = None
        self._sealed = True

    def __del__(self) -> None:
        connection = getattr(self, "_expected_connection", None)
        if connection is not None:
            connection.close()


    @property
    def entries(self) -> tuple[LedgerEntry, ...]:
        return tuple(sorted(self._entries.values(), key=lambda item: (item.source.source_table, str(item.source.source_primary_key))))

    def __iter__(self) -> Iterator[LedgerEntry]:
        return iter(self.entries)

    def records(self) -> tuple[dict[str, Any], ...]:
        return tuple(entry.record() for entry in self.entries)

    def write(self, root: Path) -> Path:
        self.seal()
        path = Path(root) / "ledger.jsonl"
        _exclusive_write(path, "".join(_json_line(record) for record in self.records()))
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
        if self.source_kind == "database" and not self.source_reference:
            raise ValueError("database media entries require a source reference")
        if self.source_kind != "database" and self.source_reference is not None:
            raise ValueError("blob and unreferenced media entries cannot carry a database reference")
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

    def __init__(
        self,
        entries: Iterable[MediaLedgerEntry] = (),
        *,
        expected_sources: Iterable[MediaLedgerEntry],
    ) -> None:
        materialised = tuple(entries)
        self._entries: dict[tuple[str, str | None, str, str, int], MediaLedgerEntry] = {}
        self._expected: frozenset[tuple[str, str | None, str, str, int]] | None = None
        self._sealed = False
        self.bind(tuple(expected_sources))
        for entry in materialised:
            self.add(entry)

    @staticmethod
    def _key(entry: MediaLedgerEntry) -> tuple[str, str | None, str, str, int]:
        return (entry.source_kind, entry.source_reference, entry.relative_path, entry.sha256, entry.size)

    @staticmethod
    def _logical_key(entry: MediaLedgerEntry) -> tuple[str, str]:
        if entry.source_kind == "database":
            return (entry.source_kind, entry.source_reference or "")
        if entry.source_kind == "blob":
            return (entry.source_kind, entry.sha256)
        return (entry.source_kind, entry.relative_path)

    def bind(self, sources: Iterable[MediaLedgerEntry]) -> None:
        if self._sealed:
            raise ValueError("sealed media ledger cannot be rebound")
        if self._expected is not None:
            raise ValueError("media inventory is immutable")
        keys = tuple(self._key(source) for source in sources)
        logical_keys = tuple(self._logical_key(source) for source in sources)
        if not keys or len(set(keys)) != len(keys) or len(set(logical_keys)) != len(logical_keys):
            raise ValueError("expected media inventory must be non-empty and unique")
        self._expected = frozenset(keys)

    def add(self, entry: MediaLedgerEntry) -> None:
        if self._sealed:
            raise ValueError("sealed media ledger cannot be changed")
        key = self._key(entry)
        logical_key = self._logical_key(entry)
        if any(self._logical_key(existing) == logical_key for existing in self._entries.values()):
            raise ValueError(f"duplicate media ledger identity: {logical_key!r}")
        if key in self._entries:
            raise ValueError(f"duplicate media ledger identity: {key!r}")
        if self._expected is not None and key not in self._expected:
            raise ValueError(f"unexpected media source: {key!r}")
        self._entries[key] = entry

    def add_entry(self, entry: MediaLedgerEntry) -> None:
        self.add(entry)
    def seal(self) -> None:
        if self._sealed:
            return
        if not self._entries:
            raise ValueError("cannot seal an empty media ledger")
        if self._expected is not None:
            actual = frozenset(self._entries)
            if actual != self._expected:
                raise ValueError("media source inventory mismatch")
        self._sealed = True

    def __iter__(self) -> Iterator[MediaLedgerEntry]:
        return iter(self.entries)

    @property
    def entries(self) -> tuple[MediaLedgerEntry, ...]:
        return tuple(sorted(self._entries.values(), key=lambda item: (item.relative_path, item.source_kind, item.source_reference or "")))

    def records(self) -> tuple[dict[str, Any], ...]:
        return tuple(entry.record() for entry in self.entries)

    def write(self, root: Path) -> Path:
        self.seal()
        path = Path(root) / "media-ledger.jsonl"
        _exclusive_write(path, "".join(_json_line(record) for record in self.records()))
        return path


def write_disposition_summary(root: Path, rows: DispositionLedger, media: MediaLedger) -> Path:
    """Write only counts and ledger digests; never repeat source identifiers or paths."""
    rows.seal()
    media.seal()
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
