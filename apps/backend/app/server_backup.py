"""Encrypted current-schema server backup and restore primitives."""

import hashlib
import json
import os
import shutil
import sqlite3
import tarfile
import tempfile
import zlib
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from uuid import uuid4

import pyzipper

from app.core.sqlite import ensure_supported_sqlite
from desktop_backup import checkpoint_database

MAX_BACKUP_FILES = 100_000
MAX_BACKUP_MEMBERS = MAX_BACKUP_FILES * 4
MAX_BACKUP_BYTES = 100 * 1024 * 1024 * 1024
MAX_ARCHIVE_BYTES = MAX_BACKUP_BYTES
_SECRET_MEMBER = "runtime/application-secret"
_MANIFEST_MEMBER = "backup-manifest.json"


class BackupError(RuntimeError):
    """Raised when a backup cannot be trusted or safely applied."""


def _read_schema_revision(database: Path) -> str:
    try:
        with closing(sqlite3.connect(database, timeout=2)) as connection:
            rows = connection.execute(
                "SELECT version_num FROM alembic_version ORDER BY rowid"
            ).fetchall()
    except sqlite3.Error as error:
        raise BackupError("backup database schema could not be checked") from error
    if len(rows) != 1 or not isinstance(rows[0][0], str) or not rows[0][0]:
        raise BackupError("backup database schema is invalid")
    return rows[0][0]


def _check_schema(database: Path, expected: str | None) -> str:
    actual = _read_schema_revision(database)
    if expected is not None and actual != expected:
        raise BackupError("backup database schema is incompatible")
    return actual


def _password(value: str | bytes | Path) -> bytes:
    if isinstance(value, Path):
        value = value.read_bytes()
    if isinstance(value, str):
        value = value.encode("utf-8")
    if not isinstance(value, bytes) or not value:
        raise BackupError("backup passphrase is empty")
    return value


def _validate_path(path: Path, label: str, *, directory: bool = False) -> None:
    if not path.is_absolute():
        raise BackupError(f"{label} must be absolute")
    cursor = Path(path.root)
    for component in path.parts[1:]:
        cursor /= component
        if cursor.is_symlink():
            raise BackupError(f"{label} contains a symbolic link")
        if cursor != path and cursor.exists() and not cursor.is_dir():
            raise BackupError(f"{label} parent is not a directory")
    if path.exists() and (path.is_symlink() or (directory and not path.is_dir())):
        raise BackupError(f"{label} is unsafe")


def _check_database_sidecars(database: Path) -> None:
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(f"{database}{suffix}")
        if sidecar.is_symlink() or (sidecar.exists() and not sidecar.is_file()):
            raise BackupError("current database sidecar is unsafe")


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _check_tree(root: Path, label: str, *, required: bool = False) -> list[Path]:
    if not root.exists():
        if required:
            raise BackupError(f"{label} is missing")
        return []
    if root.is_symlink() or not root.is_dir():
        raise BackupError(f"{label} must be a regular directory")
    files: list[Path] = []
    total = 0
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise BackupError(f"{label} contains a symbolic link")
        if path.is_file():
            files.append(path)
            total += path.stat().st_size
        elif not path.is_dir():
            raise BackupError(f"{label} contains a non-regular entry")
    if len(files) > MAX_BACKUP_FILES or total > MAX_BACKUP_BYTES:
        raise BackupError(f"{label} exceeds bounded backup limits")
    return files


def _tree_limits(
    root: Path,
    label: str,
    *,
    max_bytes: int | None,
    max_files: int | None,
    required: bool = False,
) -> None:
    files = _check_tree(root, label, required=required)
    total = sum(path.stat().st_size for path in files)
    if max_bytes is not None and total > max_bytes:
        raise BackupError(f"{label} exceeds configured byte limit")
    if max_files is not None and len(files) > max_files:
        raise BackupError(f"{label} exceeds configured file limit")


def _copy_tree(source: Path, destination: Path, label: str, *, required: bool = False) -> None:
    _check_tree(source, label, required=required)
    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination.chmod(0o700)
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        target = destination / relative
        if path.is_symlink():
            raise BackupError(f"{label} contains a symbolic link")
        if path.is_dir():
            target.mkdir(mode=0o700, exist_ok=True)
            target.chmod(0o700)
        elif path.is_file():
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            target.parent.chmod(0o700)
            shutil.copyfile(path, target)
            target.chmod(0o600)
            with target.open("rb") as stream:
                os.fsync(stream.fileno())
        else:
            raise BackupError(f"{label} contains a non-regular entry")


