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
    ledger = DispositionLedger()
    ledger.add(LedgerEntry(source("sangat_person", 1), Disposition.MIGRATE, "target/1"))
    with pytest.raises(ValueError, match="duplicate"):
        ledger.add(LedgerEntry(source("sangat_person", 1), Disposition.SKIP, "archive/1"))
    path = ledger.write(tmp_path)
    record = json.loads(path.read_text().splitlines()[0])
    assert record["source_table"] == "sangat_person"
    assert record["target_ref"] == "target/1"


def test_media_ledger_covers_references_blobs_and_unreferenced_files(tmp_path: Path) -> None:
    ledger = MediaLedger()
    ledger.add(MediaLedgerEntry("database", "sevamgmt_sevadar:600:image", "photos/600.bin", "b" * 64, 10, "MIGRATE"))
    ledger.add(MediaLedgerEntry("blob", None, "photos/600.bin", "b" * 64, 10, "REUSE"))
    ledger.add(MediaLedgerEntry("unreferenced", None, "photos/orphan.bin", "c" * 64, 3, "RETAIN"))
    path = ledger.write(tmp_path)
    assert len(path.read_text().splitlines()) == 3
    assert len({line for line in path.read_text().splitlines()}) == 3


def test_summary_contains_counts_and_digest_but_not_source_values(tmp_path: Path) -> None:
    rows = DispositionLedger([LedgerEntry(source("sangat_person", 1), Disposition.MIGRATE, "target/1")])
    media = MediaLedger([MediaLedgerEntry("unreferenced", None, "private/alex.jpg", "d" * 64, 4, "RETAIN")])
    path = write_disposition_summary(tmp_path, rows, media)
    summary = json.loads(path.read_text())
    assert summary["rows"]["MIGRATE"] == 1
    assert summary["media"]["RETAIN"] == 1
    assert "alex" not in path.read_text().lower()
    assert len(summary["ledger_sha256"]) == 64
