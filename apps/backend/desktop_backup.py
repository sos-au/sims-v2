"""Verified SQLite and media backup for local desktop upgrades."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

MAX_BACKUP_FILES = 10_000
MAX_BACKUP_BYTES = 2 * 1024 * 1024 * 1024


def _file_records(root: Path) -> list[dict[str, int | str]]:
    _check_tree_limits(root)
    records: list[dict[str, int | str]] = []
    for path in sorted(root.rglob("*")):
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


def _extract_archive(archive: Path, destination: Path) -> None:
    root = destination.resolve()
    with zipfile.ZipFile(archive) as source:
        for member in source.infolist():
            target = (destination / member.filename).resolve()
            if root != target and root not in target.parents:
                raise RuntimeError("desktop backup contains an unsafe archive path")
        source.extractall(destination)


def _verify_archive(archive: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="sims-backup-verify-") as temporary:
        root = Path(temporary)
        _extract_archive(archive, root)
        manifest = json.loads((root / "backup-manifest.json").read_text(encoding="utf-8"))
        for record in manifest["files"]:
            path = root / record["path"]
            if path.stat().st_size != record["size"] or _hash_file(path) != record["sha256"]:
                raise RuntimeError(f"desktop backup checksum mismatch: {record['path']}")


def prune_backups(backup_dir: Path, keep: int = 5) -> None:
    archives = sorted(backup_dir.glob("sims-backup-*.zip"), reverse=True)
    for archive in archives[keep:]:
        archive.unlink()


def create_verified_backup(
    database: Path,
    media_dir: Path,
    backup_dir: Path,
) -> Path | None:
    if not database.exists():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    archive = backup_dir / f"sims-backup-{stamp}.zip"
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
        temporary_archive = archive.with_suffix(".tmp")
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


def restore_verified_backup(archive: Path, database: Path, media_dir: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="sims-backup-restore-") as temporary:
        root = Path(temporary)
        _extract_archive(archive, root)
        _verify_archive(archive)
        snapshot = root / "database.sqlite"
        database.parent.mkdir(parents=True, exist_ok=True)
        temporary_database = database.with_name(f".{database.name}.restore")
        with (
            closing(sqlite3.connect(snapshot)) as source,
            closing(sqlite3.connect(temporary_database)) as target,
        ):
            source.backup(target)
        temporary_database.replace(database)
        restored_media = root / "media"
        if restored_media.exists():
            if media_dir.exists():
                shutil.rmtree(media_dir)
            shutil.copytree(restored_media, media_dir)


def migrate_legacy_data(legacy_root: Path, data_dir: Path, media_dir: Path) -> Path | None:
    if (data_dir / "sims.db").exists():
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
    target_database = data_dir / "sims.db"
    with (
        closing(sqlite3.connect(legacy_database)) as source,
        closing(sqlite3.connect(target_database)) as target,
    ):
        source.backup(target)
    if legacy_media.exists():
        shutil.copytree(legacy_media, media_dir, dirs_exist_ok=True)
    return backup