def _records(root: Path) -> list[dict[str, int | str]]:
    files = _check_tree(root, "backup payload")
    records: list[dict[str, int | str]] = []
    for path in files:
        records.append(
            {
                "path": path.relative_to(root).as_posix(),
                "size": path.stat().st_size,
                "sha256": _hash_file(path),
            }
        )
    return records


def _tar_payload(root: Path, output: Path) -> None:
    with tarfile.open(output, "w", format=tarfile.GNU_FORMAT) as archive:
        for path in sorted(root.rglob("*")):
            relative = path.relative_to(root).as_posix()
            info = tarfile.TarInfo(relative)
            info.mtime = 0
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            if path.is_dir():
                info.type = tarfile.DIRTYPE
                info.mode = 0o700
                archive.addfile(info)
            elif path.is_file():
                info.size = path.stat().st_size
                info.mode = 0o600
                with path.open("rb") as stream:
                    archive.addfile(info, stream)
            else:
                raise BackupError("backup payload contains an unsupported file")


def _safe_member_name(name: str) -> None:
    normalised = name.replace("\\", "/")
    path = PurePosixPath(normalised)
    if normalised != name or path.is_absolute() or ".." in path.parts or not normalised:
        raise BackupError("backup archive contains an unsafe path")


def _read_payload(
    archive: Path,
    passphrase: str | bytes | Path,
    destination: Path,
    *,
    max_total_bytes: int | None = None,
    max_total_files: int | None = None,
    max_database_bytes: int | None = None,
    max_media_bytes: int | None = None,
    max_media_files: int | None = None,
    max_evidence_bytes: int | None = None,
    max_evidence_files: int | None = None,
) -> None:
    try:
        if archive.stat().st_size > MAX_ARCHIVE_BYTES:
            raise BackupError("backup archive exceeds bounded limits")
        with pyzipper.AESZipFile(archive) as source:
            members = source.infolist()
            if len(members) != 1 or members[0].filename != "payload.tar" or members[0].is_dir():
                raise BackupError("backup archive must contain one encrypted payload")
            member = members[0]
            if not member.flag_bits & 1 or member.file_size > MAX_BACKUP_BYTES:
                raise BackupError("backup archive payload exceeds bounded limits")
            source.setpassword(_password(passphrase))
            payload = destination / "payload.tar"
            with source.open(member) as encrypted, payload.open("wb") as stream:
                total = 0
                while chunk := encrypted.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_BACKUP_BYTES or (
                        max_total_bytes is not None and total > max_total_bytes
                    ):
                        raise BackupError("backup payload exceeds configured limits")
                    stream.write(chunk)
    except BackupError:
        raise
    except (OSError, RuntimeError, ValueError, zlib.error, pyzipper.BadZipFile) as error:
        raise BackupError("backup archive could not be decrypted; check passphrase") from error
    try:
        with tarfile.open(destination / "payload.tar", "r:") as source:
            root = (destination / "root").resolve()
            extracted_bytes = 0
            extracted_files = 0
            extracted_members = 0
            category_totals = {"media": [0, 0], "evidence": [0, 0]}
            for member in source:
                extracted_members += 1
                if extracted_members > MAX_BACKUP_MEMBERS:
                    raise BackupError("backup payload exceeds bounded member limits")
                if member.isfile():
                    extracted_files += 1
                    if max_total_files is not None and extracted_files > max_total_files:
                        raise BackupError("backup payload exceeds configured file limit")
                if member.size > MAX_BACKUP_BYTES:
                    raise BackupError("backup payload exceeds bounded limits")
                extracted_bytes += member.size
                if extracted_bytes > MAX_BACKUP_BYTES or (
                    max_total_bytes is not None and extracted_bytes > max_total_bytes
                ):
                    raise BackupError("backup payload exceeds configured limits")
                category = (
                    "media"
                    if member.name.startswith("media/")
                    else "evidence"
                    if member.name.startswith("evidence/")
                    else ""
                )
                if category:
                    category_totals[category][0] += member.size
                    category_totals[category][1] += int(member.isfile())
                    byte_limit = max_media_bytes if category == "media" else max_evidence_bytes
                    file_limit = max_media_files if category == "media" else max_evidence_files
                    if (byte_limit is not None and category_totals[category][0] > byte_limit) or (
                        file_limit is not None and category_totals[category][1] > file_limit
                    ):
                        raise BackupError(f"backup {category} exceeds configured limits")
                if (
                    member.name == "database.sqlite"
                    and max_database_bytes is not None
                    and member.size > max_database_bytes
                ):
                    raise BackupError("backup database exceeds configured limits")
                _safe_member_name(member.name)
                if member.issym() or member.islnk() or not (member.isdir() or member.isfile()):
                    raise BackupError("backup payload contains an unsafe member")
                target = (destination / "root" / member.name).resolve()
                if target != root and root not in target.parents:
                    raise BackupError("backup payload contains an unsafe path")
                if member.isdir():
                    target.mkdir(mode=0o700, parents=True, exist_ok=True)
                    target.chmod(0o700)
                else:
                    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    target.parent.chmod(0o700)
                    extracted = source.extractfile(member)
                    if extracted is None:
                        raise BackupError("backup payload member cannot be read")
                    with extracted, target.open("wb") as stream:
                        shutil.copyfileobj(extracted, stream, 1024 * 1024)
                        target.chmod(0o600)
    except BackupError:
        raise
    except (OSError, tarfile.TarError) as error:
        raise BackupError("backup payload is not a valid tar archive") from error


