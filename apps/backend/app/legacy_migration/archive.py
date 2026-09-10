"""Collect and protect retired legacy records in one encrypted archive."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import shutil
import sqlite3
import stat
import tarfile
import tempfile
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path, PurePosixPath
from typing import Any

import pyzipper

from app.legacy_migration.ledger import LedgerEntry
from app.legacy_migration.media import (
    MediaCopyError,
    _open_source,
    canonical_media_ledger_path,
    safe_media_path,
)
from app.legacy_migration.source import iter_row_manifests
from app.legacy_migration.types import Disposition, SourceRef

ARCHIVE_VERSION = "legacy-retired-v1"
MANIFEST_NAME = "manifest.json"
PAYLOAD_NAME = "payload.tar"
DEFAULT_MAX_MEMBERS = 512
DEFAULT_MAX_TOTAL_BYTES = 256 * 1024 * 1024
DEFAULT_MAX_MEMBER_BYTES = 100 * 1024 * 1024
DEFAULT_MAX_ARTEFACT_BYTES = 100 * 1024 * 1024
RETIRED_TABLES = frozenset(
    {
        "sevamgmt_sevadar_availability",
        "sevamgmt_skill",
        "sevamgmt_sevadar_skills",
        "configmgmt_dataimport",
        "django_admin_log",
        "django_migrations",
    }
)
SESSION_TABLE = "django_session"
ARTEFACT_COLUMNS = ("input_file", "error_log", "info_log")
GENERIC_RECORD_NAMES = {
    "retired_catalogue.jsonl": (
        "sevamgmt_sevadar_availability",
        "sevamgmt_skill",
        "sevamgmt_sevadar_skills",
    ),
    "retired_imports.jsonl": ("configmgmt_dataimport",),
    "retired_history.jsonl": ("django_admin_log", "django_migrations"),
    "retired_fields.jsonl": (),
    "session_digests.jsonl": (SESSION_TABLE,),
}
FIELD_ARCHIVE_TABLES = frozenset(
    {
        "configmgmt_sotsuser",
        "configmgmt_sotsgroup",
        "configmgmt_sotsuser_groups",
        "configmgmt_sotsuser_user_permissions",
        "auth_group_permissions",
        "auth_permission",
        "django_content_type",
        "configmgmt_centre",
        "configmgmt_codes",
        "configmgmt_address",
        "sangat_person",
        "sangat_family",
        "sangat_family_member",
        "sevamgmt_sevadar",
        "sevamgmt_waitlist",
        "sevamgmt_sevadar_idcard",
        "sevamgmt_certificate",
        "sevamgmt_sevadar_certificate",
        "sevamgmt_sevadardoc",
        "sevamgmt_sevadar_document",
        "sevamgmt_event",
        "sevamgmt_seva_area_detail",
        "sevamgmt_seva",
    }
)


class ArchiveError(ValueError):
    """Raised when retired data cannot be archived or verified safely."""


class ArchiveVerificationError(ArchiveError):
    """Raised when an encrypted archive fails integrity or path checks."""


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, bytes):
        return {"encoding": "base64", "value": base64.b64encode(value).decode("ascii")}
    return str(value)


def _json_line(value: Mapping[str, Any]) -> bytes:
    return (
        json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("utf-8")


def _safe_internal_name(name: str) -> str:
    if not isinstance(name, str):
        raise ArchiveError(f"unsafe archive path: {name!r}")
    path = PurePosixPath(name)
    if (
        not name
        or path.is_absolute()
        or path.as_posix() != name
        or "\\" in name
        or ".." in path.parts
        or any(part in {"", "."} for part in path.parts)
    ):
        raise ArchiveError(f"unsafe archive path: {name!r}")
    return name


def _validate_positive(name: str, value: int) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ArchiveError(f"{name} must be a positive integer")


def _open_no_follow_file(path: Path) -> int:
    absolute = Path(path).absolute()
    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    parent_fd = os.open(absolute.anchor, directory_flags)
    try:
        for component in absolute.parent.parts[1:]:
            next_fd = os.open(component, directory_flags, dir_fd=parent_fd)
            os.close(parent_fd)
            parent_fd = next_fd
        return os.open(
            absolute.name,
            os.O_RDONLY
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NONBLOCK", 0),
            dir_fd=parent_fd,
        )
    finally:
        os.close(parent_fd)


def _open_no_follow_directory(path: Path) -> tuple[Path, int]:
    absolute = Path(path).absolute()
    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(absolute.anchor, directory_flags)
    try:
        for component in absolute.parts[1:]:
            next_descriptor = os.open(component, directory_flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = next_descriptor
    except Exception:
        os.close(descriptor)
        raise
    return absolute, descriptor


def _passphrase(path: Path) -> bytes:
    try:
        descriptor = _open_no_follow_file(path)
    except FileNotFoundError as error:
        raise ArchiveError("passphrase file is missing") from error
    except OSError as error:
        raise ArchiveError("passphrase file cannot be opened") from error
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise ArchiveError("passphrase file must be a regular file")
        if not info.st_mode & stat.S_IRUSR or info.st_mode & 0o077:
            raise ArchiveError("passphrase file must be owner-readable only")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(descriptor, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > 1024 * 1024:
                raise ArchiveError("passphrase file is too large")
            chunks.append(chunk)
        value = b"".join(chunks).strip()
    finally:
        os.close(descriptor)
    if not value:
        raise ArchiveError("passphrase file is empty")
    return value


def _row_manifest(
    source: sqlite3.Connection,
    table: str,
    batch_size: int = 256,
) -> Iterable[tuple[str | int, dict[str, Any], str]]:
    original_factory = source.row_factory
    if original_factory is None:
        source.row_factory = sqlite3.Row
    try:
        for item in iter_row_manifests(source, table, batch_size=batch_size):
            primary_key = item.primary_key
            if not isinstance(primary_key, (str, int)) or isinstance(primary_key, bool):
                raise ArchiveError(f"source primary key has unsupported type: {primary_key!r}")
            yield primary_key, dict(item.values), item.digest
    finally:
        source.row_factory = original_factory


def _record_for_row(
    table: str,
    primary_key: str | int,
    values: Mapping[str, Any],
    digest: str,
    columns: Iterable[str] | None = None,
    disposition: Disposition = Disposition.RETAIN,
) -> dict[str, Any]:
    selected = dict(values) if columns is None else {column: values[column] for column in columns}
    return {
        "source_table": table,
        "source_primary_key": primary_key,
        "source_row_hash": digest,
        "disposition": disposition.value,
        "values": {key: _json_value(value) for key, value in sorted(selected.items())},
    }


def _archive_field_columns(mapping_bundle: Any | None, table: str) -> tuple[str, ...]:
    if mapping_bundle is None:
        return ()
    contract = mapping_bundle.field_contract.get(table, {})
    return tuple(sorted(name for name, field in contract.items() if field.action == "archive"))


def _source_ref(table: str, primary_key: str | int, digest: str) -> SourceRef:
    if table == SESSION_TABLE:
        primary_key = hashlib.sha256(str(primary_key).encode("utf-8")).hexdigest()
    return SourceRef(table, primary_key, digest)


def _append_ledger(
    context: Any,
    table: str,
    primary_key: str | int,
    digest: str,
    archive_ref: str,
    reason: str,
    disposition: Disposition = Disposition.RETAIN,
    pending: list[tuple[Any, Any]] | None = None,
) -> None:
    ledger = getattr(context, "ledger", None)
    if ledger is None:
        return
    source_ref = _source_ref(table, primary_key, digest)
    contains = getattr(ledger, "contains", None)
    if contains is not None:
        existing = contains(source_ref)
    else:
        existing = (
            next(
                ledger.iter_records(
                    source_table=table,
                    source_primary_key=source_ref.source_primary_key,
                ),
                None,
            )
            is not None
        )
    if existing:
        merge = getattr(ledger, "merge_archive_ref", None)
        merged = merge(source_ref, archive_ref, reason) if pending is None and merge else False
        if pending is not None and merge is not None:
            pending.append((ledger, ("merge", source_ref, archive_ref, reason)))
            return
        if merged:
            return
        add_field = getattr(ledger, "add_field_entry", None)
        if add_field is not None:
            field_source = SourceRef(f"{table}#archive_fields", str(primary_key), digest)
            field_entry = LedgerEntry(
                field_source, Disposition.RETAIN, archive_ref=archive_ref, reason=reason
            )
            if pending is None:
                add_field(field_entry)
            else:
                pending.append((ledger, ("field", field_entry)))
        return
    entry = LedgerEntry(
        source_ref,
        disposition,
        archive_ref=archive_ref,
        reason=reason,
    )
    if pending is None:
        ledger.add_entry(entry)
    else:
        pending.append((ledger, entry))


def _artefact_bytes(
    media_root: Path | None,
    relative: Any,
    *,
    max_bytes: int = DEFAULT_MAX_ARTEFACT_BYTES,
) -> tuple[
    dict[str, Any],
    tuple[str, bytes] | None,
    tuple[int, int, int, int, int] | None,
]:
    clean = canonical_media_ledger_path(relative)
    if not clean:
        return {"reference": _json_value(relative), "status": "EMPTY"}, None, None
    if clean.startswith("__unsafe__/"):
        return (
            {
                "reference": _json_value(relative),
                "status": "MISSING",
            },
            None,
            None,
        )
    if media_root is None:
        raise ArchiveError("data-import artefact requires a source media root")
    try:
        root, root_descriptor = _open_no_follow_directory(media_root)
    except OSError as error:
        raise ArchiveError("source media root must be a real directory") from error
    relative_path = safe_media_path(clean)
    try:
        try:
            descriptor, before = _open_source(root_descriptor, relative_path)
        except FileNotFoundError:
            return {"reference": clean, "status": "MISSING"}, None, None
        except (OSError, MediaCopyError) as error:
            raise ArchiveError(f"data-import artefact cannot be opened: {clean}") from error
    finally:
        os.close(root_descriptor)
    try:
        if before.st_size > max_bytes:
            raise ArchiveError("data-import artefact exceeds bounded size")
        digest = hashlib.sha256()
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(descriptor, min(1024 * 1024, max_bytes - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ArchiveError("data-import artefact exceeds bounded size")
            digest.update(chunk)
            chunks.append(chunk)
        after = os.fstat(descriptor)
        if (
            after.st_dev,
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
        ) != (
            before.st_dev,
            before.st_ino,
            before.st_size,
            before.st_mtime_ns,
            before.st_ctime_ns,
        ):
            raise ArchiveError("data-import artefact changed while it was read")
    finally:
        os.close(descriptor)
    data = b"".join(chunks)
    value = digest.hexdigest()
    generic = f"artefacts/{value}.bin"
    token = (
        before.st_dev,
        before.st_ino,
        before.st_size,
        before.st_mtime_ns,
        before.st_ctime_ns,
    )
    return (
        {
            "reference": clean,
            "status": "INCLUDED",
            "sha256": value,
            "size": len(data),
            "archive_name": generic,
        },
        (generic, data),
        token,
    )


def _revalidate_cached_artefact(
    media_root: Path | None,
    relative: Any,
    reference: Mapping[str, Any],
    token: tuple[int, int, int, int, int] | None,
) -> None:
    clean = canonical_media_ledger_path(relative)
    if clean and clean.startswith("__unsafe__/") and reference.get("status") == "MISSING":
        return
    if media_root is None or not clean or clean.startswith("__unsafe__/"):
        raise ArchiveError("cached artefact reference is unsafe")
    try:
        _, root_descriptor = _open_no_follow_directory(media_root)
    except OSError as error:
        raise ArchiveError("cached source media root is unsafe") from error
    descriptor: int | None = None
    try:
        try:
            descriptor, before = _open_source(root_descriptor, safe_media_path(clean))
        except FileNotFoundError:
            if reference.get("status") == "MISSING":
                return
            raise ArchiveError("cached data-import artefact disappeared")
        except (OSError, MediaCopyError) as error:
            raise ArchiveError("cached data-import artefact cannot be opened") from error
        if reference.get("status") != "INCLUDED" or token is None:
            raise ArchiveError("cached data-import artefact appeared")
        after = os.fstat(descriptor)
        current = (
            before.st_dev,
            before.st_ino,
            before.st_size,
            before.st_mtime_ns,
            before.st_ctime_ns,
        )
        current_after = (
            after.st_dev,
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
        )
        if current != token or current_after != token or current != current_after:
            raise ArchiveError("cached data-import artefact changed")
    finally:
        if descriptor is not None:
            os.close(descriptor)
        os.close(root_descriptor)


def collect_retired_data(
    source: sqlite3.Connection,
    *,
    mapping_bundle: Any | None = None,
    media_root: Path | None = None,
    context: Any | None = None,
    max_artefact_bytes: int = DEFAULT_MAX_ARTEFACT_BYTES,
    max_total_artefact_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
) -> tuple[dict[str, bytes], dict[str, Any]]:
    """Collect canonical JSONL records and artefact bytes without source writes."""
    _validate_positive("max_artefact_bytes", max_artefact_bytes)
    _validate_positive("max_total_artefact_bytes", max_total_artefact_bytes)
    _validate_positive("max_total_bytes", max_total_bytes)
    if mapping_bundle is None:
        from app.legacy_migration.mappings import MappingBundle

        mapping_bundle = MappingBundle.load(source_connection=source)
    records: dict[str, list[dict[str, Any]]] = {name: [] for name in GENERIC_RECORD_NAMES}
    artefacts: dict[str, bytes] = {}
    pending_ledger: list[tuple[Any, Any]] = []
    counts: dict[str, int] = {}
    total_artefact_bytes = 0
    artefact_cache: dict[
        str,
        tuple[
            dict[str, Any],
            tuple[str, bytes] | None,
            tuple[int, int, int, int, int] | None,
        ],
    ] = {}
    table_specs = (
        ("sevamgmt_sevadar_availability", "retired_catalogue.jsonl"),
        ("sevamgmt_skill", "retired_catalogue.jsonl"),
        ("sevamgmt_sevadar_skills", "retired_catalogue.jsonl"),
        ("configmgmt_dataimport", "retired_imports.jsonl"),
        ("django_admin_log", "retired_history.jsonl"),
        ("django_migrations", "retired_history.jsonl"),
    )
    total_record_bytes = 0

    def append_record(target: str, record: dict[str, Any]) -> None:
        nonlocal total_record_bytes
        total_record_bytes += len(_json_line(record))
        if total_record_bytes > max_total_bytes:
            raise ArchiveError("retired archive exceeds bounded size")
        records[target].append(record)

    for table, target in table_specs:
        counts[table] = 0
        for row_key, values, digest in _row_manifest(source, table):
            counts[table] += 1
            extra: dict[str, Any] = {}
            if table == "configmgmt_dataimport":
                references = []
                for column in ARTEFACT_COLUMNS:
                    remaining = min(
                        max_total_artefact_bytes - total_artefact_bytes,
                        max_total_bytes - total_record_bytes - total_artefact_bytes,
                    )
                    reference_value = canonical_media_ledger_path(values.get(column))
                    cached = artefact_cache.get(reference_value) if reference_value else None
                    if cached is not None:
                        _revalidate_cached_artefact(
                            media_root, values.get(column), cached[0], cached[2]
                        )
                        reference, blob = cached[:2]
                    else:
                        if reference_value and remaining <= 0:
                            raise ArchiveError("data-import artefacts exceed bounded size")
                        reference, blob, token = _artefact_bytes(
                            media_root,
                            values.get(column),
                            max_bytes=min(max_artefact_bytes, remaining)
                            if reference_value
                            else max_artefact_bytes,
                        )
                        if reference_value:
                            artefact_cache[reference_value] = (reference, blob, token)
                    references.append({"field": column, **reference})
                    if blob is not None:
                        name, data = blob
                        if name in artefacts and artefacts[name] != data:
                            raise ArchiveError("artefact digest collision")
                        if name not in artefacts:
                            if total_artefact_bytes + len(data) > max_total_artefact_bytes:
                                raise ArchiveError("data-import artefacts exceed bounded size")
                            total_artefact_bytes += len(data)
                            artefacts[name] = data
                extra["artefacts"] = references
            append_record(target, _record_for_row(table, row_key, values, digest) | extra)
            _append_ledger(
                context,
                table,
                row_key,
                digest,
                target,
                "retired data archive",
                pending=pending_ledger,
            )
    session_digests: list[str] = []
    session_rows: list[tuple[str | int, str]] = []
    for row_key, _, digest in _row_manifest(source, SESSION_TABLE):
        session_digests.append(digest)
        session_rows.append((row_key, digest))
    counts[SESSION_TABLE] = len(session_rows)
    append_record(
        "session_digests.jsonl",
        {
            "source_table": SESSION_TABLE,
            "count": len(session_rows),
            "row_digests": session_digests,
            "disposition": Disposition.SECURITY_RETIRED.value,
        },
    )
    for row_key, digest in session_rows:
        _append_ledger(
            context,
            SESSION_TABLE,
            row_key,
            digest,
            "session_digests.jsonl",
            "session secrets security-retired; digest only",
            Disposition.SECURITY_RETIRED,
            pending=pending_ledger,
        )
    specs = (
        (table, key)
        for table, key in (
            ("configmgmt_sotsuser", "id"),
            ("configmgmt_sotsgroup", "group_ptr_id"),
            ("configmgmt_sotsuser_groups", "id"),
            ("configmgmt_sotsuser_user_permissions", "id"),
            ("auth_group_permissions", "id"),
            ("auth_permission", "id"),
            ("django_content_type", "id"),
            ("configmgmt_centre", "centre_id"),
            ("configmgmt_address", "address_id"),
            ("configmgmt_codes", "field_value"),
            ("sangat_person", "id"),
            ("sangat_family", "family_id"),
            ("sangat_family_member", "id"),
            ("sevamgmt_sevadar", "id"),
            ("sevamgmt_sevadar_idcard", "id"),
            ("sevamgmt_waitlist", "id"),
            ("sevamgmt_certificate", "id"),
            ("sevamgmt_sevadar_certificate", "id"),
            ("sevamgmt_sevadardoc", "id"),
            ("sevamgmt_sevadar_document", "id"),
            ("sevamgmt_event", "id"),
            ("sevamgmt_seva_area_detail", "id"),
            ("sevamgmt_seva", "id"),
        )
    )
    for table, _ in specs:
        columns = _archive_field_columns(mapping_bundle, table)
        if not columns:
            continue
        for row_key, values, digest in _row_manifest(source, table):
            append_record(
                "retired_fields.jsonl",
                _record_for_row(table, row_key, values, digest, columns),
            )
            _append_ledger(
                context,
                table,
                row_key,
                digest,
                "retired_fields.jsonl",
                "approved retired field archive",
                pending=pending_ledger,
            )
    counts["retired_fields"] = len(records["retired_fields.jsonl"])
    files = {name: b"".join(_json_line(item) for item in items) for name, items in records.items()}
    files.update(artefacts)
    return files, {
        "counts": counts,
        "artefact_bytes": total_artefact_bytes,
        "artefact_count": len(artefacts),
        "pending_ledger": pending_ledger,
    }


class _HashWriter:
    def __init__(self) -> None:
        self.digest = hashlib.sha256()
        self.size = 0

    def write(self, data: bytes) -> int:
        self.digest.update(data)
        self.size += len(data)
        return len(data)

    def flush(self) -> None:
        return None


def _write_tar(files: Mapping[str, bytes], output: Any) -> None:
    with tarfile.open(fileobj=output, mode="w|") as archive:
        for name in sorted(files):
            _safe_internal_name(name)
            info = tarfile.TarInfo(name)
            info.size = len(files[name])
            info.mode, info.uid, info.gid = 0o400, 0, 0
            info.uname, info.gname, info.mtime = "", "", 0
            archive.addfile(info, io.BytesIO(files[name]))


def _tar_digest(files: Mapping[str, bytes]) -> tuple[str, int]:
    output = _HashWriter()
    _write_tar(files, output)
    return output.digest.hexdigest(), output.size


def _manifest(
    payload_digest: str,
    payload_size: int,
    files: Mapping[str, bytes],
    metadata: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "format": ARCHIVE_VERSION,
        "payload_name": PAYLOAD_NAME,
        "payload_sha256": payload_digest,
        "payload_size": payload_size,
        "members": [
            {"name": name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
            for name, data in sorted(files.items())
        ],
        "counts": dict(metadata["counts"]),
        "artefact_count": metadata["artefact_count"],
        "artefact_bytes": metadata["artefact_bytes"],
        "pending_ledger_sha256": _pending_ledger_digest(metadata["pending_ledger"]),
    }


def _zip_info(name: str) -> pyzipper.ZipInfo:
    info = pyzipper.AESZipFile.zipinfo_cls(name)
    info.date_time = (1980, 1, 1, 0, 0, 0)
    info.create_system = 3
    info.external_attr = 0o400 << 16
    info.compress_type = pyzipper.ZIP_DEFLATED
    return info


def _pending_ledger_digest(pending: Iterable[tuple[Any, Any]]) -> str:
    records: list[dict[str, Any]] = []
    for _, entry in pending:
        if isinstance(entry, LedgerEntry):
            source = entry.source
            archive_ref = entry.archive_ref
            reason = entry.reason
        elif len(entry) == 2 and entry[0] == "field" and isinstance(entry[1], LedgerEntry):
            field_entry = entry[1]
            source = field_entry.source
            archive_ref = field_entry.archive_ref
            reason = field_entry.reason
        else:
            _, source, archive_ref, reason = entry
        records.append(
            {
                "source_table": source.source_table.removesuffix("#archive_fields"),
                "source_primary_key": str(source.source_primary_key),
                "source_row_hash": source.source_row_hash,
                "archive_ref": archive_ref,
                "reason": reason,
            }
        )
    return hashlib.sha256(_json_line({"pending_ledger": records})).hexdigest()


def _apply_pending_ledger(pending: Iterable[tuple[Any, Any]]) -> None:
    pending_entries: dict[tuple[int, SourceRef], LedgerEntry] = {}
    for ledger, entry in pending:
        if isinstance(entry, LedgerEntry):
            key = (id(ledger), entry.source)
            previous = pending_entries.get(key)
            if previous is not None:
                if previous == entry:
                    continue
                ledger.add_entry(entry)
                continue
            pending_entries[key] = entry
            contains = getattr(ledger, "contains", None)
            if contains is None:
                if entry not in getattr(ledger, "entries", ()):
                    ledger.add_entry(entry)
                continue
            if not contains(entry.source):
                ledger.add_entry(entry)
                continue
            existing = next(
                ledger.iter_records(
                    source_table=entry.source.source_table,
                    source_primary_key=entry.source.source_primary_key,
                ),
                None,
            )
            if existing != entry.record():
                ledger.add_entry(entry)
            continue
        if entry[0] != "merge":
            ledger.add_field_entry(entry[1])
            continue
        _, source_ref, archive_ref, reason = entry
        merged = ledger.merge_archive_ref(source_ref, archive_ref, reason)
        if not merged and hasattr(ledger, "add_field_entry"):
            ledger.add_field_entry(
                LedgerEntry(
                    SourceRef(
                        f"{source_ref.source_table}#archive_fields",
                        str(source_ref.source_primary_key),
                        source_ref.source_row_hash,
                    ),
                    Disposition.RETAIN,
                    archive_ref=archive_ref,
                    reason=reason,
                )
            )


def _open_destination_parent(path: Path) -> tuple[Path, int]:
    destination = Path(path).absolute()
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(destination.anchor, flags)
    try:
        for component in destination.parent.parts[1:]:
            try:
                next_descriptor = os.open(component, flags, dir_fd=descriptor)
            except FileNotFoundError:
                os.mkdir(component, mode=0o700, dir_fd=descriptor)
                next_descriptor = os.open(component, flags, dir_fd=descriptor)
                os.fsync(descriptor)
            os.close(descriptor)
            descriptor = next_descriptor
        return destination, descriptor
    except Exception:
        os.close(descriptor)
        raise


def create_archive(
    source: sqlite3.Connection,
    destination: Path,
    passphrase_file: Path,
    *,
    mapping_bundle: Any | None = None,
    media_root: Path | None = None,
    context: Any | None = None,
    max_members: int = DEFAULT_MAX_MEMBERS,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
    max_member_bytes: int = DEFAULT_MAX_MEMBER_BYTES,
    max_artefact_bytes: int = DEFAULT_MAX_ARTEFACT_BYTES,
    max_total_artefact_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
) -> Path:
    """Create an AES-256 encrypted archive atomically and remove plaintext staging."""
    _validate_positive("max_members", max_members)
    _validate_positive("max_member_bytes", max_member_bytes)
    _validate_positive("max_total_bytes", max_total_bytes)
    _validate_positive("max_artefact_bytes", max_artefact_bytes)
    _validate_positive("max_total_artefact_bytes", max_total_artefact_bytes)
    password = _passphrase(passphrase_file)
    destination = Path(os.path.normpath(Path(destination).absolute()))
    if media_root is not None:
        media_path = Path(os.path.normpath(Path(media_root).absolute()))
        try:
            destination.relative_to(media_path)
        except ValueError:
            pass
        else:
            raise ArchiveError("archive destination cannot be inside source media root")
    try:
        destination, destination_parent_fd = _open_destination_parent(destination)
    except OSError as error:
        raise ArchiveError("archive destination parent is unsafe") from error
    temp_root: Path | None = None
    published = False
    transactions: list[tuple[Any, int]] = []
    try:
        temp_root = Path(tempfile.mkdtemp(prefix=f".{destination.name}.", dir=destination.parent))
        temporary = temp_root / destination.name
        files, metadata = collect_retired_data(
            source,
            mapping_bundle=mapping_bundle,
            media_root=media_root,
            context=context,
            max_artefact_bytes=max_artefact_bytes,
            max_total_artefact_bytes=max_total_artefact_bytes,
            max_total_bytes=max_total_bytes,
        )
        payload_digest, payload_size = _tar_digest(files)
        if payload_size > max_total_bytes:
            raise ArchiveError("retired archive payload exceeds bounded size")
        manifest = _manifest(payload_digest, payload_size, files, metadata)
        if os.path.lexists(destination):
            existing_manifest = verify_archive(
                destination,
                passphrase_file,
                max_members=max_members,
                max_total_bytes=max_total_bytes,
                max_member_bytes=max_member_bytes,
            )
            if (
                existing_manifest.get("payload_sha256") != payload_digest
                or existing_manifest.get("pending_ledger_sha256")
                != manifest["pending_ledger_sha256"]
            ):
                raise ArchiveError("existing archive does not match retired source")
            for ledger, _ in metadata["pending_ledger"]:
                if any(existing is ledger for existing, _ in transactions):
                    continue
                begin = getattr(ledger, "begin_archive_transaction", None)
                if begin is not None:
                    transactions.append((ledger, begin()))
            _apply_pending_ledger(metadata["pending_ledger"])
            for ledger, _ in transactions:
                commit = getattr(ledger, "commit_archive_transaction", None)
                if commit is not None:
                    commit()
            return destination
        with pyzipper.AESZipFile(
            temporary,
            "w",
            compression=pyzipper.ZIP_DEFLATED,
            encryption=pyzipper.WZ_AES,
        ) as archive:
            archive.setpassword(password)
            archive.writestr(_zip_info(MANIFEST_NAME), _json_line(manifest))
            with archive.open(_zip_info(PAYLOAD_NAME), "w") as encrypted_payload:
                _write_tar(files, encrypted_payload)
        os.chmod(temporary, 0o400)
        descriptor = os.open(temporary, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        verify_archive(
            temporary,
            passphrase_file,
            max_members=max_members,
            max_total_bytes=max_total_bytes,
            max_member_bytes=max_member_bytes,
        )
        try:
            os.link(
                temporary,
                destination.name,
                dst_dir_fd=destination_parent_fd,
                follow_symlinks=False,
            )
        except FileExistsError as error:
            raise ArchiveError("archive destination appeared during publication") from error
        published = True
        os.unlink(temporary)
        os.fsync(destination_parent_fd)
        for ledger, _ in metadata["pending_ledger"]:
            if any(existing is ledger for existing, _ in transactions):
                continue
            begin = getattr(ledger, "begin_archive_transaction", None)
            if begin is not None:
                transactions.append((ledger, begin()))
        _apply_pending_ledger(metadata["pending_ledger"])
        for ledger, _ in transactions:
            commit = getattr(ledger, "commit_archive_transaction", None)
            if commit is not None:
                commit()
        return destination
    except Exception:
        rollback_error: Exception | None = None
        for ledger, field_count in reversed(transactions):
            rollback = getattr(ledger, "rollback_archive_transaction", None)
            if rollback is not None:
                try:
                    rollback(field_count)
                except Exception as error:
                    rollback_error = error
        publication_error: Exception | None = None
        if published:
            try:
                os.unlink(destination.name, dir_fd=destination_parent_fd)
                os.fsync(destination_parent_fd)
            except Exception as error:
                publication_error = error
        if rollback_error is not None:
            raise ArchiveError(
                f"archive ledger rollback failed: {rollback_error}"
            ) from rollback_error
        if publication_error is not None:
            raise ArchiveError(
                f"archive rollback failed: {publication_error}"
            ) from publication_error
        raise
    finally:
        if temp_root is not None:
            shutil.rmtree(temp_root, ignore_errors=True)
        os.close(destination_parent_fd)


def _open_extraction_root(root: Path) -> tuple[Path, int]:
    absolute = Path(root).absolute()
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    parent_fd = os.open(absolute.anchor, flags)
    try:
        for component in absolute.parts[1:-1]:
            next_fd = os.open(component, flags, dir_fd=parent_fd)
            os.close(parent_fd)
            parent_fd = next_fd
        os.mkdir(absolute.name, mode=0o700, dir_fd=parent_fd)
        root_fd = os.open(absolute.name, flags, dir_fd=parent_fd)
    finally:
        os.close(parent_fd)
    return absolute, root_fd


def _extract_safely(root: Path, files: Mapping[str, bytes]) -> None:
    root, root_fd = _open_extraction_root(root)
    try:
        for name, data in files.items():
            components = name.split("/")
            directory_fd = root_fd
            opened: list[int] = []
            try:
                for component in components[:-1]:
                    try:
                        os.mkdir(component, mode=0o700, dir_fd=directory_fd)
                    except FileExistsError:
                        pass
                    next_fd = os.open(
                        component,
                        os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
                        dir_fd=directory_fd,
                    )
                    opened.append(next_fd)
                    directory_fd = next_fd
                descriptor = os.open(
                    components[-1],
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                    0o400,
                    dir_fd=directory_fd,
                )
                try:
                    offset = 0
                    while offset < len(data):
                        offset += os.write(descriptor, data[offset:])
                    os.fsync(descriptor)
                    os.fchmod(descriptor, 0o400)
                finally:
                    os.close(descriptor)
            finally:
                for descriptor in reversed(opened):
                    os.close(descriptor)
        os.fsync(root_fd)
    except Exception:
        shutil.rmtree(root, ignore_errors=True)
        raise
    finally:
        os.close(root_fd)


def _validate_encrypted_info(info: pyzipper.ZipInfo, limit: int) -> None:
    if (
        info.flag_bits & 0x1 == 0
        or getattr(info, "wz_aes_version", None) not in (1, 2)
        or getattr(info, "wz_aes_vendor_id", None) != b"AE"
        or getattr(info, "wz_aes_strength", None) != 3
    ):
        raise ArchiveVerificationError("archive member is not WinZip AES-256 encrypted")
    if info.file_size > limit:
        raise ArchiveVerificationError("archive member exceeds bounded size")


def _read_encrypted(archive: pyzipper.AESZipFile, name: str, password: bytes, limit: int) -> bytes:
    info = archive.getinfo(name)
    _validate_encrypted_info(info, limit)
    with archive.open(name, "r", pwd=password) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ArchiveVerificationError("archive member exceeds bounded size")
    if len(data) != info.file_size:
        raise ArchiveVerificationError("archive member size changed during read")
    return data


def _stream_encrypted(
    archive: pyzipper.AESZipFile,
    name: str,
    password: bytes,
    output: Any,
    limit: int,
) -> tuple[str, int]:
    info = archive.getinfo(name)
    _validate_encrypted_info(info, limit)
    digest = hashlib.sha256()
    total = 0
    with archive.open(name, "r", pwd=password) as stream:
        while True:
            chunk = stream.read(min(1024 * 1024, limit - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise ArchiveVerificationError("archive member exceeds bounded size")
            digest.update(chunk)
            output.write(chunk)
    if total != info.file_size:
        raise ArchiveVerificationError("archive member size changed during read")
    return digest.hexdigest(), total


def _is_digest(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(char in "0123456789abcdef" for char in value)
    )


def _validate_archived_record(
    record: Any,
    allowed_tables: set[str],
    *,
    import_record: bool = False,
) -> str:
    if not isinstance(record, dict):
        raise ArchiveVerificationError("archive record is invalid")
    required = {"source_table", "source_primary_key", "source_row_hash", "disposition", "values"}
    expected = required | {"artefacts"} if import_record else required
    if set(record) != expected:
        raise ArchiveVerificationError("archive record schema is invalid")
    table = record["source_table"]
    primary_key = record["source_primary_key"]
    if (
        not isinstance(table, str)
        or table not in allowed_tables
        or (not isinstance(primary_key, (str, int)) or isinstance(primary_key, bool))
        or not _is_digest(record["source_row_hash"])
        or record["disposition"] != Disposition.RETAIN.value
        or not isinstance(record["values"], dict)
        or any(not isinstance(key, str) for key in record["values"])
    ):
        raise ArchiveVerificationError("archive record fields are invalid")
    if not import_record:
        return table
    artefacts = record["artefacts"]
    if not isinstance(artefacts, list) or len(artefacts) != len(ARTEFACT_COLUMNS):
        raise ArchiveVerificationError("archive artefact references are invalid")
    fields: set[str] = set()
    for reference in artefacts:
        if not isinstance(reference, dict):
            raise ArchiveVerificationError("archive artefact reference is invalid")
        field = reference.get("field")
        status = reference.get("status")
        base = {"field", "reference", "status"}
        if (
            not isinstance(field, str)
            or field not in ARTEFACT_COLUMNS
            or field in fields
            or not isinstance(status, str)
        ):
            raise ArchiveVerificationError("archive artefact reference fields are invalid")
        fields.add(field)
        if status in {"EMPTY", "MISSING"}:
            if set(reference) != base:
                raise ArchiveVerificationError("archive artefact reference schema is invalid")
        elif status == "INCLUDED":
            if set(reference) != base | {"sha256", "size", "archive_name"}:
                raise ArchiveVerificationError("archive artefact reference schema is invalid")
            if (
                not _is_digest(reference["sha256"])
                or not isinstance(reference["size"], int)
                or isinstance(reference["size"], bool)
                or reference["size"] < 0
                or reference["archive_name"] != f"artefacts/{reference['sha256']}.bin"
            ):
                raise ArchiveVerificationError("archive artefact reference fields are invalid")
        else:
            raise ArchiveVerificationError("archive artefact status is invalid")
    if fields != set(ARTEFACT_COLUMNS):
        raise ArchiveVerificationError("archive artefact references are incomplete")
    return table


def verify_archive(
    archive_path: Path,
    passphrase_file: Path,
    *,
    max_members: int = DEFAULT_MAX_MEMBERS,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
    max_member_bytes: int = DEFAULT_MAX_MEMBER_BYTES,
    extract_to: Path | None = None,
) -> dict[str, Any]:
    """Decrypt, verify and optionally safely extract a retired archive."""
    _validate_positive("max_members", max_members)
    _validate_positive("max_total_bytes", max_total_bytes)
    _validate_positive("max_member_bytes", max_member_bytes)
    password = _passphrase(passphrase_file)
    payload_file = tempfile.TemporaryFile(mode="w+b")
    try:
        descriptor = _open_no_follow_file(Path(archive_path))
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            os.close(descriptor)
            descriptor = -1
            raise ArchiveVerificationError("archive path must be a regular file")
    except (OSError, ArchiveVerificationError) as error:
        payload_file.close()
        if isinstance(error, ArchiveVerificationError):
            raise
        raise ArchiveVerificationError("archive path cannot be opened safely") from error
    try:
        with os.fdopen(descriptor, "rb") as archive_file:
            descriptor = -1
            with pyzipper.AESZipFile(archive_file, "r") as archive:
                if len(archive.filelist) > max_members:
                    raise ArchiveVerificationError("archive has too many members")
                names = [info.filename for info in archive.filelist]
                if (
                    len(names) != 2
                    or len(set(names)) != 2
                    or set(names) != {MANIFEST_NAME, PAYLOAD_NAME}
                ):
                    raise ArchiveVerificationError("archive has unexpected members")
                for name in names:
                    try:
                        _safe_internal_name(name)
                    except ArchiveError as error:
                        raise ArchiveVerificationError("archive has unsafe member path") from error
                manifest_bytes = _read_encrypted(archive, MANIFEST_NAME, password, max_member_bytes)
                payload_digest_actual, payload_size_actual = _stream_encrypted(
                    archive, PAYLOAD_NAME, password, payload_file, max_total_bytes
                )
    except ArchiveError, ArchiveVerificationError:
        payload_file.close()
        raise
    except Exception as error:
        payload_file.close()
        raise ArchiveVerificationError("encrypted archive cannot be opened") from error
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    payload_file.seek(0)
    try:
        manifest = json.loads(manifest_bytes)
    except (TypeError, ValueError) as error:
        payload_file.close()
        raise ArchiveVerificationError("archive manifest is invalid") from error
    if (
        not isinstance(manifest, dict)
        or manifest.get("format") != ARCHIVE_VERSION
        or manifest.get("payload_name") != PAYLOAD_NAME
    ):
        payload_file.close()
        raise ArchiveVerificationError("unsupported archive manifest")
    payload_digest = manifest.get("payload_sha256")
    payload_size = manifest.get("payload_size")
    if (
        not isinstance(payload_digest, str)
        or len(payload_digest) != 64
        or any(char not in "0123456789abcdef" for char in payload_digest)
        or not isinstance(payload_size, int)
        or isinstance(payload_size, bool)
        or payload_digest_actual != payload_digest
        or payload_size_actual != payload_size
    ):
        payload_file.close()
        raise ArchiveVerificationError("payload digest mismatch")
    raw_members = manifest.get("members")
    if not isinstance(raw_members, list):
        payload_file.close()
        raise ArchiveVerificationError("archive manifest members are invalid")
    expected: dict[str, dict[str, Any]] = {}
    for item in raw_members:
        if not isinstance(item, dict):
            payload_file.close()
            raise ArchiveVerificationError("archive manifest member is invalid")
        name, digest, size = item.get("name"), item.get("sha256"), item.get("size")
        try:
            name = _safe_internal_name(name)
        except (ArchiveError, TypeError) as error:
            payload_file.close()
            raise ArchiveVerificationError("archive manifest has unsafe member path") from error
        if (
            not isinstance(digest, str)
            or len(digest) != 64
            or any(char not in "0123456789abcdef" for char in digest)
            or not isinstance(size, int)
            or isinstance(size, bool)
            or size < 0
            or name in expected
        ):
            payload_file.close()
            raise ArchiveVerificationError("archive manifest member is invalid")
        expected[name] = item
    if len(expected) > max_members:
        payload_file.close()
        raise ArchiveVerificationError("archive has too many payload members")
    if not set(GENERIC_RECORD_NAMES).issubset(expected):
        payload_file.close()
        raise ArchiveVerificationError("archive is missing canonical record members")
    counts = manifest.get("counts")
    expected_counts = {*RETIRED_TABLES, SESSION_TABLE, "retired_fields"}
    if (
        not isinstance(counts, dict)
        or set(counts) != expected_counts
        or any(
            not isinstance(value, int) or isinstance(value, bool) or value < 0
            for value in counts.values()
        )
    ):
        payload_file.close()
        raise ArchiveVerificationError("archive manifest counts are invalid")
    artefact_members = {
        name: item for name, item in expected.items() if name.startswith("artefacts/")
    }
    canonical_names = set(GENERIC_RECORD_NAMES)
    for name in expected:
        if name in canonical_names:
            continue
        parts = name.split("/")
        if (
            len(parts) != 2
            or parts[0] != "artefacts"
            or len(parts[1]) != 68
            or not parts[1].endswith(".bin")
            or any(char not in "0123456789abcdef" for char in parts[1][:-4])
        ):
            payload_file.close()
            raise ArchiveVerificationError("archive has non-canonical member path")
    artefact_count = manifest.get("artefact_count")
    artefact_bytes = manifest.get("artefact_bytes")
    if (
        not isinstance(artefact_count, int)
        or isinstance(artefact_count, bool)
        or artefact_count != len(artefact_members)
        or not isinstance(artefact_bytes, int)
        or isinstance(artefact_bytes, bool)
        or artefact_bytes != sum(item["size"] for item in artefact_members.values())
    ):
        payload_file.close()
        raise ArchiveVerificationError("archive manifest artefact totals are invalid")
    extracted: dict[str, bytes] = {}
    seen_members: set[str] = set()
    total = 0
    member_count = 0
    try:
        with tarfile.open(fileobj=payload_file, mode="r:") as tar:
            while True:
                member = tar.next()
                if member is None:
                    break
                member_count += 1
                if member_count > max_members:
                    payload_file.close()
                    raise ArchiveVerificationError("payload member count mismatch")
                try:
                    _safe_internal_name(member.name)
                except ArchiveError as error:
                    payload_file.close()
                    raise ArchiveVerificationError("payload has unsafe member path") from error
                if not member.isfile() or member.size < 0 or member.size > max_member_bytes:
                    payload_file.close()
                    raise ArchiveVerificationError("payload contains unsafe member")
                if member.name not in expected or member.name in seen_members:
                    payload_file.close()
                    raise ArchiveVerificationError("payload contains unexpected member")
                seen_members.add(member.name)
                stream = tar.extractfile(member)
                data = stream.read() if stream is not None else b""
                total += len(data)
                if total > max_total_bytes:
                    payload_file.close()
                    raise ArchiveVerificationError("payload exceeds bounded size")
                item = expected[member.name]
                if len(data) != item["size"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
                    payload_file.close()
                    raise ArchiveVerificationError("payload member digest mismatch")
                if member.name in GENERIC_RECORD_NAMES or extract_to is not None:
                    extracted[member.name] = data
            if member_count != len(expected):
                payload_file.close()
                raise ArchiveVerificationError("payload member count mismatch")
    except ArchiveVerificationError:
        payload_file.close()
        raise
    except Exception as error:
        payload_file.close()
        raise ArchiveVerificationError("payload tar is invalid") from error
    referenced_artefacts: set[str] = set()
    for name, tables in GENERIC_RECORD_NAMES.items():
        lines = extracted[name].splitlines()
        if name == "session_digests.jsonl":
            try:
                summary = json.loads(lines[0])
                valid = (
                    len(lines) == 1
                    and isinstance(summary, dict)
                    and set(summary) == {"source_table", "count", "row_digests", "disposition"}
                    and summary["source_table"] == SESSION_TABLE
                    and isinstance(summary["count"], int)
                    and not isinstance(summary["count"], bool)
                    and summary["count"] >= 0
                    and summary["count"] == counts[SESSION_TABLE]
                    and summary["disposition"] == Disposition.SECURITY_RETIRED.value
                    and isinstance(summary["row_digests"], list)
                    and len(summary["row_digests"]) == counts[SESSION_TABLE]
                    and all(_is_digest(digest) for digest in summary["row_digests"])
                )
            except IndexError, KeyError, TypeError, ValueError:
                valid = False
        else:
            allowed_tables = FIELD_ARCHIVE_TABLES if name == "retired_fields.jsonl" else set(tables)
            observed: Counter[str] = Counter()
            valid = True
            try:
                for line in lines:
                    record = json.loads(line)
                    source_table = _validate_archived_record(
                        record,
                        allowed_tables,
                        import_record=name == "retired_imports.jsonl",
                    )
                    if name == "retired_imports.jsonl":
                        for reference in record["artefacts"]:
                            if reference["status"] != "INCLUDED":
                                continue
                            archive_name = reference["archive_name"]
                            member = expected.get(archive_name)
                            if (
                                member is None
                                or member["sha256"] != reference["sha256"]
                                or member["size"] != reference["size"]
                            ):
                                payload_file.close()
                                raise ArchiveVerificationError(
                                    "archive artefact reference does not match member"
                                )
                            referenced_artefacts.add(archive_name)
                    observed[source_table] += 1
                if name == "retired_fields.jsonl":
                    valid = len(lines) == counts["retired_fields"]
                else:
                    valid = all(observed[table] == counts[table] for table in tables)
            except AttributeError, KeyError, TypeError, ValueError, ArchiveVerificationError:
                valid = False
        if not valid:
            payload_file.close()
            raise ArchiveVerificationError("archive manifest counts do not match records")
    if referenced_artefacts != set(artefact_members):
        payload_file.close()
        raise ArchiveVerificationError("archive artefacts are not fully referenced")
    if extract_to is not None:
        root = Path(extract_to)
        if root.exists() or root.is_symlink():
            payload_file.close()
            raise ArchiveVerificationError("extraction destination already exists")
        try:
            _extract_safely(root, extracted)
        except Exception as error:
            payload_file.close()
            if isinstance(error, ArchiveVerificationError):
                raise
            raise ArchiveVerificationError("archive extraction failed") from error
    payload_file.close()
    return manifest


archive_retired_data = create_archive
build_archive = create_archive
verify_encrypted_archive = verify_archive

__all__ = [
    "ARCHIVE_VERSION",
    "ArchiveError",
    "ArchiveVerificationError",
    "collect_retired_data",
    "create_archive",
    "build_archive",
    "archive_retired_data",
    "verify_archive",
    "verify_encrypted_archive",
]
