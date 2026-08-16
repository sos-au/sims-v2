"""Verified SQLite and media backup for local desktop upgrades."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path

MAX_BACKUP_FILES = 10_000
MAX_BACKUP_BYTES = 2 * 1024 * 1024 * 1024


def _file_records(root: Path) -> list[dict[str, int | str]]:
    records: list[dict[str, int | str]] = []
    total = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        size = path.stat().st_size
        total += size
        if len(records) >= MAX_BACKUP_FILES or total > MAX_BACKUP_BYTES:
            raise RuntimeError("desktop backup exceeds bounded file or size limits")
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        records.append(
            {"path": path.relative_to(root).as_posix(), "size": size, "sha256": digest.hexdigest()}
        )
    return records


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
        with sqlite3.connect(database) as source, sqlite3.connect(snapshot) as target:
            source.backup(target)
        if media_dir.exists():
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
        return archive
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)