def _temporary_parent(base: Path) -> Path:
    parent = Path(base) / ".tmp"
    if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
        raise BackupError("backup temporary directory is unsafe")
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    parent.chmod(0o700)
    return parent


def _manifest(root: Path) -> dict[str, object]:
    try:
        value = json.loads((root / _MANIFEST_MEMBER).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise BackupError("backup manifest is invalid") from error
    if not isinstance(value, dict) or value.get("format") != 1:
        raise BackupError("backup manifest is incomplete")
    files = value.get("files")
    if not isinstance(files, list) or not files:
        raise BackupError("backup manifest has no files")
    return value


def _verify_root(root: Path, expected_schema_revision: str | None = None) -> dict[str, object]:
    manifest = _manifest(root)
    schema_revision = manifest.get("schema_revision")
    if not isinstance(schema_revision, str) or not schema_revision:
        raise BackupError("backup manifest schema revision is invalid")
    expected: set[str] = set()
    files = manifest["files"]
    assert isinstance(files, list)
    for record in files:
        if not isinstance(record, dict):
            raise BackupError("backup manifest contains an invalid file record")
        relative = record.get("path")
        size = record.get("size")
        digest = record.get("sha256")
        if (
            not isinstance(relative, str)
            or relative == _MANIFEST_MEMBER
            or not isinstance(size, int)
            or isinstance(size, bool)
            or size < 0
            or not isinstance(digest, str)
        ):
            raise BackupError("backup manifest contains an invalid file record")
        _safe_member_name(relative)
        if relative in expected:
            raise BackupError("backup manifest contains duplicate file records")
        expected.add(relative)
        path = root / relative
        if not path.is_file() or path.stat().st_size != size or _hash_file(path) != digest:
            raise BackupError(f"backup checksum mismatch: {relative}")
    actual = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and path.relative_to(root).as_posix() != _MANIFEST_MEMBER
    }
    for required_directory in ("media", "evidence"):
        directory = root / required_directory
        if directory.is_symlink() or not directory.is_dir():
            raise BackupError("backup payload is missing required state")
    if actual != expected or "database.sqlite" not in expected or _SECRET_MEMBER not in expected:
        raise BackupError("backup manifest does not describe complete contents")
    secret_path = root / _SECRET_MEMBER
    try:
        secret = secret_path.read_bytes()
        if not secret:
            raise BackupError("backup application secret is empty")
        if b"\n" in secret or b"\r" in secret:
            raise BackupError("backup application secret contains a newline")
        secret.decode("utf-8")
    except UnicodeDecodeError as error:
        raise BackupError("backup application secret is not valid UTF-8") from error
    database = root / "database.sqlite"
    try:
        ensure_supported_sqlite()
        with closing(sqlite3.connect(database, timeout=2)) as connection:
            actual_schema_revision = _check_schema(database, expected_schema_revision)
            if schema_revision != actual_schema_revision:
                raise BackupError("backup manifest schema revision is inconsistent")
            if connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise BackupError("backup database failed integrity check")
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise BackupError("backup database failed foreign key check")
    except sqlite3.Error as error:
        raise BackupError("backup database could not be checked") from error
    return manifest


