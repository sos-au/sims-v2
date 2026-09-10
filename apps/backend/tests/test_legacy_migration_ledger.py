"""Focused tests for protected migration ledgers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.legacy_migration.ledger import (
    DispositionLedger,
    LedgerEntry,
    MediaLedger,
    MediaLedgerEntry,
    write_disposition_summary,
)
from app.legacy_migration.types import Disposition, SourceRef

pytestmark = [pytest.mark.unit, pytest.mark.migration]


def source(table: str, key: int) -> SourceRef:
    return SourceRef(table, key, "a" * 64)


def test_row_ledger_enforces_one_disposition_and_references(tmp_path: Path) -> None:
    ledger = DispositionLedger(expected_sources=[source("sangat_person", 1)])
    ledger.add(LedgerEntry(source("sangat_person", 1), Disposition.MIGRATE, "target/1"))
    with pytest.raises(ValueError, match="duplicate"):
        ledger.add(LedgerEntry(source("sangat_person", 1), Disposition.SKIP, "archive/1"))
    path = ledger.write(tmp_path)
    record = json.loads(path.read_text().splitlines()[0])
    assert record["source_table"] == "sangat_person"
    assert record["target_ref"] == "target/1"


def test_row_ledger_can_stream_records_for_one_source_table() -> None:
    entries = [
        LedgerEntry(source("sevamgmt_seva", 1), Disposition.MIGRATE, "target/1"),
        LedgerEntry(source("sevamgmt_event", 2), Disposition.QUARANTINED),
    ]
    ledger = DispositionLedger(entries, expected_sources=[entry.source for entry in entries])

    records = tuple(ledger.iter_records(source_table="sevamgmt_seva"))

    assert len(records) == 1
    assert records[0]["source_table"] == "sevamgmt_seva"


def test_media_ledger_covers_references_blobs_and_unreferenced_files(tmp_path: Path) -> None:
    entries = [
        MediaLedgerEntry(
            "database", "sevamgmt_sevadar:600:image", "photos/600.bin", "b" * 64, 10, "MIGRATE"
        ),
        MediaLedgerEntry("blob", None, "photos/600.bin", "b" * 64, 10, "REUSE"),
        MediaLedgerEntry("unreferenced", None, "photos/orphan.bin", "c" * 64, 3, "RETAIN"),
    ]
    ledger = MediaLedger(expected_sources=entries)
    for entry in entries:
        ledger.add(entry)
    path = ledger.write(tmp_path)
    assert len(path.read_text().splitlines()) == 3
    assert len({line for line in path.read_text().splitlines()}) == 3


def test_summary_contains_counts_and_digest_but_not_source_values(tmp_path: Path) -> None:
    row = LedgerEntry(source("sangat_person", 1), Disposition.MIGRATE, "target/1")
    rows = DispositionLedger([row], expected_sources=[row.source])
    media_entry = MediaLedgerEntry("unreferenced", None, "private/alex.jpg", "d" * 64, 4, "RETAIN")
    media = MediaLedger([media_entry], expected_sources=[media_entry])
    path = write_disposition_summary(tmp_path, rows, media)
    summary = json.loads(path.read_text())
    assert summary["rows"]["MIGRATE"] == 1
    assert summary["media"]["RETAIN"] == 1
    assert "alex" not in path.read_text().lower()
    assert len(summary["ledger_sha256"]) == 64


def test_row_ledger_binds_inventory_and_rejects_replacement(tmp_path: Path) -> None:
    expected = [source("sangat_person", 1), source("sangat_person", 2)]
    ledger = DispositionLedger(expected_sources=expected)
    ledger.add(LedgerEntry(expected[0], Disposition.MIGRATE, "target/1"))
    with pytest.raises(ValueError, match="inventory"):
        ledger.seal()
    ledger.add(LedgerEntry(expected[1], Disposition.MIGRATE, "target/2"))
    path = ledger.write(tmp_path)
    with pytest.raises(ValueError, match="sealed"):
        ledger.add(LedgerEntry(source("sangat_person", 3), Disposition.MIGRATE, "target/3"))
    with pytest.raises(FileExistsError):
        ledger.write(tmp_path)
    assert path.is_file()


def test_media_ledger_requires_reference_shape() -> None:
    with pytest.raises(ValueError, match="source reference"):
        MediaLedgerEntry("database", None, "photos/a.bin", "a" * 64, 1, "MIGRATE")
    with pytest.raises(ValueError, match="database reference"):
        MediaLedgerEntry("blob", "sangat_person:1:image", "photos/a.bin", "a" * 64, 1, "REUSE")


def test_archive_reference_merge_preserves_prior_provenance() -> None:
    row = source("sangat_person", 1)
    ledger = DispositionLedger(
        [LedgerEntry(row, Disposition.RETAIN, archive_ref="archive-a")],
        expected_sources=[row],
    )
    assert ledger.merge_archive_ref(row, "archive-a")
    assert ledger.merge_archive_ref(row, "archive-b")
    assert tuple(ledger.iter_records())[0]["archive_ref"] == "archive-a|archive-b"


def test_field_archive_entry_is_idempotent_and_conflict_safe() -> None:
    field_source = SourceRef("legacy_table#archive_fields", 1, "c" * 64)
    entry = LedgerEntry(field_source, Disposition.RETAIN, archive_ref="retired.zip")
    ledger = DispositionLedger(expected_sources=[source("legacy_table", 1)])
    ledger.add_field_entry(entry)
    ledger.add_field_entry(entry)
    assert tuple(ledger.iter_records()) == ()
    conflicting = LedgerEntry(field_source, Disposition.RETAIN, archive_ref="other.zip")
    with pytest.raises(ValueError, match="duplicate field"):
        ledger.add_field_entry(conflicting)
