"""Verified SQLite and media backup for local desktop upgrades."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from collections.abc import Iterable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from uuid import uuid4

MAX_BACKUP_FILES = 10_000
MAX_BACKUP_BYTES = 2 * 1024 * 1024 * 1024


def _file_records(root: Path) -> list[dict[str, int | str]]:
    _check_tree_limits(root)
    records: list[dict[str, int | str]] = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise RuntimeError("desktop backup cannot contain symbolic links")
        if not path.is_file():
            continue
        size = path.stat().st_size
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        records.append(
            {"path": path.relative_to(root).as_posix(), "size": size, "sha256": digest.hexdigest()}
        )
    return records


def _check_tree_limits(root: Path) -> None:
    count = 0
    total = 0
    for path in root.rglob("*"):
        if path.is_symlink():
            raise RuntimeError("desktop backup cannot contain symbolic links")
        if not path.is_file():
            continue
        count += 1
        total += path.stat().st_size
        if count > MAX_BACKUP_FILES or total > MAX_BACKUP_BYTES:
            raise RuntimeError("desktop backup exceeds bounded file or size limits")


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def checkpoint_database(database: Path) -> None:
    """Commit SQLite WAL contents into the main file and remove sidecars."""
    if not database.is_file():
        raise RuntimeError(f"SQLite database not found: {database}")
    deferred_sidecars: list[Path] = []
    try:
        with closing(sqlite3.connect(database, timeout=30)) as connection:
            locking_mode = connection.execute("PRAGMA locking_mode=EXCLUSIVE").fetchone()
            if locking_mode is None or locking_mode[0].lower() != "exclusive":
                raise RuntimeError(f"SQLite exclusive lock could not be acquired: {database}")
            result = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if result is None or result[0] != 0:
                raise RuntimeError(f"SQLite WAL checkpoint was busy: {database}")
            journal_mode = connection.execute("PRAGMA journal_mode=DELETE").fetchone()
            if journal_mode is None or journal_mode[0].lower() != "delete":
                raise RuntimeError(f"SQLite journal mode could not be reset: {database}")
            integrity = connection.execute("PRAGMA integrity_check").fetchone()
            if integrity is None or integrity[0] != "ok":
                raise RuntimeError(f"SQLite integrity check failed: {database}")
            for suffix in ("-wal", "-shm", "-journal"):
                sidecar = Path(f"{database}{suffix}")
                try:
                    sidecar.unlink(missing_ok=True)
                except PermissionError:
                    deferred_sidecars.append(sidecar)
    except sqlite3.OperationalError as error:
        if "locked" in str(error).lower() or "busy" in str(error).lower():
            raise RuntimeError(f"SQLite WAL checkpoint was busy: {database}") from error
        raise
    for sidecar in deferred_sidecars:
        sidecar.unlink(missing_ok=True)


def _remove_path(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _validated_members(source: zipfile.ZipFile) -> Iterable[zipfile.ZipInfo]:
    names: set[str] = set()
    file_count = 0
    total_bytes = 0
    for member in source.infolist():
        name = member.filename.replace("\\", "/")
        if not name or name in names:
            raise RuntimeError("desktop backup contains an empty or duplicate archive path")
        names.add(name)
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts:
            raise RuntimeError("desktop backup contains an unsafe archive path")
        if member.is_dir():
            continue
        file_count += 1
        total_bytes += member.file_size
        if file_count > MAX_BACKUP_FILES or total_bytes > MAX_BACKUP_BYTES:
            raise RuntimeError("desktop backup exceeds bounded archive limits")
        mode = (member.external_attr >> 16) & 0o170000
        if mode == 0o120000:
            raise RuntimeError("desktop backup cannot contain symbolic links")
        yield member


def _extract_archive(archive: Path, destination: Path) -> None:
    root = destination.resolve()
    with zipfile.ZipFile(archive) as source:
        for member in _validated_members(source):
            name = member.filename.replace("\\", "/")
            target = (destination / name).resolve()
            if root != target and root not in target.parents:
                raise RuntimeError("desktop backup contains an unsafe archive path")
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open(member) as compressed, target.open("wb") as extracted:
                shutil.copyfileobj(compressed, extracted, length=1024 * 1024)


def _manifest_records(root: Path) -> list[dict[str, int | str]]:
    manifest_path = root / "backup-manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            raise TypeError("manifest must be an object")
        records = manifest["files"]
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("desktop backup manifest is invalid") from exc
    if manifest.get("schema_version") != 1 or not isinstance(records, list) or not records:
        raise RuntimeError("desktop backup manifest is incomplete")
    return records


def _verify_extracted_root(root: Path) -> None:
    records = _manifest_records(root)
    expected_paths: set[str] = set()
    for record in records:
        if not isinstance(record, dict):
            raise RuntimeError("desktop backup manifest contains an invalid file record")
        relative_path = record.get("path")
        size = record.get("size")
        digest = record.get("sha256")
        if (
            not isinstance(relative_path, str)
            or not isinstance(size, int)
            or isinstance(size, bool)
            or size < 0
            or not isinstance(digest, str)
            or relative_path == "backup-manifest.json"
            or "\\" in relative_path
            or Path(relative_path).is_absolute()
            or ".." in Path(relative_path).parts
        ):
            raise RuntimeError("desktop backup manifest contains an invalid file record")
        if relative_path in expected_paths:
            raise RuntimeError("desktop backup manifest contains duplicate file records")
        expected_paths.add(relative_path)
        path = root / relative_path
        if not path.is_file() or path.stat().st_size != size or _hash_file(path) != digest:
            raise RuntimeError(f"desktop backup checksum mismatch: {relative_path}")
    actual_paths = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and path.name != "backup-manifest.json"
    }
    if expected_paths != actual_paths or "database.sqlite" not in expected_paths:
        raise RuntimeError("desktop backup manifest does not describe complete contents")
    with closing(sqlite3.connect(root / "database.sqlite")) as connection:
        result = connection.execute("PRAGMA integrity_check").fetchone()
        if result is None or result[0] != "ok":
            raise RuntimeError("desktop backup database failed integrity check")


def _verify_archive(archive: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="sims-backup-verify-") as temporary:
        root = Path(temporary)
        _extract_archive(archive, root)
        _verify_extracted_root(root)


def prune_backups(backup_dir: Path, keep: int = 5) -> None:
    archives = sorted(backup_dir.glob("sims-backup-*.zip"), reverse=True)
    for archive in archives[keep:]:
        archive.unlink()


def create_verified_backup(
    database: Path,
    media_dir: Path,
    backup_dir: Path,
    secret_file: Path | None = None,
) -> Path | None:
    if not database.exists():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    archive = backup_dir / f"sims-backup-{stamp}-{uuid4().hex}.zip"
    temp_root = Path(tempfile.mkdtemp(prefix=".sims-backup-", dir=backup_dir))
    try:
        snapshot = temp_root / "database.sqlite"
        with (
            closing(sqlite3.connect(database)) as source,
            closing(sqlite3.connect(snapshot)) as target,
        ):
            source.backup(target)
        with closing(sqlite3.connect(snapshot)) as connection:
            result = connection.execute("PRAGMA integrity_check").fetchone()
            if result is None or result[0] != "ok":
                raise RuntimeError("SQLite backup failed integrity check")
        if media_dir.exists():
            _check_tree_limits(media_dir)
            shutil.copytree(media_dir, temp_root / "media")
        if secret_file and secret_file.is_file():
            runtime = temp_root / "runtime"
            runtime.mkdir()
            shutil.copy2(secret_file, runtime / "secret-key")
        manifest = {
            "schema_version": 1,
            "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "database_sidecars_seen": [
                suffix
                for suffix in ("-wal", "-shm", "-journal")
                if Path(f"{database}{suffix}").exists()
            ],
            "files": _file_records(temp_root),
        }
        (temp_root / "backup-manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        temporary_archive = backup_dir / f".{archive.stem}-{uuid4().hex}.tmp"
        with zipfile.ZipFile(temporary_archive, "w", zipfile.ZIP_DEFLATED) as output:
            for path in sorted(temp_root.rglob("*")):
                if path.is_file():
                    output.write(path, path.relative_to(temp_root).as_posix())
        temporary_archive.replace(archive)
        _verify_archive(archive)
        prune_backups(backup_dir)
        return archive
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)


def restore_verified_backup(
    archive: Path,
    database: Path,
    media_dir: Path,
    secret_file: Path | None = None,
) -> None:
    with tempfile.TemporaryDirectory(prefix="sims-backup-restore-") as temporary:
        root = Path(temporary)
        _extract_archive(archive, root)
        _verify_extracted_root(root)
        snapshot = root / "database.sqlite"
        database.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            prefix=f".{database.name}.restore-",
            suffix=".tmp",
            dir=database.parent,
            delete=False,
        ) as temporary_file:
            temporary_database = Path(temporary_file.name)
        staged_media = None
        staging_root = None
        previous_media = None
        restored_media = root / "media"
        restored_secret = root / "runtime/secret-key"
        previous_secret = None
        staged_secret = None
        secret_replaced = False
        staged_sidecars: list[tuple[Path, Path]] = []
        try:
            with (
                closing(sqlite3.connect(snapshot)) as source,
                closing(sqlite3.connect(temporary_database)) as target,
            ):
                source.backup(target)
            if restored_media.exists():
                media_dir.parent.mkdir(parents=True, exist_ok=True)
                staging_root = Path(
                    tempfile.mkdtemp(prefix=f".{media_dir.name}.restore-", dir=media_dir.parent)
                )
                staged_media = staging_root / media_dir.name
                shutil.copytree(restored_media, staged_media)
                if media_dir.exists():
                    previous_media = media_dir.with_name(
                        f".{media_dir.name}.previous-{uuid4().hex}"
                    )
                    media_dir.replace(previous_media)
                staged_media.replace(media_dir)
            elif media_dir.exists():
                previous_media = media_dir.with_name(f".{media_dir.name}.previous-{uuid4().hex}")
                media_dir.replace(previous_media)
            if secret_file and restored_secret.is_file():
                secret_file.parent.mkdir(parents=True, exist_ok=True)
                staged_secret = secret_file.with_name(f".{secret_file.name}.restore-{uuid4().hex}")
                shutil.copy2(restored_secret, staged_secret)
                if secret_file.exists():
                    previous_secret = secret_file.with_name(
                        f".{secret_file.name}.previous-{uuid4().hex}"
                    )
                    secret_file.replace(previous_secret)
                staged_secret.replace(secret_file)
                staged_secret = None
                secret_replaced = True
                try:
                    secret_file.chmod(0o600)
                except OSError:
                    pass
            for suffix in ("-wal", "-shm", "-journal"):
                sidecar = Path(f"{database}{suffix}")
                if sidecar.exists():
                    staged = sidecar.with_name(f".{sidecar.name}.previous-{uuid4().hex}")
                    sidecar.replace(staged)
                    staged_sidecars.append((staged, sidecar))
            temporary_database.replace(database)
            for staged, _ in staged_sidecars:
                staged.unlink(missing_ok=True)
            staged_sidecars.clear()
        except Exception:
            for staged, original in reversed(staged_sidecars):
                if staged.exists() and not original.exists():
                    staged.replace(original)
            if secret_replaced and secret_file:
                _remove_path(secret_file)
                if previous_secret and previous_secret.exists():
                    previous_secret.replace(secret_file)
            if previous_media and previous_media.exists():
                _remove_path(media_dir)
                previous_media.replace(media_dir)
            raise
        finally:
            temporary_database.unlink(missing_ok=True)
            if previous_media:
                _remove_path(previous_media)
            if previous_secret:
                previous_secret.unlink(missing_ok=True)
            if staged_secret:
                staged_secret.unlink(missing_ok=True)
            if staging_root:
                shutil.rmtree(staging_root, ignore_errors=True)


def migrate_legacy_data(
    legacy_root: Path,
    data_dir: Path,
    media_dir: Path,
    database: Path | None = None,
) -> Path | None:
    target_database = database or data_dir / "sims.db"
    if target_database.exists():
        return None
    candidates = (legacy_root / ".local/sims-dev.db", legacy_root / ".local/sims.db")
    legacy_database = next((candidate for candidate in candidates if candidate.exists()), None)
    if legacy_database is None:
        return None
    legacy_media = legacy_root / "uploads"
    backup = create_verified_backup(legacy_database, legacy_media, data_dir / "backups")
    if backup is None:
        raise RuntimeError("legacy data was found but could not be backed up")
    data_dir.mkdir(parents=True, exist_ok=True)
    restore_verified_backup(backup, target_database, media_dir)
    return backup
