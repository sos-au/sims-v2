"""Focused tests for encrypted retired-data archives."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import zipfile
from contextlib import closing
from pathlib import Path

import pytest
import pyzipper

from app.legacy_migration import archive as archive_module
from app.legacy_migration.archive import (
    ArchiveError,
    ArchiveVerificationError,
    _safe_internal_name,
    collect_retired_data,
    create_archive,
    verify_archive,
)
from app.legacy_migration.ledger import DispositionLedger, LedgerEntry
from app.legacy_migration.types import Disposition, SourceRef
from tests.helpers.legacy_database import build_legacy_database

pytestmark = [pytest.mark.unit, pytest.mark.migration, pytest.mark.security]


def _password(path: Path, value: bytes = b"test-passphrase") -> Path:
    path.write_bytes(value)
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return path


def test_archive_contains_retired_counts_and_no_session_secret(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    password = _password(tmp_path / "passphrase")
    with closing(sqlite3.connect(fixture.database_path)) as source:
        archive = create_archive(
            source, tmp_path / "retired.zip", password, media_root=fixture.media_root
        )
    manifest = verify_archive(archive, password)
    assert manifest["counts"]["sevamgmt_sevadar_availability"] == 1
    assert manifest["counts"]["sevamgmt_skill"] == 1
    assert manifest["counts"]["sevamgmt_sevadar_skills"] == 1
    assert manifest["counts"]["configmgmt_dataimport"] == 1
    assert manifest["counts"]["django_session"] == 1
    with zipfile.ZipFile(archive) as plain_zip, pytest.raises(RuntimeError):
        plain_zip.read("payload.tar")


def test_session_jsonl_is_digest_only(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with closing(sqlite3.connect(fixture.database_path)) as source:
        files, _ = collect_retired_data(source, media_root=fixture.media_root)
    session = files["session_digests.jsonl"].decode()
    assert "encoded-synthetic-session" not in session
    assert "synthetic-session" not in session
    record = json.loads(session)
    assert set(record) == {"source_table", "count", "row_digests", "disposition"}
    assert record["disposition"] == "SECURITY_RETIRED"


def test_wrong_password_and_tampering_fail(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    password = _password(tmp_path / "passphrase")
    with closing(sqlite3.connect(fixture.database_path)) as source:
        archive = create_archive(
            source, tmp_path / "retired.zip", password, media_root=fixture.media_root
        )
    wrong = _password(tmp_path / "wrong", b"wrong")
    with pytest.raises(ArchiveVerificationError):
        verify_archive(archive, wrong)
    tampered = tmp_path / "tampered.zip"
    data = bytearray(archive.read_bytes())
    with zipfile.ZipFile(archive) as plain_zip:
        payload_info = plain_zip.getinfo("payload.tar")
        offset = (
            payload_info.header_offset
            + 30
            + len(payload_info.filename.encode())
            + len(payload_info.extra)
            + 8
        )
    data[offset] ^= 1
    tampered.write_bytes(data)
    with pytest.raises(ArchiveVerificationError):
        verify_archive(tampered, password)


@pytest.mark.parametrize("kind", ["missing", "empty", "world", "symlink"])
def test_passphrase_file_policy(tmp_path: Path, kind: str) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    path = tmp_path / "passphrase"
    if kind == "missing":
        pass
    elif kind == "empty":
        _password(path, b"")
    elif kind == "world":
        path.write_bytes(b"secret")
        path.chmod(0o644)
    else:
        target = _password(tmp_path / "real")
        path.symlink_to(target)
    with closing(sqlite3.connect(fixture.database_path)) as source, pytest.raises(ArchiveError):
        create_archive(source, tmp_path / "retired.zip", path, media_root=fixture.media_root)
    assert not (tmp_path / "retired.zip").exists()
    assert not tuple(tmp_path.glob(".retired.zip.*"))


def test_unsafe_paths_and_bounded_extraction_are_rejected(tmp_path: Path) -> None:
    for name in ("../escape", "/absolute", "nested\\escape"):
        with pytest.raises(ArchiveError):
            _safe_internal_name(name)
    fixture = build_legacy_database(tmp_path / "source")
    password = _password(tmp_path / "passphrase")
    with closing(sqlite3.connect(fixture.database_path)) as source:
        archive = create_archive(
            source, tmp_path / "retired.zip", password, media_root=fixture.media_root
        )
    with pytest.raises(ArchiveVerificationError):
        verify_archive(archive, password, max_total_bytes=1)
    destination = tmp_path / "extract"
    verify_archive(archive, password, extract_to=destination)
    assert destination.is_dir()
    assert all(not child.is_symlink() for child in destination.rglob("*"))


def test_data_import_artefact_bytes_are_included(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    (fixture.media_root / "synthetic.csv").write_bytes(b"row\n")
    with closing(sqlite3.connect(fixture.database_path)) as source:
        files, metadata = collect_retired_data(source, media_root=fixture.media_root)
    assert metadata["artefact_bytes"] == 4
    assert any(name.startswith("artefacts/") for name in files)
    imports = files["retired_imports.jsonl"].decode()
    assert '"status":"INCLUDED"' in imports


def test_unsafe_data_import_reference_is_retained_without_file_access(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    unsafe_reference = "/outside/source-media/import.csv"
    with closing(sqlite3.connect(fixture.database_path)) as source:
        source.execute(
            "UPDATE configmgmt_dataimport SET input_file = ? WHERE id = 1600",
            (unsafe_reference,),
        )
        source.commit()
        files, metadata = collect_retired_data(source, media_root=fixture.media_root)
    imports = json.loads(files["retired_imports.jsonl"].decode())
    input_reference = next(item for item in imports["artefacts"] if item["field"] == "input_file")
    assert input_reference == {
        "field": "input_file",
        "reference": unsafe_reference,
        "status": "MISSING",
    }
    archive_module._revalidate_cached_artefact(
        fixture.media_root,
        unsafe_reference,
        input_reference,
        None,
    )


def test_same_size_artefact_mutation_with_restored_mtime_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media_root = tmp_path / "media"
    media_root.mkdir()
    artefact = media_root / "synthetic.csv"
    artefact.write_bytes(b"row\n")
    real_read = os.read
    mutated = False

    def read_and_mutate(descriptor: int, size: int) -> bytes:
        nonlocal mutated
        data = real_read(descriptor, size)
        if data and not mutated:
            mutated = True
            original = artefact.stat()
            artefact.write_bytes(b"ROW\n")
            os.utime(
                artefact,
                ns=(original.st_atime_ns, original.st_mtime_ns),
                follow_symlinks=False,
            )
        return data

    monkeypatch.setattr(archive_module.os, "read", read_and_mutate)
    with pytest.raises(ArchiveError, match="changed while it was read"):
        archive_module._artefact_bytes(media_root, "synthetic.csv")


def test_duplicate_artefact_reference_is_revalidated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    artefact = fixture.media_root / "synthetic.csv"
    artefact.write_bytes(b"row\n")
    with closing(sqlite3.connect(fixture.database_path)) as source:
        columns = [row[1] for row in source.execute("PRAGMA table_info(configmgmt_dataimport)")]
        values = list(
            source.execute("SELECT * FROM configmgmt_dataimport WHERE id = 1600").fetchone()
        )
        values[columns.index("id")] = 1601
        placeholders = ",".join("?" for _ in values)
        source.execute(
            f"INSERT INTO configmgmt_dataimport ({','.join(columns)}) VALUES ({placeholders})",
            values,
        )
        source.commit()
        real_revalidate = archive_module._revalidate_cached_artefact

        def mutate_before_revalidation(
            root: Path, relative: object, reference: object, token: object
        ) -> None:
            artefact.write_bytes(b"changed\n")
            real_revalidate(root, relative, reference, token)

        monkeypatch.setattr(
            archive_module,
            "_revalidate_cached_artefact",
            mutate_before_revalidation,
        )
        with pytest.raises(ArchiveError, match="changed"):
            collect_retired_data(source, media_root=fixture.media_root)


def test_repeated_artefact_references_do_not_re_read_or_recharge(
    tmp_path: Path,
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    artefact = fixture.media_root / "synthetic.csv"
    artefact.write_bytes(b"row\n")
    with closing(sqlite3.connect(fixture.database_path)) as source:
        columns = [row[1] for row in source.execute("PRAGMA table_info(configmgmt_dataimport)")]
        values = list(
            source.execute("SELECT * FROM configmgmt_dataimport WHERE id = 1600").fetchone()
        )
        placeholders = ",".join("?" for _ in values)
        for row_id in range(1601, 1651):
            duplicate = values.copy()
            duplicate[columns.index("id")] = row_id
            source.execute(
                f"INSERT INTO configmgmt_dataimport ({','.join(columns)}) VALUES ({placeholders})",
                duplicate,
            )
        source.commit()
        _, metadata = collect_retired_data(
            source,
            media_root=fixture.media_root,
            max_total_artefact_bytes=4,
        )
    assert metadata["artefact_bytes"] == 4


def test_aggregate_artefact_bound_applies_before_read(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    (fixture.media_root / "synthetic.csv").write_bytes(b"row\n")
    with closing(sqlite3.connect(fixture.database_path)) as source, pytest.raises(ArchiveError):
        collect_retired_data(
            source,
            media_root=fixture.media_root,
            max_total_artefact_bytes=1,
        )


def test_existing_destination_is_not_removed_on_failure(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    destination = tmp_path / "retired.zip"
    destination.write_bytes(b"existing")
    password = _password(tmp_path / "passphrase")
    with closing(sqlite3.connect(fixture.database_path)) as source, pytest.raises(ArchiveError):
        create_archive(source, destination, password, media_root=fixture.media_root)
    assert destination.read_bytes() == b"existing"


def test_pending_ledger_failure_removes_archive_and_restores_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    password = _password(tmp_path / "passphrase")
    source_ref = SourceRef("legacy_table", 1, "a" * 64)
    ledger = DispositionLedger(expected_sources=[source_ref])
    entry = LedgerEntry(source_ref, Disposition.MIGRATE, target_ref="target/1")
    conflicting = LedgerEntry(source_ref, Disposition.MIGRATE, target_ref="target/2")
    pending = [(ledger, entry), (ledger, conflicting)]
    monkeypatch.setattr(
        archive_module,
        "collect_retired_data",
        lambda source, **kwargs: (
            {"retired_catalogue.jsonl": b"{}\n"},
            {
                "counts": {},
                "artefact_count": 0,
                "artefact_bytes": 0,
                "pending_ledger": pending,
            },
        ),
    )
    monkeypatch.setattr(archive_module, "verify_archive", lambda *args, **kwargs: {})
    with (
        closing(sqlite3.connect(":memory:")) as source,
        pytest.raises(ValueError, match="duplicate"),
    ):
        create_archive(source, tmp_path / "retired.zip", password)
    assert not (tmp_path / "retired.zip").exists()
    assert ledger.entries == ()
    assert tuple(ledger.iter_records()) == ()


def test_existing_row_field_archive_is_included_in_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    password = _password(tmp_path / "passphrase")
    source_ref = SourceRef("legacy_table", 1, "a" * 64)
    existing = LedgerEntry(source_ref, Disposition.MIGRATE, target_ref="target/1")
    ledger = DispositionLedger([existing], expected_sources=[source_ref])
    field_entry = LedgerEntry(
        SourceRef("legacy_table#archive_fields", "1", "b" * 64),
        Disposition.RETAIN,
        archive_ref="retired.zip",
        reason="retired data archive",
    )
    pending = [(ledger, ("field", field_entry))]
    metadata = {
        "counts": {},
        "artefact_count": 0,
        "artefact_bytes": 0,
        "pending_ledger": pending,
    }
    monkeypatch.setattr(
        archive_module,
        "collect_retired_data",
        lambda source, **kwargs: ({"retired_catalogue.jsonl": b"{}\n"}, metadata),
    )
    monkeypatch.setattr(archive_module, "verify_archive", lambda *args, **kwargs: {})
    with closing(sqlite3.connect(":memory:")) as source:
        archive = create_archive(source, tmp_path / "retired.zip", password)
    assert archive.is_file()
    assert ledger._field_entries == [field_entry]


def test_published_archive_recovers_ledger_after_process_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    password = _password(tmp_path / "passphrase")
    source_ref = SourceRef("legacy_table", 1, "a" * 64)
    first_ledger = DispositionLedger(expected_sources=[source_ref])
    entry = LedgerEntry(
        source_ref,
        Disposition.RETAIN,
        archive_ref="retired.zip",
        reason="retired data archive",
    )
    pending = [(first_ledger, entry)]
    metadata = {
        "counts": {},
        "artefact_count": 0,
        "artefact_bytes": 0,
        "pending_ledger": pending,
    }
    monkeypatch.setattr(
        archive_module,
        "collect_retired_data",
        lambda source, **kwargs: ({"retired_catalogue.jsonl": b"{}\n"}, metadata),
    )
    real_apply = archive_module._apply_pending_ledger
    real_manifest = archive_module._manifest
    manifest: dict[str, object] = {}

    def capture_manifest(*args: object, **kwargs: object) -> dict[str, object]:
        result = real_manifest(*args, **kwargs)
        manifest.update(result)
        return result

    monkeypatch.setattr(archive_module, "_manifest", capture_manifest)
    monkeypatch.setattr(archive_module, "verify_archive", lambda *args, **kwargs: {})

    class SimulatedProcessCrash(BaseException):
        pass

    def crash(*args: object, **kwargs: object) -> None:
        raise SimulatedProcessCrash

    monkeypatch.setattr(archive_module, "_apply_pending_ledger", crash)
    destination = tmp_path / "retired.zip"
    with closing(sqlite3.connect(":memory:")) as source, pytest.raises(SimulatedProcessCrash):
        create_archive(source, destination, password)
    assert destination.is_file()

    second_ledger = DispositionLedger([entry], expected_sources=[source_ref])
    metadata["pending_ledger"] = [
        (second_ledger, ("merge", source_ref, "retired.zip", "retired data archive"))
    ]
    monkeypatch.setattr(archive_module, "_apply_pending_ledger", real_apply)
    monkeypatch.setattr(archive_module, "verify_archive", lambda *args, **kwargs: manifest)
    with closing(sqlite3.connect(":memory:")) as source:
        assert create_archive(source, destination, password) == destination
    assert second_ledger.entries == (entry,)


def test_plaintext_zip_is_rejected(tmp_path: Path) -> None:
    password = _password(tmp_path / "passphrase")
    archive = tmp_path / "plain.zip"
    with zipfile.ZipFile(archive, "w") as plain:
        plain.writestr("manifest.json", b"{}")
        plain.writestr("payload.tar", b"")
    with pytest.raises(ArchiveVerificationError):
        verify_archive(archive, password)


def test_destination_parent_symlink_is_rejected(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    outside = tmp_path / "outside"
    outside.mkdir()
    linked = tmp_path / "linked"
    linked.symlink_to(outside, target_is_directory=True)
    password = _password(tmp_path / "passphrase")
    with closing(sqlite3.connect(fixture.database_path)) as source, pytest.raises(ArchiveError):
        create_archive(source, linked / "retired.zip", password, media_root=fixture.media_root)
    assert not (outside / "retired.zip").exists()


def test_passphrase_parent_symlink_is_rejected(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    outside = tmp_path / "outside"
    outside.mkdir()
    linked = tmp_path / "linked"
    linked.symlink_to(outside, target_is_directory=True)
    with closing(sqlite3.connect(fixture.database_path)) as source, pytest.raises(ArchiveError):
        create_archive(
            source,
            tmp_path / "retired.zip",
            linked / "passphrase",
            media_root=fixture.media_root,
        )


def test_media_root_symlink_is_rejected(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    linked = tmp_path / "linked-media"
    linked.symlink_to(fixture.media_root, target_is_directory=True)
    password = _password(tmp_path / "passphrase")
    with closing(sqlite3.connect(fixture.database_path)) as source, pytest.raises(ArchiveError):
        create_archive(source, tmp_path / "retired.zip", password, media_root=linked)


def test_fifo_passphrase_and_archive_paths_are_rejected(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    fifo = tmp_path / "archive.fifo"
    os.mkfifo(fifo, 0o600)
    password = _password(tmp_path / "passphrase")
    with closing(sqlite3.connect(fixture.database_path)) as source, pytest.raises(ArchiveError):
        create_archive(source, tmp_path / "retired.zip", fifo, media_root=fixture.media_root)
    with pytest.raises(ArchiveVerificationError):
        verify_archive(fifo, password)


def test_fifo_import_artefact_is_rejected(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    os.mkfifo(fixture.media_root / "synthetic.csv", 0o600)
    password = _password(tmp_path / "passphrase")
    with closing(sqlite3.connect(fixture.database_path)) as source, pytest.raises(ArchiveError):
        create_archive(source, tmp_path / "retired.zip", password, media_root=fixture.media_root)


def test_zip_member_bound_is_checked_before_member_reads(tmp_path: Path) -> None:
    archive = tmp_path / "too-many.zip"
    password = _password(tmp_path / "passphrase")
    with pyzipper.AESZipFile(archive, "w", encryption=pyzipper.WZ_AES) as encrypted:
        encrypted.setpassword(password.read_bytes())
        encrypted.writestr("manifest.json", b"")
        encrypted.writestr("payload.tar", b"")
        encrypted.writestr("extra", b"")
    with pytest.raises(ArchiveVerificationError):
        verify_archive(archive, password, max_members=2)


def test_archive_destination_inside_media_root_is_rejected(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    password = _password(tmp_path / "passphrase")
    with closing(sqlite3.connect(fixture.database_path)) as source, pytest.raises(ArchiveError):
        create_archive(
            source,
            fixture.media_root / "retired.zip",
            password,
            media_root=fixture.media_root,
        )
    traversal = (
        fixture.media_root.parent
        / fixture.media_root.name
        / ".."
        / fixture.media_root.name
        / "traversal.zip"
    )
    with closing(sqlite3.connect(fixture.database_path)) as source, pytest.raises(ArchiveError):
        create_archive(source, traversal, password, media_root=fixture.media_root)