def _validate_manifest_limits(
    manifest: dict[str, object],
    *,
    database_bytes: int | None = None,
    media_bytes: int | None = None,
    media_files: int | None = None,
    evidence_bytes: int | None = None,
    evidence_files: int | None = None,
) -> None:
    records = manifest.get("files")
    if not isinstance(records, list):
        raise BackupError("backup manifest has invalid files")
    totals: dict[str, tuple[int, int]] = {"media": (0, 0), "evidence": (0, 0)}
    for record in records:
        if not isinstance(record, dict):
            raise BackupError("backup manifest contains an invalid file record")
        path = record.get("path")
        size = record.get("size")
        if not isinstance(path, str) or not isinstance(size, int):
            raise BackupError("backup manifest contains an invalid file record")
        if path == "database.sqlite" and database_bytes is not None and size > database_bytes:
            raise BackupError("backup database exceeds configured limits")
        for category in ("media", "evidence"):
            prefix = f"{category}/"
            if path.startswith(prefix):
                byte_total, file_total = totals[category]
                totals[category] = (byte_total + size, file_total + 1)
    if media_bytes is not None and totals["media"][0] > media_bytes:
        raise BackupError("backup media exceeds configured limits")
    if media_files is not None and totals["media"][1] > media_files:
        raise BackupError("backup media exceeds configured limits")
    if evidence_bytes is not None and totals["evidence"][0] > evidence_bytes:
        raise BackupError("backup evidence exceeds configured limits")
    if evidence_files is not None and totals["evidence"][1] > evidence_files:
        raise BackupError("backup evidence exceeds configured limits")


def create_server_backup(
    database: Path,
    media_dir: Path,
    backup_dir: Path,
    passphrase: str | bytes | Path,
    *,
    evidence_dir: Path,
    app_secret: str | bytes | Path,
    app_revision: str = "unknown",
    schema_revision: str | None = None,
    image_revision: str | None = None,
    retention_count: int | str | None = None,
    max_backup_bytes: int | None = None,
    max_backup_files: int | None = None,
    max_evidence_bytes: int | None = None,
    max_evidence_files: int | None = None,
) -> Path:
    """Create and verify one encrypted backup of current application state."""
    database = Path(database)
    media_dir = Path(media_dir)
    backup_dir = Path(backup_dir)
    _validate_path(database, "database")
    _validate_path(media_dir, "media directory", directory=True)
    _validate_path(backup_dir, "backup directory", directory=True)
    if evidence_dir is None:
        raise BackupError("evidence directory is required")
    evidence_dir = Path(evidence_dir)
    _validate_path(evidence_dir, "evidence directory", directory=True)
    if database.is_symlink() or not database.is_file():
        raise BackupError("current database is missing or unsafe")
    _check_database_sidecars(database)
    try:
        checkpoint_database(database)
    except (OSError, RuntimeError, sqlite3.Error) as error:
        raise BackupError("current database could not be checkpointed") from error
    schema_revision = _check_schema(database, schema_revision)
    if isinstance(app_secret, Path):
        secret = app_secret.read_bytes()
    elif isinstance(app_secret, str):
        secret = app_secret.encode("utf-8")
    else:
        secret = app_secret
    if not secret:
        raise BackupError("application secret is empty")
    password = _password(passphrase)
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    archive = backup_dir / f"sims-backup-{stamp}-{uuid4().hex}.zip"
    _tree_limits(
        evidence_dir,
        "retained evidence",
        max_bytes=max_evidence_bytes,
        max_files=max_evidence_files,
        required=True,
    )
    temporary_archive: Path | None = None
    try:
        with tempfile.TemporaryDirectory(
            prefix=".sims-server-backup-", dir=_temporary_parent(backup_dir)
        ) as temporary:
            root = Path(temporary) / "root"
            root.mkdir(mode=0o700)
            shutil.copyfile(database, root / "database.sqlite")
            (root / "database.sqlite").chmod(0o600)
            with (root / "database.sqlite").open("rb") as stream:
                os.fsync(stream.fileno())
            _copy_tree(Path(media_dir), root / "media", "media", required=True)
            _copy_tree(evidence_dir, root / "evidence", "retained evidence", required=True)
            secret_path = root / _SECRET_MEMBER
            secret_path.parent.mkdir(parents=True, exist_ok=True)
            secret_path.write_bytes(secret)
            secret_path.chmod(0o600)
            with secret_path.open("rb") as stream:
                os.fsync(stream.fileno())
            records = _records(root)
            _validate_manifest_limits(
                {"files": records},
                evidence_bytes=max_evidence_bytes,
                evidence_files=max_evidence_files,
            )
            manifest = {
                "format": 1,
                "schema_revision": schema_revision,
                "app_revision": app_revision,
                "image_revision": image_revision or app_revision,
                "files": records,
            }
            manifest_text = json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n"
            total_bytes = sum(int(record["size"]) for record in records) + len(
                manifest_text.encode("utf-8")
            )
            if max_backup_files is not None and len(records) + 1 > max_backup_files:
                raise BackupError("backup payload exceeds configured file limit")
            if max_backup_bytes is not None and total_bytes > max_backup_bytes:
                raise BackupError("backup payload exceeds configured byte limit")
            (root / _MANIFEST_MEMBER).write_text(manifest_text, encoding="utf-8")
            payload_members = sum(1 for _ in root.rglob("*"))
            if payload_members > MAX_BACKUP_MEMBERS:
                raise BackupError("backup payload exceeds bounded member limits")
            payload = Path(temporary) / "payload.tar"
            _tar_payload(root, payload)
            archive_overhead = payload_members * 4096 + 1024 * 1024
            if (
                max_backup_bytes is not None
                and payload.stat().st_size + archive_overhead > max_backup_bytes
            ):
                raise BackupError("backup archive exceeds configured byte limit")
            temporary_archive = backup_dir / f".{archive.name}.{uuid4().hex}.tmp"
            with pyzipper.AESZipFile(
                temporary_archive,
                "w",
                compression=pyzipper.ZIP_DEFLATED,
                encryption=pyzipper.WZ_AES,
            ) as output:
                output.setpassword(password)
                output.write(payload, arcname="payload.tar")
            with temporary_archive.open("rb") as stream:
                os.fsync(stream.fileno())
            temporary_archive.replace(archive)
            temporary_archive = None
            _fsync_parent(archive)
        # Do not retain the plaintext copy and tarball while verifying the archive.
        verify_server_backup(archive, password)
    except Exception:
        if temporary_archive is not None:
            temporary_archive.unlink(missing_ok=True)
        archive.unlink(missing_ok=True)
        raise
    _prune_backups(backup_dir, retention_count, newest=archive)
    return archive


