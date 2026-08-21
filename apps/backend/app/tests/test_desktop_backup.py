import sqlite3
import subprocess
import sys
import textwrap
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from desktop_backup import (
    checkpoint_database,
    create_verified_backup,
    migrate_legacy_data,
    restore_verified_backup,
)

pytestmark = pytest.mark.runtime


def test_verified_backup_restores_database_and_media(tmp_path: Path):
    database = tmp_path / "sims.db"
    media = tmp_path / "media"
    secret = tmp_path / ".secret-key"
    media.mkdir()
    (media / "headshot.txt").write_text("before", encoding="utf-8")
    secret.write_text("secret-before\n", encoding="utf-8")
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        connection.execute("INSERT INTO sample VALUES ('before')")
        connection.commit()

    archive = create_verified_backup(database, media, tmp_path / "backups", secret)
    assert archive is not None

    with closing(sqlite3.connect(database)) as connection:
        connection.execute("UPDATE sample SET value = 'after'")
        connection.commit()
    (media / "headshot.txt").write_text("after", encoding="utf-8")
    secret.write_text("secret-after\n", encoding="utf-8")

    restore_verified_backup(archive, database, media, secret)

    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT value FROM sample").fetchone() == ("before",)
    assert (media / "headshot.txt").read_text(encoding="utf-8") == "before"
    assert secret.read_text(encoding="utf-8") == "secret-before\n"


def test_checkpoint_database_keeps_data_and_wal_mode(tmp_path: Path):
    database = tmp_path / "sims.db"
    subprocess.run(
        [
            sys.executable,
            "-c",
            textwrap.dedent(
                """
                import os
                import sqlite3
                import sys

                connection = sqlite3.connect(sys.argv[1])
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute("PRAGMA wal_autocheckpoint=0")
                connection.execute("CREATE TABLE sample (value TEXT NOT NULL)")
                connection.execute("INSERT INTO sample VALUES ('committed')")
                connection.commit()
                os._exit(0)
                """
            ),
            str(database),
        ],
        check=True,
    )
    assert Path(f"{database}-wal").is_file()

    checkpoint_database(database)

    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert connection.execute("SELECT value FROM sample").fetchone() == ("committed",)


def test_checkpoint_database_accepts_rollback_journal(tmp_path: Path):
    database = tmp_path / "sims.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        connection.execute("INSERT INTO sample VALUES ('committed')")
        connection.commit()

    checkpoint_database(database)

    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone() == ("delete",)
        assert connection.execute("SELECT value FROM sample").fetchone() == ("committed",)


def test_checkpoint_database_rejects_active_reader(tmp_path: Path):
    database = tmp_path / "sims.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        connection.execute("INSERT INTO sample VALUES ('committed')")
        connection.commit()
    reader = sqlite3.connect(database)
    try:
        reader.execute("BEGIN")
        reader.execute("SELECT value FROM sample").fetchone()
        with pytest.raises(RuntimeError, match="busy"):
            checkpoint_database(database)
    finally:
        reader.rollback()
        reader.close()


def test_legacy_data_migrates_from_source_layout(tmp_path: Path):
    legacy = tmp_path / "legacy"
    legacy_database = legacy / ".local/sims-dev.db"
    legacy_database.parent.mkdir(parents=True)
    legacy_media = legacy / "uploads"
    legacy_media.mkdir()
    (legacy_media / "photo.txt").write_text("legacy", encoding="utf-8")
    with closing(sqlite3.connect(legacy_database)) as connection:
        connection.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        connection.execute("INSERT INTO sample VALUES ('legacy')")
        connection.commit()

    data_dir = tmp_path / "data"
    media = data_dir / "media"
    backup = migrate_legacy_data(legacy, data_dir, media)

    assert backup is not None
    assert (data_dir / "sims.db").is_file()
    assert (media / "photo.txt").read_text(encoding="utf-8") == "legacy"


def test_restore_keeps_existing_data_when_media_copy_fails(tmp_path: Path, monkeypatch):
    database = tmp_path / "sims.db"
    media = tmp_path / "media"
    media.mkdir()
    (media / "photo.txt").write_text("before", encoding="utf-8")
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        connection.execute("INSERT INTO sample VALUES ('before')")
        connection.commit()
    archive = create_verified_backup(database, media, tmp_path / "backups")
    assert archive is not None

    (media / "photo.txt").write_text("after", encoding="utf-8")
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("UPDATE sample SET value = 'after'")
        connection.commit()

    def fail_copy(*args, **kwargs):
        raise OSError("simulated media copy failure")

    monkeypatch.setattr("desktop_backup.shutil.copytree", fail_copy)
    with pytest.raises(OSError, match="simulated media copy failure"):
        restore_verified_backup(archive, database, media)

    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT value FROM sample").fetchone() == ("after",)
    assert (media / "photo.txt").read_text(encoding="utf-8") == "after"


def test_restore_rejects_incomplete_manifest(tmp_path: Path):
    archive = tmp_path / "invalid.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("backup-manifest.json", '{"schema_version": 1, "files": []}')

    with pytest.raises(RuntimeError, match="manifest"):
        restore_verified_backup(archive, tmp_path / "sims.db", tmp_path / "media")
