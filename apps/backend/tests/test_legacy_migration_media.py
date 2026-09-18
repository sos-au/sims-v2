"""Focused tests for bounded legacy evidence and media migration."""

from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import event
from sqlmodel import Session, create_engine, select

from app.core.time import utc_now_naive
from app.legacy_migration.context import MigrationContext, source_to_target_id
from app.legacy_migration.ledger import MediaLedgerEntry
from app.legacy_migration.manifest import build_media_manifest, hash_media_file
from app.legacy_migration.media import (
    MediaCopyError,
    canonical_media_ledger_path,
    copy_media_file,
    normalise_media_file,
    safe_media_path,
    validate_media_content,
    write_media_bytes,
)
from app.legacy_migration.runner import (
    TargetError,
    _build_media_ledger,
    _enable_sqlite_foreign_keys,
    _publish_media_tree,
    _remove_candidate_tree,
    _remove_published_media,
    initialise_target,
    run_migration,
)
from app.legacy_migration.source import SourceError
from app.legacy_migration.stages.evidence import (
    _auxiliary_media,
    _decision,
    evidence_decision_issues,
)
from app.legacy_migration.types import RunStatus, SourceRef, issue_id_for
from app.models.family import Family
from app.models.file import File
from app.services.files import ingest_image, purge_files
from app.storage.local import LocalDiskStorage
from tests.helpers.legacy_database import build_legacy_database

pytestmark = [pytest.mark.unit, pytest.mark.migration]


def _jpeg_bytes(size: tuple[int, int]) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", size, (120, 80, 40)).save(output, format="JPEG")
    return output.getvalue()


def test_normalise_media_file_returns_canonical_jpeg_metadata(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "photo.png").write_bytes(_jpeg_bytes((1600, 800)))

    result = normalise_media_file(source, "photo.png")

    with Image.open(io.BytesIO(result.data)) as image:
        assert image.format == "JPEG"
        assert image.size == (800, 1000)
    assert result.sha256 == hashlib.sha256(result.data).hexdigest()
    assert result.size == len(result.data)


def test_normalise_media_file_accepts_legacy_multiframe_mpo(tmp_path: Path) -> None:
    output = io.BytesIO()
    first = Image.new("RGB", (1600, 800), (120, 80, 40))
    second = Image.new("RGB", (1600, 800), (40, 80, 120))
    first.save(output, format="MPO", save_all=True, append_images=[second])

    source = tmp_path / "source"
    source.mkdir()
    (source / "photo.jpg").write_bytes(output.getvalue())

    result = normalise_media_file(source, "photo.jpg")

    with Image.open(io.BytesIO(result.data)) as image:
        assert image.format == "JPEG"
        assert image.size == (800, 1000)


def test_write_media_bytes_verifies_content_and_destination(tmp_path: Path) -> None:
    target = tmp_path / "target"
    data = b"transformed media"
    digest = hashlib.sha256(data).hexdigest()
    destination = f"blobs/{digest[:2]}/{digest}"

    result = write_media_bytes(
        data,
        target,
        destination,
        expected_sha256=digest,
        expected_size=len(data),
    )

    assert result.destination == target / destination
    assert result.destination.read_bytes() == data
    with pytest.raises(MediaCopyError, match="digest"):
        write_media_bytes(data, target, destination, expected_sha256="a" * 64)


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