def verify_server_backup(
    archive: Path,
    passphrase: str | bytes | Path,
    *,
    expected_schema_revision: str | None = None,
    expected_image: str | None = None,
    max_backup_bytes: int | None = None,
    max_backup_files: int | None = None,
    max_database_bytes: int | None = None,
    max_media_bytes: int | None = None,
    max_media_files: int | None = None,
    max_evidence_bytes: int | None = None,
    max_evidence_files: int | None = None,
) -> dict[str, object]:
    """Decrypt and validate a complete backup, leaving no plaintext behind."""
    archive = Path(archive)
    _validate_path(archive, "backup archive")
    _validate_path(archive.parent, "backup archive parent", directory=True)
    try:
        with tempfile.TemporaryDirectory(
            prefix="sims-server-verify-", dir=_temporary_parent(Path(archive).parent)
        ) as temporary:
            root = Path(temporary)
            os.chmod(root, 0o700)
            _read_payload(
                Path(archive),
                passphrase,
                root,
                max_total_bytes=max_backup_bytes,
                max_total_files=max_backup_files,
                max_database_bytes=max_database_bytes,
                max_media_bytes=max_media_bytes,
                max_media_files=max_media_files,
                max_evidence_bytes=max_evidence_bytes,
                max_evidence_files=max_evidence_files,
            )
            manifest = _verify_root(root / "root", expected_schema_revision)
            if (
                expected_schema_revision
                and manifest.get("schema_revision") != expected_schema_revision
            ):
                raise BackupError("backup schema is incompatible")
            if expected_image and manifest.get("image_revision") != expected_image:
                raise BackupError("backup image is incompatible")
            _validate_manifest_limits(
                manifest,
                database_bytes=max_database_bytes,
                media_bytes=max_media_bytes,
                media_files=max_media_files,
                evidence_bytes=max_evidence_bytes,
                evidence_files=max_evidence_files,
            )
            return manifest
    except BackupError:
        raise
    except OSError as error:
        raise BackupError("backup could not be verified") from error


