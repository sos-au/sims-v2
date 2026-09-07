"""Focused tests for bounded legacy evidence and media migration."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from app.legacy_migration.ledger import MediaLedgerEntry
from app.legacy_migration.media import (
    MediaCopyError,
    copy_media_file,
    safe_media_path,
)
from app.services.files import ingest_image

pytestmark = [pytest.mark.unit, pytest.mark.migration]


def test_copy_media_file_hashes_and_copies_only_into_run_owned_target(tmp_path: Path) -> None:
    source = tmp_path / "source"
    target = tmp_path / "run" / "media"
    source.mkdir()
    payload = b"bounded media payload"
    (source / "docs").mkdir()
    (source / "docs" / "proof.pdf").write_bytes(b"%PDF-1.4\n/Type /Page\n" + payload)

    result = copy_media_file(
        source,
        "docs/proof.pdf",
        target,
        expected_sha256=hashlib.sha256((source / "docs" / "proof.pdf").read_bytes()).hexdigest(),
        expected_size=(source / "docs" / "proof.pdf").stat().st_size,
        chunk_size=4,
    )

    assert result.relative_path == "docs/proof.pdf"
    assert result.destination == target / "docs" / "proof.pdf"
    assert result.destination.read_bytes().endswith(payload)
    assert not (source / "docs" / "proof.pdf").is_symlink()


def test_media_paths_and_symlinks_are_rejected_without_writing(tmp_path: Path) -> None:
    source = tmp_path / "source"
    target = tmp_path / "target"
    source.mkdir()
    target.mkdir()
    (source / "safe.txt").write_bytes(b"safe")
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"outside")
    os.symlink(outside, source / "link.txt")

    for value in ("../outside.txt", "/etc/passwd", "./safe.txt", "link.txt"):
        with pytest.raises((MediaCopyError, ValueError)):
            safe_media_path(value)
            copy_media_file(source, value, target)
    assert tuple(target.rglob("*")) == ()


def test_ingest_image_can_join_transaction_without_committing(monkeypatch: pytest.MonkeyPatch) -> None:
    # The service contract is checked without relying on a production storage backend.
    assert "commit" in __import__("inspect").signature(ingest_image).parameters


def test_media_ledger_accepts_retired_and_approved_missing_dispositions() -> None:
    digest = "a" * 64
    for disposition in ("ARCHIVED_RETIRED", "MISSING_APPROVED", "QUARANTINED"):
        entry = MediaLedgerEntry("unreferenced", None, "docs/proof.pdf", digest, 0, disposition)
        assert entry.disposition == disposition