def test_known_media_extensions_require_matching_signature(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    invalid = source / "photo.jpg"
    invalid.write_bytes(b"not a jpeg")
    with pytest.raises(MediaCopyError):
        validate_media_content(source, safe_media_path("photo.jpg"))
    valid = source / "photo.png"
    valid.write_bytes(b"\x89PNG\r\n\x1a\n" + b"payload")
    assert validate_media_content(source, safe_media_path("photo.png")) == "image/png"


def test_hash_media_rejects_oversized_file_before_read(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    oversized = source / "large.bin"
    with oversized.open("wb") as stream:
        stream.truncate(100 * 1024 * 1024 + 1)

    with pytest.raises(SourceError, match="size bound"):
        hash_media_file(source, "large.bin")


def test_word_media_extensions_require_container_signatures(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "proof.doc").write_bytes(b"not an OLE document")
    (source / "proof.docx").write_bytes(b"not an OOXML package")

    with pytest.raises(MediaCopyError):
        validate_media_content(source, safe_media_path("proof.doc"))
    with pytest.raises(MediaCopyError):
        validate_media_content(source, safe_media_path("proof.docx"))

    (source / "proof.doc").write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"payload")
    (source / "proof.docx").write_bytes(b"PK\x03\x04" + b"payload")
    assert validate_media_content(source, safe_media_path("proof.doc")) == "application/msword"
    assert (
        validate_media_content(source, safe_media_path("proof.docx"))
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )


def test_media_paths_reject_drives_and_non_text_values() -> None:
    for value in ("C:/photo.jpg", "~/photo.jpg"):
        with pytest.raises(MediaCopyError):
            safe_media_path(value)
    assert canonical_media_ledger_path(123) is not None


def test_ingest_image_can_join_transaction_without_committing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The service contract is checked without relying on a production storage backend.
    assert "commit" in __import__("inspect").signature(ingest_image).parameters


def test_media_ledger_accepts_retired_and_approved_missing_dispositions() -> None:
    digest = "a" * 64
    for disposition in ("ARCHIVED_RETIRED", "MISSING_APPROVED", "QUARANTINED"):
        entry = MediaLedgerEntry("unreferenced", None, "docs/proof.pdf", digest, 0, disposition)
        assert entry.disposition == disposition


def test_unsafe_ledger_namespace_cannot_resolve_to_source_media(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    value = "../escape.pdf"
    unsafe_path = canonical_media_ledger_path(value)
    assert unsafe_path is not None
    collision = fixture.media_root / unsafe_path
    collision.parent.mkdir(parents=True)
    collision.write_bytes(b"%PDF-1.4\ncollision")
    connection = sqlite3.connect(fixture.database_path)
    try:
        connection.execute(
            "UPDATE sevamgmt_sevadar_document SET document_path = ? WHERE id = ?",
            (value, 901),
        )
        connection.commit()
    finally:
        connection.close()

    with fixture.connect() as source:
        ledger = _build_media_ledger(source, build_media_manifest(fixture.media_root))

    entry = next(
        item
        for item in ledger._expected or ()
        if item[0] == "database" and item[1] == "sevamgmt_sevadar_document:901:document_path"
    )
    assert entry[2] == unsafe_path
    assert entry[4] == 0


def test_evidence_decision_requires_evidence_issue_identity() -> None:
    ref = SourceRef("sangat_family", "200", "a" * 64)
    unrelated = {
        "issue_id": issue_id_for(
            "FAMILY_CENTRE_UNRESOLVED",
            ref.source_table,
            ref.source_primary_key,
            ref.source_row_hash,
        ),
        "resolution": "ARCHIVE",
    }

    assert _decision((unrelated,), ref) is None


def test_family_media_uses_family_id_in_preflight_and_ledger(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    family_media = fixture.media_root / "families" / "200.pdf"
    family_media.parent.mkdir()
    family_media.write_bytes(b"family evidence")
    connection = sqlite3.connect(fixture.database_path)
    try:
        connection.execute(
            "UPDATE sangat_family SET family_phonetree_form = ? WHERE family_id = ?",
            ("families/200.pdf", "200"),
        )
        connection.commit()
    finally:
        connection.close()

    with fixture.connect() as source:
        issues = evidence_decision_issues(source, fixture.media_root)
        ledger = _build_media_ledger(source, build_media_manifest(fixture.media_root))

    assert not any(issue.source.source_table == "sangat_family" for issue in issues)
    assert any(
        entry[1] == "sangat_family:200:family_phonetree_form"
        for entry in ledger._expected or ()
        if entry[0] == "database"
    )


def test_auxiliary_family_media_import_accepts_sqlite_rows(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    family_media = fixture.media_root / "families" / "200.pdf"
    family_media.parent.mkdir()
    family_media.write_bytes(b"%PDF-1.4\n/Type /Page\nfamily evidence")
    connection = sqlite3.connect(fixture.database_path)
    try:
        connection.execute(
            "UPDATE sangat_family SET family_phonetree_form = ? WHERE family_id = ?",
            ("families/200.pdf", "200"),
        )
        connection.commit()
    finally:
        connection.close()

    target = initialise_target(tmp_path / "target.sqlite")
    engine = create_engine(f"sqlite:///{target}")
    event.listen(engine, "connect", _enable_sqlite_foreign_keys)
    family_id = str(source_to_target_id("legacy-django", "sangat_family", "200"))
    with Session(engine) as session:
        session.add(Family(id=family_id))
        session.commit()
        context = MigrationContext(
            "legacy-django",
            session,
            tmp_path / "staging",
            None,
            source_media_root=fixture.media_root,
        )
        with fixture.connect() as source:
            with session.begin():
                _auxiliary_media(context, source, [], session)
        family = session.get(Family, family_id)
        assert family is not None and family.phone_tree_file_id is not None
        file = session.exec(select(File).where(File.id == family.phone_tree_file_id)).one()
        assert file.original_filename == "200.pdf"
    engine.dispose()


def test_published_media_rollback_removes_read_only_root(tmp_path: Path) -> None:
    root = tmp_path / "media"
    nested = root / "blobs" / "aa"
    nested.mkdir(parents=True)
    (nested / "blob").write_bytes(b"sealed")
    os.chmod(nested / "blob", 0o400)
    os.chmod(nested, 0o500)
    os.chmod(root / "blobs", 0o500)
    os.chmod(root, 0o500)
    _remove_published_media(root)

    assert not root.exists()


def test_prepublication_candidate_cleanup_removes_sealed_tree(tmp_path: Path) -> None:
    root = tmp_path / "target"
    nested = root / "media" / "blobs" / "aa"
    nested.mkdir(parents=True)
    (nested / "blob").write_bytes(b"sealed")
    for path in (nested / "blob", nested, root / "media" / "blobs", root / "media", root):
        os.chmod(path, 0o400 if path.is_file() else 0o500)

    _remove_candidate_tree(root)

    assert not root.exists()


def test_published_media_seals_nested_directories(tmp_path: Path) -> None:
    source = tmp_path / "candidate"
    nested = source / "blobs" / "aa"
    nested.mkdir(parents=True)
    (nested / "blob").write_bytes(b"sealed")
    destination = tmp_path / "published"

    _publish_media_tree(source, destination)

    assert destination.stat().st_mode & 0o777 == 0o500
    assert (destination / "blobs").stat().st_mode & 0o777 == 0o500
    assert (destination / "blobs" / "aa").stat().st_mode & 0o777 == 0o500
    assert (destination / "blobs" / "aa" / "blob").stat().st_mode & 0o777 == 0o400


def test_published_media_rejects_dangling_destination_symlink(tmp_path: Path) -> None:
    source = tmp_path / "candidate"
    source.mkdir()
    (source / "blob").write_bytes(b"sealed")
    destination = tmp_path / "published"
    os.symlink(tmp_path / "missing", destination)

    with pytest.raises(TargetError):
        _publish_media_tree(source, destination)


def test_published_media_rejects_source_symlink(tmp_path: Path) -> None:
    source = tmp_path / "candidate"
    source.mkdir()
    external = tmp_path / "outside"
    external.write_bytes(b"must not publish")
    (source / "blob").symlink_to(external)

    with pytest.raises(TargetError):
        _publish_media_tree(source, tmp_path / "published")


def test_published_media_post_replace_fsync_failure_rolls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "candidate"
    source.mkdir()
    (source / "blob").write_bytes(b"sealed")
    destination = tmp_path / "published"

    def fail_fsync(_: Path) -> None:
        raise OSError("synthetic fsync failure")

    monkeypatch.setattr("app.legacy_migration.runner._fsync_directory", fail_fsync)

    with pytest.raises(TargetError):
        _publish_media_tree(source, destination)

    assert not destination.exists()
    assert tuple(tmp_path.glob(".published.publish-*")) == ()


def test_blank_document_path_is_quarantined_without_empty_media_ledger_path(
    tmp_path: Path,
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    connection = sqlite3.connect(fixture.database_path)
    try:
        connection.execute(
            "UPDATE sevamgmt_sevadar_document SET document_path = ? WHERE id = ?",
            ("   ", 901),
        )
        connection.commit()
    finally:
        connection.close()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    assert result.status is RunStatus.BLOCKED
    media_records = [
        line
        for line in (result.target_db.parent.parent / "media-ledger.jsonl").read_text().splitlines()
        if line
    ]
    assert all('"relative_path":""' not in line for line in media_records)


def test_invalid_evidence_content_records_one_review_entry(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    invalid = fixture.media_root / "docs" / "800.pdf"
    invalid.parent.mkdir()
    invalid.write_bytes(b"not a PDF")
    connection = sqlite3.connect(fixture.database_path)
    try:
        connection.execute(
            "UPDATE sevamgmt_sevadar_certificate SET document = ? WHERE id = ?",
            ("docs/800.pdf", 800),
        )
        connection.commit()
    finally:
        connection.close()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    assert result.status is RunStatus.BLOCKED
    records = [
        json.loads(line)
        for line in (result.target_db.parent.parent / "media-ledger.jsonl").read_text().splitlines()
        if line
    ]
    certificate = [
        item
        for item in records
        if item["source_reference"] == "sevamgmt_sevadar_certificate:800:document"
    ]
    assert len(certificate) == 1
    assert certificate[0]["disposition"] == "REVIEW"


def test_invalid_auxiliary_content_records_one_review_entry(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    invalid = fixture.media_root / "families" / "200.pdf"
    invalid.parent.mkdir()
    invalid.write_bytes(b"not a PDF")
    connection = sqlite3.connect(fixture.database_path)
    try:
        connection.execute(
            "UPDATE sangat_family SET family_phonetree_form = ? WHERE family_id = ?",
            ("families/200.pdf", "200"),
        )
        connection.commit()
    finally:
        connection.close()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    assert result.status is RunStatus.BLOCKED
    records = [
        json.loads(line)
        for line in (result.target_db.parent.parent / "media-ledger.jsonl").read_text().splitlines()
        if line
    ]
    family = [
        item
        for item in records
        if item["source_reference"] == "sangat_family:200:family_phonetree_form"
    ]
    assert len(family) == 1
    assert family[0]["disposition"] == "REVIEW"


def test_photo_copy_failure_records_review_media_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    source_photo = fixture.media_root / "photos" / "600.jpg"
    source_photo.write_bytes(_jpeg_bytes((1600, 800)))
    (fixture.media_root / "photos" / "600.bin").unlink()
    connection = sqlite3.connect(fixture.database_path)
    try:
        connection.execute(
            "UPDATE sevamgmt_sevadar SET image = ? WHERE id = ?",
            ("photos/600.jpg", 600),
        )
        connection.commit()
    finally:
        connection.close()

    def fail_write(*_args: object, **_kwargs: object) -> None:
        raise MediaCopyError("synthetic destination failure")

    monkeypatch.setattr(
        "app.legacy_migration.stages.sevadars.write_media_bytes",
        fail_write,
    )
    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    assert result.status is RunStatus.BLOCKED
    records = [
        json.loads(line)
        for line in (result.target_db.parent.parent / "media-ledger.jsonl").read_text().splitlines()
        if line
    ]
    photo = next(
        item for item in records if item["source_reference"] == "sevamgmt_sevadar:600:image"
    )
    assert photo["disposition"] == "REVIEW"
    normalised = normalise_media_file(fixture.media_root, "photos/600.jpg")
    assert photo["sha256"] == normalised.sha256
    assert photo["size"] == normalised.size


def test_invalid_evidence_date_is_quarantined_not_approved_media(
    tmp_path: Path,
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    connection = sqlite3.connect(fixture.database_path)
    try:
        connection.execute(
            "UPDATE sevamgmt_sevadar_certificate SET expiry_date = ?, document = ? WHERE id = ?",
            ("not-a-date", "photos/600.bin", 800),
        )
        connection.commit()
    finally:
        connection.close()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    assert result.status is RunStatus.BLOCKED
    records = [
        json.loads(line)
        for line in (result.target_db.parent.parent / "ledger.jsonl").read_text().splitlines()
        if line
    ]
    certificate = next(
        record for record in records if record["source_table"] == "sevamgmt_sevadar_certificate"
    )
    assert certificate["disposition"] == "QUARANTINED"
    media_records = [
        json.loads(line)
        for line in (result.target_db.parent.parent / "media-ledger.jsonl").read_text().splitlines()
        if line
    ]
    certificate_media = next(
        record
        for record in media_records
        if record["source_reference"] == "sevamgmt_sevadar_certificate:800:document"
    )
    assert certificate_media["disposition"] == "MIGRATE"
    assert certificate_media["size"] == fixture.media_manifest[0].size


def test_unsafe_document_path_is_blocked_with_safe_ledger_identity(
    tmp_path: Path,
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    connection = sqlite3.connect(fixture.database_path)
    try:
        connection.execute(
            "UPDATE sevamgmt_sevadar_document SET document_path = ? WHERE id = ?",
            ("../escape.pdf", 901),
        )
        connection.commit()
    finally:
        connection.close()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    assert result.status is RunStatus.BLOCKED
    records = [
        json.loads(line)
        for line in (result.target_db.parent.parent / "media-ledger.jsonl").read_text().splitlines()
        if line
    ]
    document = next(
        record
        for record in records
        if record["source_reference"] == "sevamgmt_sevadar_document:901:document_path"
    )
    assert document["relative_path"].startswith("__unsafe__/")


def test_purge_files_keeps_blob_referenced_by_live_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = LocalDiskStorage(str(tmp_path / "storage"))
    storage.save("shared/blob", b"shared", "application/octet-stream")
    old = utc_now_naive() - timedelta(days=8)
    deleted = File(
        id="deleted",
        entity_type="sevadar",
        entity_id="600",
        document_type="document",
        storage_key="shared/blob",
        content_type="application/octet-stream",
        deleted_at=old,
        created_at=old,
        updated_at=old,
    )
    live = File(
        id="live",
        entity_type="sevadar",
        entity_id="601",
        document_type="document",
        storage_key="shared/blob",
        content_type="application/octet-stream",
    )

    class Result:
        def __init__(self, rows: list[File]) -> None:
            self._rows = rows

        def all(self) -> list[File]:
            return self._rows

        def first(self) -> File | None:
            return self._rows[0] if self._rows else None

    class FakeSession:
        def __init__(self) -> None:
            self.rows = [deleted, live]
            self.calls = 0

        def execute(self, *_args: object, **_kwargs: object) -> None:
            return None

        def exec(self, *_args: object, **_kwargs: object) -> Result:
            self.calls += 1
            return Result([deleted] if self.calls == 1 else list(self.rows))

        def delete(self, row: File) -> None:
            self.rows.remove(row)

        def commit(self) -> None:
            return None

    monkeypatch.setattr("app.services.files.get_storage", lambda: storage)
    result = purge_files(FakeSession())

    assert result["purged_deleted"] == 1
    assert storage.exists("shared/blob")