def _prune_backups(backup_dir: Path, retention_count: int | str | None, *, newest: Path) -> None:
    if isinstance(retention_count, str):
        if not retention_count.isdigit():
            return
        retention_count = int(retention_count)
    if (
        not isinstance(retention_count, int)
        or isinstance(retention_count, bool)
        or retention_count < 1
    ):
        return
    archives = sorted(
        (path for path in backup_dir.glob("sims-backup-*.zip") if path.is_file()),
        key=lambda path: path.stat().st_mtime_ns,
        reverse=True,
    )
    if newest in archives:
        archives.remove(newest)
        archives.insert(0, newest)
    for archive in archives[retention_count:]:
        if archive != newest:
            archive.unlink(missing_ok=True)


def _fsync_parent(path: Path) -> None:
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _fsync_tree(root: Path) -> None:
    for path in sorted(root.rglob("*")):
        if path.is_file():
            with path.open("rb") as stream:
                os.fsync(stream.fileno())
    directories = sorted(
        (path for path in root.rglob("*") if path.is_dir()),
        key=lambda path: len(path.parts),
        reverse=True,
    )
    for path in [*directories, root]:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _replace_secret(env_file: Path, secret: bytes, temporary: Path) -> None:
    if env_file.is_symlink() or not env_file.is_file():
        raise BackupError("application environment file is unsafe")
    lines = env_file.read_text(encoding="utf-8").splitlines(keepends=True)
    replaced = False
    output: list[str] = []
    try:
        value = secret.decode("utf-8")
    except UnicodeDecodeError as error:
        raise BackupError("application secret is not valid UTF-8") from error
    if "\n" in value or "\r" in value:
        raise BackupError("application secret contains a newline")
    for line in lines:
        if line.startswith("SIMS_SECRET_KEY="):
            newline = "\n" if line.endswith("\n") else ""
            output.append(f"SIMS_SECRET_KEY={value}{newline}")
            replaced = True
        else:
            output.append(line)
    if not replaced:
        raise BackupError("application environment has no SIMS_SECRET_KEY")
    if temporary.is_symlink() or (temporary.exists() and not temporary.is_file()):
        raise BackupError("temporary environment file is unsafe")
    temporary.write_text("".join(output), encoding="utf-8")
    temporary.chmod(0o600)
    with temporary.open("rb") as stream:
        os.fsync(stream.fileno())
    os.replace(temporary, env_file)
    fd = os.open(env_file.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def restore_server_backup(
    archive: Path,
    database: Path,
    media_dir: Path,
    evidence_dir: Path,
    passphrase: str | bytes | Path,
    *,
    env_file: Path | None = None,
    expected_schema_revision: str | None = None,
    expected_image: str | None = None,
    max_backup_bytes: int | None = None,
    max_backup_files: int | None = None,
    max_database_bytes: int | None = None,
    max_media_bytes: int | None = None,
    max_media_files: int | None = None,
    max_evidence_bytes: int | None = None,
    max_evidence_files: int | None = None,
    health_check: Callable[[], bool] | None = None,
    restart_services: Callable[[], None] | None = None,
) -> None:
    """Atomically promote verified database, media, evidence and secret state."""
    archive = Path(archive)
    database = Path(database)
    media_dir = Path(media_dir)
    if evidence_dir is None:
        raise BackupError("evidence directory is required")
    evidence_dir = Path(evidence_dir)
    env_file = Path(env_file) if env_file is not None else None
    _validate_path(archive, "backup archive")
    _validate_path(archive.parent, "backup archive parent", directory=True)
    _validate_path(database, "database")
    _validate_path(media_dir, "media directory", directory=True)
    if evidence_dir is not None:
        _validate_path(evidence_dir, "evidence directory", directory=True)
    if env_file is not None:
        _validate_path(env_file, "environment file")
    targets = [archive, database, media_dir]
    if evidence_dir is not None:
        targets.append(evidence_dir)
    if env_file is not None:
        targets.append(env_file)
    for index, left in enumerate(targets):
        for right in targets[index + 1 :]:
            if left == right or left in right.parents or right in left.parents:
                raise BackupError("restore target paths overlap")
    if database.is_symlink() or (database.exists() and not database.is_file()):
        raise BackupError("current database is unsafe")
    if (
        media_dir.is_symlink()
        or (media_dir.exists() and not media_dir.is_dir())
        or media_dir.parent.is_symlink()
        or not media_dir.parent.is_dir()
    ):
        raise BackupError("current media directory is unsafe")
    if evidence_dir is not None and (
        evidence_dir.is_symlink()
        or (evidence_dir.exists() and not evidence_dir.is_dir())
        or evidence_dir.parent.is_symlink()
        or not evidence_dir.parent.is_dir()
    ):
        raise BackupError("current evidence directory is unsafe")
    _check_database_sidecars(database)
    if database.exists():
        try:
            checkpoint_database(database)
        except (OSError, RuntimeError, sqlite3.Error) as error:
            raise BackupError("current database could not be checkpointed") from error
    with tempfile.TemporaryDirectory(
        prefix="sims-server-restore-", dir=_temporary_parent(Path(archive).parent)
    ) as temporary:
        root = Path(temporary)
        os.chmod(root, 0o700)
        _read_payload(
            Path(archive),
            passphrase,
            root,
            max_total_bytes=max_backup_bytes,
            max_total_files=max_backup_files,
            max_database_bytes=max_database_bytes,
            max_media_bytes=max_media_bytes,
            max_media_files=max_media_files,
            max_evidence_bytes=max_evidence_bytes,
            max_evidence_files=max_evidence_files,
        )
        manifest = _verify_root(root / "root", expected_schema_revision)
        if expected_schema_revision and manifest.get("schema_revision") != expected_schema_revision:
            raise BackupError("backup schema is incompatible")
        if expected_image and manifest.get("image_revision") != expected_image:
            raise BackupError("backup image is incompatible")
        _validate_manifest_limits(
            manifest,
            database_bytes=max_database_bytes,
            media_bytes=max_media_bytes,
            media_files=max_media_files,
            evidence_bytes=max_evidence_bytes,
            evidence_files=max_evidence_files,
        )
        stage = Path(tempfile.mkdtemp(prefix=f".{database.name}.restore-", dir=database.parent))
        staged_media: Path | None = None
        staged_evidence: Path | None = None
        evidence_bind = evidence_dir is not None and evidence_dir.exists()
        evidence_previous: Path | None = None
        try:
            staged_db = stage / database.name
            shutil.copyfile(root / "root/database.sqlite", staged_db)
            with staged_db.open("rb") as stream:
                os.fsync(stream.fileno())
            staged_db.chmod(0o600)
            staged_media = Path(
                tempfile.mkdtemp(prefix=f".{media_dir.name}.restore-", dir=media_dir.parent)
            )
            _copy_tree(root / "root/media", staged_media, "backup media", required=True)
            staged_media.chmod(0o700)
            _fsync_tree(staged_media)
            if evidence_dir is not None:
                staged_evidence = Path(
                    tempfile.mkdtemp(
                        prefix=f".{evidence_dir.name}.restore-",
                        dir=evidence_dir if evidence_bind else evidence_dir.parent,
                    )
                )
                _copy_tree(
                    root / "root/evidence", staged_evidence, "backup evidence", required=True
                )
                staged_evidence.chmod(0o700)
                _fsync_tree(staged_evidence)
            _fsync_tree(stage)
        except Exception as error:
            _remove(stage)
            if staged_media is not None and staged_media != media_dir:
                _remove(staged_media)
            if staged_evidence is not None and staged_evidence != evidence_dir:
                _remove(staged_evidence)
            if isinstance(error, BackupError):
                raise
            raise BackupError("restore staging failed; previous state retained") from error
        if staged_media is None:
            raise BackupError("media restore staging was not created")
        if evidence_dir is not None and staged_evidence is None:
            raise BackupError("evidence restore staging was not created")
        previous: list[tuple[Path | None, Path]] = []
        secret_previous: bytes | None = None
        secret_temporary: Path | None = None
        try:
            if database.is_symlink() or (database.exists() and not database.is_file()):
                raise BackupError("current database is unsafe")
            for suffix in ("-wal", "-shm", "-journal"):
                sidecar = Path(f"{database}{suffix}")
                if sidecar.is_symlink() or (sidecar.exists() and not sidecar.is_file()):
                    raise BackupError("current database sidecar is unsafe")
                if sidecar.exists():
                    old = sidecar.with_name(f".{sidecar.name}.previous-{uuid4().hex}")
                    sidecar.replace(old)
                    previous.append((old, sidecar))
            for target, staged in ((database, staged_db), (media_dir, staged_media)):
                if target.exists() or target.is_symlink():
                    old = target.with_name(f".{target.name}.previous-{uuid4().hex}")
                    target.replace(old)
                    previous.append((old, target))
                else:
                    previous.append((None, target))
                staged.replace(target)
                _fsync_parent(target)
            if evidence_dir is not None:
                if evidence_bind:
                    evidence_previous = Path(
                        tempfile.mkdtemp(prefix=f".{evidence_dir.name}.previous-", dir=evidence_dir)
                    )
                    assert staged_evidence is not None
                    for child in evidence_dir.iterdir():
                        if child not in {staged_evidence, evidence_previous}:
                            child.replace(evidence_previous / child.name)
                    for child in staged_evidence.iterdir():
                        child.replace(evidence_dir / child.name)
                    staged_evidence.rmdir()
                    _fsync_tree(evidence_dir)
                else:
                    if evidence_dir.exists() or evidence_dir.is_symlink():
                        old = evidence_dir.with_name(f".{evidence_dir.name}.previous-{uuid4().hex}")
                        evidence_dir.replace(old)
                        previous.append((old, evidence_dir))
                    else:
                        previous.append((None, evidence_dir))
                    assert staged_evidence is not None
                    staged_evidence.replace(evidence_dir)
                    _fsync_parent(evidence_dir)
            if env_file is not None:
                if env_file.is_symlink() or not env_file.is_file():
                    raise BackupError("application environment file is unsafe")
                secret_previous = env_file.read_bytes()
                descriptor, temporary_name = tempfile.mkstemp(
                    prefix=f".{env_file.name}.restore-", dir=env_file.parent
                )
                os.close(descriptor)
                secret_temporary = Path(temporary_name)
                _replace_secret(
                    env_file, (root / "root" / _SECRET_MEMBER).read_bytes(), secret_temporary
                )
                secret_temporary = None
            if restart_services is not None:
                restart_services()
            if health_check is not None and not health_check():
                raise BackupError("post-restore health check failed")
        except Exception as error:
            if secret_temporary is not None:
                secret_temporary.unlink(missing_ok=True)
            if env_file is not None and secret_previous is not None:
                descriptor, rollback_name = tempfile.mkstemp(
                    prefix=f".{env_file.name}.rollback-", dir=env_file.parent
                )
                os.close(descriptor)
                rollback_env = Path(rollback_name)
                rollback_env.write_bytes(secret_previous)
                rollback_env.chmod(0o600)
                with rollback_env.open("rb") as stream:
                    os.fsync(stream.fileno())
                os.replace(rollback_env, env_file)
                fd = os.open(env_file.parent, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            service_rollback_error: Exception | None = None
            if restart_services is not None:
                try:
                    restart_services()
                except Exception as restart_error:
                    service_rollback_error = restart_error
            if evidence_previous is not None and evidence_dir is not None:
                for child in evidence_dir.iterdir():
                    if child != evidence_previous:
                        _remove(child)
                for child in evidence_previous.iterdir():
                    child.replace(evidence_dir / child.name)
                evidence_previous.rmdir()
                _fsync_tree(evidence_dir)
            for old, target in reversed(previous):
                _remove(target)
                if old is not None:
                    old.replace(target)
                _fsync_parent(target)
            if staged_media != media_dir and staged_media is not None:
                _remove(staged_media)
            if staged_evidence is not None and staged_evidence != evidence_dir:
                _remove(staged_evidence)
            _remove(stage)
            if service_rollback_error is not None:
                raise BackupError(
                    "restore rollback service restart failed"
                ) from service_rollback_error
            if isinstance(error, BackupError):
                raise
            raise BackupError("restore failed; previous state restored") from error
        if evidence_previous is not None and evidence_dir is not None:
            _remove(evidence_previous)
            _fsync_tree(evidence_dir)
        for old, _ in previous:
            if old is not None:
                _remove(old)
        _remove(stage)


# Names used by deployment callers are deliberately explicit about server mode.
create_encrypted_backup = create_server_backup
verify_encrypted_backup = verify_server_backup
restore_encrypted_backup = restore_server_backup
