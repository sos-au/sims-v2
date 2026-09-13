from __future__ import annotations

import hashlib
import json
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from app.server_backup import (
    BackupError,
    _verify_root,
    create_server_backup,
    restore_server_backup,
    verify_server_backup,
)

pytestmark = pytest.mark.runtime


def make_db(
    path: Path, value: str = "before", schema_revision: str = "0127_restricted_auth_sessions"
) -> None:
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
        connection.execute(
            "CREATE TABLE child (parent_id INTEGER REFERENCES parent(id), value TEXT)"
        )
        connection.execute("INSERT INTO parent VALUES (1)")
        connection.execute("INSERT INTO child VALUES (1, ?)", (value,))
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.execute("INSERT INTO alembic_version VALUES (?)", (schema_revision,))
        connection.commit()


def make_fixture(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    database = tmp_path / "database.sqlite"
    media = tmp_path / "media"
    evidence = tmp_path / "retained-migration-evidence"
    backups = tmp_path / "backups"
    media.mkdir()
    for name in (
        "candidate",
        "mapping",
        "issue",
        "ledger",
        "decision",
        "report",
        "retired",
        "publication",
    ):
        (evidence / name).mkdir(parents=True)
        (evidence / name / "record.json").write_text(name, encoding="utf-8")
    (media / "photo.txt").write_text("before", encoding="utf-8")
    make_db(database)
    return database, media, evidence, backups


def test_encrypted_round_trip_has_generic_outer_name_and_restores_all_state(tmp_path: Path) -> None:
    database, media, evidence, backups = make_fixture(tmp_path)
    archive = create_server_backup(
        database=database,
        media_dir=media,
        evidence_dir=evidence,
        backup_dir=backups,
        passphrase=b"correct horse battery staple",
        app_secret="secret-before",
        app_revision="sha256:image-before",
        schema_revision="0127_restricted_auth_sessions",
    )
    assert archive.name.startswith("sims-backup-")
    assert archive.suffix == ".zip"
    with zipfile.ZipFile(archive) as outer:
        assert outer.namelist() == ["payload.tar"]
        assert outer.infolist()[0].flag_bits & 1

    (media / "photo.txt").write_text("after", encoding="utf-8")
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("UPDATE child SET value = 'after'")
        connection.commit()
    (evidence / "issue" / "record.json").write_text("changed", encoding="utf-8")
    result = verify_server_backup(archive, b"correct horse battery staple")
    assert result["app_revision"] == "sha256:image-before"

    env = tmp_path / ".env"
    env.write_text("SIMS_SECRET_KEY=secret-after\nOTHER=value\n", encoding="utf-8")
    restore_server_backup(
        archive,
        database=database,
        media_dir=media,
        evidence_dir=evidence,
        passphrase=b"correct horse battery staple",
        env_file=env,
        expected_schema_revision="0127_restricted_auth_sessions",
        expected_image="sha256:image-before",
    )
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT value FROM child").fetchone() == ("before",)
    assert (media / "photo.txt").read_text(encoding="utf-8") == "before"
    assert (evidence / "issue" / "record.json").read_text(encoding="utf-8") == "issue"
    assert "SIMS_SECRET_KEY=secret-before" in env.read_text(encoding="utf-8")


def test_previous_schema_backup_records_actual_revision_without_current_head(
    tmp_path: Path,
) -> None:
    database, media, evidence, backups = make_fixture(tmp_path)
    database.unlink()
    make_db(database, schema_revision="0126_migration_provenance")
    archive = create_server_backup(
        database,
        media,
        backups,
        b"right",
        evidence_dir=evidence,
        app_secret="secret",
    )

    manifest = verify_server_backup(archive, b"right")

    assert manifest["schema_revision"] == "0126_migration_provenance"


@pytest.mark.parametrize("manifest_revision", [None, "", "0127_restricted_auth_sessions"])
def test_manifest_schema_revision_must_match_database(
    tmp_path: Path, manifest_revision: object
) -> None:
    root = tmp_path / "root"
    (root / "media").mkdir(parents=True)
    (root / "evidence").mkdir()
    database = root / "database.sqlite"
    make_db(database, schema_revision="0126_migration_provenance")
    secret = root / "runtime" / "application-secret"
    secret.parent.mkdir()
    secret.write_text("secret", encoding="utf-8")
    records = []
    for path in (database, secret):
        data = path.read_bytes()
        records.append(
            {
                "path": path.relative_to(root).as_posix(),
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    (root / "backup-manifest.json").write_text(
        json.dumps({"format": 1, "schema_revision": manifest_revision, "files": records}),
        encoding="utf-8",
    )

    with pytest.raises(BackupError, match="schema revision"):
        _verify_root(root)


def test_schema_verification_rejects_multiple_version_rows(tmp_path: Path) -> None:
    database, media, evidence, backups = make_fixture(tmp_path)
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("INSERT INTO alembic_version VALUES ('0126_migration_provenance')")
        connection.commit()

    with pytest.raises(BackupError, match="schema"):
        create_server_backup(
            database,
            media,
            backups,
            b"right",
            evidence_dir=evidence,
            app_secret="secret",
        )


def test_wrong_passphrase_tamper_and_unsafe_payload_are_rejected(tmp_path: Path) -> None:
    database, media, evidence, backups = make_fixture(tmp_path)
    archive = create_server_backup(
        database, media, backups, b"right", evidence_dir=evidence, app_secret="secret"
    )
    with pytest.raises(BackupError, match="passphrase"):
        verify_server_backup(archive, b"wrong")
    tampered = tmp_path / "tampered.zip"
    archive_bytes = bytearray(archive.read_bytes())
    archive_bytes[len(archive_bytes) // 2] ^= 1
    tampered.write_bytes(archive_bytes)
    with pytest.raises(BackupError):
        verify_server_backup(tampered, b"right")

    unsafe = tmp_path / "unsafe.zip"
    import pyzipper

    with pyzipper.AESZipFile(unsafe, "w", encryption=pyzipper.WZ_AES) as output:
        output.setpassword(b"right")
        output.writestr("payload.tar", b"not-a-tar")
    with pytest.raises(BackupError, match="payload"):
        verify_server_backup(unsafe, b"right")


def test_application_secret_newline_is_rejected(tmp_path: Path) -> None:
    database, media, evidence, backups = make_fixture(tmp_path)
    with pytest.raises(BackupError, match="newline"):
        create_server_backup(
            database,
            media,
            backups,
            b"right",
            evidence_dir=evidence,
            app_secret="secret\n",
        )


def test_restore_health_failure_rolls_back_database_media_evidence_and_secret(
    tmp_path: Path,
) -> None:
    database, media, evidence, backups = make_fixture(tmp_path)
    archive = create_server_backup(
        database, media, backups, b"right", evidence_dir=evidence, app_secret="old"
    )
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("UPDATE child SET value = 'current'")
        connection.commit()
    (media / "photo.txt").write_text("current", encoding="utf-8")
    env = tmp_path / ".env"
    env.write_text("SIMS_SECRET_KEY=current\n", encoding="utf-8")
    with pytest.raises(BackupError, match="health"):
        restore_server_backup(
            archive,
            database=database,
            media_dir=media,
            evidence_dir=evidence,
            passphrase=b"right",
            env_file=env,
            health_check=lambda: False,
        )
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT value FROM child").fetchone() == ("current",)
    assert (media / "photo.txt").read_text(encoding="utf-8") == "current"
    assert "SIMS_SECRET_KEY=current" in env.read_text(encoding="utf-8")


def test_restore_supports_empty_current_database(tmp_path: Path) -> None:
    database, media, evidence, backups = make_fixture(tmp_path)
    archive = create_server_backup(
        database, media, backups, b"right", evidence_dir=evidence, app_secret="secret"
    )
    database.unlink()
    restore_server_backup(
        archive,
        database=database,
        media_dir=media,
        evidence_dir=evidence,
        passphrase=b"right",
    )
    assert database.is_file()


def test_restore_separate_mount_parents_and_absent_targets_roll_back(tmp_path: Path) -> None:
    database, media, evidence, backups = make_fixture(tmp_path)
    archive = create_server_backup(
        database, media, backups, b"right", evidence_dir=evidence, app_secret="old"
    )
    media_target = tmp_path / "mounted-media" / "media"
    evidence_target = tmp_path / "mounted-evidence" / "evidence"
    media_target.parent.mkdir()
    evidence_target.parent.mkdir()
    with pytest.raises(BackupError, match="health"):
        restore_server_backup(
            archive,
            database=database,
            media_dir=media_target,
            evidence_dir=evidence_target,
            passphrase=b"right",
            health_check=lambda: False,
        )
    assert not media_target.exists()
    assert not evidence_target.exists()
