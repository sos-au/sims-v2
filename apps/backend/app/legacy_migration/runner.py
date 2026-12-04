"""Standalone, fresh-target legacy migration runner."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import uuid
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlmodel import Session, create_engine, select

from app.core.config import settings
from app.legacy_migration.archive import verify_archive
from app.legacy_migration.context import MigrationContext, source_to_target_id
from app.legacy_migration.ledger import (
    DispositionLedger,
    MediaLedger,
    MediaLedgerEntry,
    write_ledgers,
)
from app.legacy_migration.manifest import (
    MediaManifestEntry,
    build_media_manifest,
    media_manifest_digest,
)
from app.legacy_migration.mappings import MappingBundle, source_identity_for, validate_decisions
from app.legacy_migration.media import (
    MediaCopyError,
    canonical_media_ledger_path,
    copy_media_file,
    normalise_media_file,
    safe_media_path,
    validate_media_content,
)
from app.legacy_migration.reconcile import (
    _reject_sqlite_sidecars,
    reconciliation_payload_digest,
    run_target_checks,
)
from app.legacy_migration.reports import final_report_payload_digest
from app.legacy_migration.schema import current_alembic_head
from app.legacy_migration.source import (
    SourceConfig,
    SourceError,
    SourceManifest,
    build_source_manifest,
    iter_row_manifests,
    open_source,
)
from app.legacy_migration.stages import (
    STAGE_ORDER,
    attendance_decision_issues,
    evidence_decision_issues,
    identity_decision_issues,
    migrate_admin_log,
    migrate_archive,
    migrate_attendance,
    migrate_cards,
    migrate_evidence,
    migrate_identities,
    migrate_operations,
    migrate_people,
    migrate_reference,
    migrate_references,
    migrate_sevadars,
    operations_decision_issues,
    reconcile_attendance,
    sevadars_decision_issues,
)
from app.legacy_migration.stages.people import family_decision_issues
from app.legacy_migration.types import (
    Disposition,
    MigrationIssue,
    RunStatus,
    SourceRef,
    StageResult,
    issue_id_for,
    write_issue_artifacts,
)
from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.migration_provenance import MigrationProvenance
from app.services.headshots import HEADSHOT_VARIANTS, headshot_variant_bytes
from app.services.identifiers import SIMSV1_STATE_PREFIXES


class TargetError(ValueError):
    """Raised when a destination is not a new run-owned target."""


StageProgress = Callable[[StageResult, Mapping[str, int]], None]


def _send_progress(
    progress: StageProgress | None,
    result: StageResult,
    ledger: DispositionLedger,
    before: dict[str, int],
) -> dict[str, int]:
    """Give the caller a finished stage with the row outcomes that stage recorded."""
    if progress is None:
        return before
    after = ledger.disposition_counts()
    recorded = {
        outcome: count - before.get(outcome, 0)
        for outcome, count in after.items()
        if count != before.get(outcome, 0)
    }
    progress(result, recorded)
    return after


@dataclass(frozen=True, slots=True)
class MigrationResult:
    run_id: str
    status: RunStatus
    target_db: Path
    stages: tuple[StageResult, ...]
    reconciliation_digest: str | None = None
    candidate_manifest: Path | None = None

    @property
    def stage_results(self) -> tuple[StageResult, ...]:
        return self.stages


def _unresolved_issues(
    issues: list[MigrationIssue],
    decisions: tuple[Mapping[str, Any], ...],
) -> tuple[MigrationIssue, ...]:
    resolved_ids = {
        str(decision["issue_id"])
        for decision in decisions
        if decision.get("resolution") in {"MIGRATE", "ARCHIVE", "DEACTIVATE"}
        and decision.get("issue_id")
    }
    return tuple(issue for issue in issues if issue.issue_id not in resolved_ids)


def _sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.resolve()}"


def _reject_destination_inside_media(source_media: Path, destination_db: Path) -> None:
    media_root = source_media.resolve()
    destination_parent = destination_db.parent.resolve()
    if destination_parent == media_root or media_root in destination_parent.parents:
        raise TargetError("destination must not be inside the immutable source media root")


def _assert_fresh_target(path: Path) -> Path:
    path = path.expanduser()
    if ".." in path.parts:
        raise TargetError("destination path must not contain '..' components")
    absolute = path.absolute()
    current = Path(absolute.anchor)
    for component in absolute.parts[1:]:
        current /= component
        if current.is_symlink():
            raise TargetError("destination path must not contain symlink components")
    try:
        _reject_sqlite_sidecars(absolute)
    except ValueError as error:
        raise TargetError(str(error)) from error
    if absolute.exists():
        raise TargetError("destination target must be empty and run-owned; use a new path")
    _mkdir_durable(absolute.parent)
    return absolute


def _create_exclusive_target(path: Path) -> None:
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as error:
        raise TargetError(f"destination target could not be created exclusively: {path}") from error
    else:
        os.close(descriptor)


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _mkdir_durable(path: Path, *, mode: int = 0o777, exist_ok: bool = True) -> None:
    missing: list[Path] = []
    current = path
    while not current.exists():
        missing.append(current)
        current = current.parent
    path.mkdir(mode=mode, parents=True, exist_ok=exist_ok)
    for created in reversed(missing):
        _fsync_directory(created)
        _fsync_directory(created.parent)


def _seal_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        os.fchmod(descriptor, 0o500)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _atomic_json_write(path: Path, payload: Any) -> None:
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            descriptor = -1
            stream.write(
                json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n"
            )
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    except BaseException:
        if descriptor >= 0:
            os.close(descriptor)
        temporary.unlink(missing_ok=True)
        raise


def _atomic_protected_write(path: Path, content: str) -> None:
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o400)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            descriptor = -1
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    except BaseException:
        if descriptor >= 0:
            os.close(descriptor)
        temporary.unlink(missing_ok=True)
        raise


def _atomic_protected_json_write(path: Path, payload: Any) -> None:
    _atomic_protected_write(
        path,
        json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n",
    )


def _seal_evidence(root: Path) -> None:
    target_root = root / "target"
    directories: list[Path] = []
    files: list[Path] = []
    target_media = target_root / "media"
    for path in root.rglob("*"):
        if (
            target_root in path.parents
            and path != target_media
            and target_media not in path.parents
        ):
            continue
        if path.is_symlink():
            raise RuntimeError(f"sealed evidence must not be a symlink: {path.name}")
        if path.is_dir():
            directories.append(path)
        elif path.is_file():
            files.append(path)
    for path in files:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            os.fchmod(descriptor, 0o400)
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    for path in sorted(directories, key=lambda item: len(item.parts), reverse=True):
        _seal_directory(path)
    _seal_directory(root)


def _fsync_path(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _open_archive_parent(path: Path) -> tuple[Path, int]:
    archive = Path(path).absolute()
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(archive.anchor, flags)
    try:
        for component in archive.parent.parts[1:]:
            next_descriptor = os.open(component, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = next_descriptor
        return archive, descriptor
    except Exception:
        os.close(descriptor)
        raise


def _publish_staged_archive(source: Path, destination: Path, passphrase_file: Path) -> bool:
    archive, parent_fd = _open_archive_parent(destination)
    published = False
    source_fd: int | None = None
    try:
        try:
            existing_info = os.stat(archive.name, dir_fd=parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISREG(existing_info.st_mode):
                raise TargetError(f"archive destination is not a regular file: {archive}")
            source_manifest = verify_archive(source, passphrase_file)
            existing_manifest = verify_archive(archive, passphrase_file)
            if source_manifest["payload_sha256"] == existing_manifest[
                "payload_sha256"
            ] and source_manifest.get("pending_ledger_sha256") == existing_manifest.get(
                "pending_ledger_sha256"
            ):
                return False
            raise TargetError(f"archive destination already exists: {archive}")
        source_fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        os.fsync(source_fd)
        os.link(source, archive.name, dst_dir_fd=parent_fd, follow_symlinks=False)
        published = True
        os.fsync(parent_fd)
        return True
    except Exception:
        if published:
            os.unlink(archive.name, dir_fd=parent_fd)
            os.fsync(parent_fd)
        raise
    finally:
        if source_fd is not None:
            os.close(source_fd)
        os.close(parent_fd)


def _remove_published_archive(path: Path) -> None:
    archive, descriptor = _open_archive_parent(path)
    try:
        os.unlink(archive.name, dir_fd=descriptor)
        os.fsync(descriptor)
    except FileNotFoundError:
        pass
    finally:
        os.close(descriptor)


def _remove_published_target(path: Path) -> None:
    path.unlink(missing_ok=True)
    _fsync_directory(path.parent)


def _remove_published_media(path: Path) -> None:
    if not path.exists() and not path.is_symlink():
        return
    if path.is_symlink():
        path.unlink()
    else:
        os.chmod(path, 0o700)
        for item in path.rglob("*"):
            if item.is_symlink():
                item.unlink()
            elif item.is_dir():
                os.chmod(item, 0o700)
            else:
                os.chmod(item, 0o600)
        shutil.rmtree(path)
    if path.exists():
        raise TargetError(f"published media rollback left stale path: {path}")
    _fsync_directory(path.parent)


def _remove_candidate_tree(path: Path) -> None:
    if not path.exists() and not path.is_symlink():
        return
    if path.is_symlink():
        path.unlink()
    else:
        os.chmod(path, 0o700)
        for item in path.rglob("*"):
            if item.is_symlink():
                item.unlink()
            elif item.is_dir():
                os.chmod(item, 0o700)
            else:
                os.chmod(item, 0o600)
        shutil.rmtree(path)


def _publish_target(target: Path, destination: Path) -> None:
    os.chmod(target, 0o400)
    temporary = destination.with_name(f".{destination.name}.publish-{uuid.uuid4().hex}")
    descriptor: int | None = None
    published = False
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as published_file, target.open("rb") as source:
            descriptor = None
            shutil.copyfileobj(source, published_file)
            published_file.flush()
            os.fchmod(published_file.fileno(), 0o400)
            os.fsync(published_file.fileno())
        os.link(temporary, destination)
        published = True
        _fsync_path(destination)
        temporary.unlink()
        _fsync_directory(destination.parent)
    except Exception as error:
        cleanup_error: Exception | None = None
        if published:
            try:
                _remove_published_target(destination)
            except Exception as failure:
                cleanup_error = failure
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        if cleanup_error is not None:
            raise TargetError(
                f"sealed target publication cleanup was not durable: {destination}"
            ) from cleanup_error
        raise TargetError(f"sealed target could not be published: {destination}") from error
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _validate_migration_storage_contract(media_root: Path) -> None:
    if settings.STORAGE_BACKEND.strip().lower() != "local":
        raise TargetError("legacy migration publication requires local file storage")
    configured_root = Path(settings.STORAGE_LOCAL_ROOT).expanduser().absolute()
    if configured_root != media_root.absolute():
        raise TargetError(
            f"legacy migration media root must match STORAGE_LOCAL_ROOT: {media_root}"
        )


def _publish_media_tree(source: Path, destination: Path) -> None:
    if os.path.lexists(destination):
        raise TargetError(f"published media destination already exists: {destination}")
    if not os.path.lexists(source):
        return
    if not source.is_dir() or source.is_symlink():
        raise TargetError(f"candidate media source is not a directory: {source}")
    temporary = destination.with_name(f".{destination.name}.publish-{uuid.uuid4().hex}")
    installed = False
    try:
        temporary.mkdir(parents=True, exist_ok=False)
        for directory, _directory_names, files in os.walk(source, followlinks=False):
            directory_path = Path(directory)
            for name in [*_directory_names, *files]:
                candidate = directory_path / name
                if candidate.is_symlink():
                    raise TargetError(f"candidate media tree contains a symlink: {candidate}")
            for name in files:
                candidate = directory_path / name
                relative = candidate.relative_to(source)
                copy_media_file(
                    source,
                    relative,
                    temporary,
                    destination_relative_path=relative,
                )
        for path in temporary.rglob("*"):
            if path.is_file():
                os.chmod(path, 0o400)
                with path.open("rb") as media_file:
                    os.fsync(media_file.fileno())
        directory_paths = sorted(
            (item for item in temporary.rglob("*") if item.is_dir()),
            key=lambda item: len(item.parts),
            reverse=True,
        )
        for path in directory_paths:
            os.chmod(path, 0o500)
        os.chmod(temporary, 0o500)
        for path in [*directory_paths, temporary]:
            _fsync_directory(path)
        # Darwin refuses os.replace on a non-writable directory; restore write on
        # the root only for the rename, then reseal the published tree.
        os.chmod(temporary, 0o700)
        os.replace(temporary, destination)
        os.chmod(destination, 0o500)
        installed = True
        _fsync_directory(destination.parent)
    except Exception as error:
        cleanup_error: Exception | None = None
        try:
            if installed:
                _remove_published_media(destination)
            else:
                _remove_published_media(temporary)
        except Exception as failure:
            cleanup_error = failure
        if cleanup_error is not None:
            raise TargetError(
                f"sealed media publication cleanup was not durable: {destination}"
            ) from cleanup_error
        raise TargetError(f"sealed media could not be published: {destination}") from error


def _enable_sqlite_foreign_keys(dbapi_connection: sqlite3.Connection, _: object) -> None:
    dbapi_connection.execute("PRAGMA foreign_keys=ON")


def _verify_foreign_keys(engine: sa.Engine) -> None:
    with engine.connect() as connection:
        enabled = connection.exec_driver_sql("PRAGMA foreign_keys").scalar()
        if enabled != 1:
            raise RuntimeError("SQLite foreign-key enforcement is not enabled")
        violations = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise RuntimeError(f"SQLite foreign-key check failed: {len(violations)} violation(s)")


def initialise_target(destination_db: Path) -> Path:
    """Create a blank target and upgrade it through the normal Alembic head."""
    path = _assert_fresh_target(destination_db)
    _create_exclusive_target(path)
    backend_root = Path(__file__).resolve().parents[2]
    environment = os.environ.copy()
    environment["DB_URL"] = _sqlite_url(path)
    try:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "alembic",
                "-c",
                str(backend_root / "alembic.ini"),
                "upgrade",
                "head",
            ],
            cwd=backend_root,
            env=environment,
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise TargetError(f"could not initialise destination through Alembic: {path}") from error
    return path


def _json_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_value(item) for item in value]
    if hasattr(value, "value"):
        return value.value
    return value


def _configure_database_centre(
    session: Session,
    requested_code: str,
) -> tuple[dict[str, str], str]:
    centres = session.exec(select(Centre).where(Centre.code == requested_code)).all()
    if len(centres) != 1:
        if not centres:
            raise TargetError(f"database centre code {requested_code!r} is absent from the target")
        raise TargetError(f"database centre code {requested_code!r} resolves to multiple centres")
    centre = centres[0]
    state = getattr(centre.state, "value", str(centre.state)) if centre.state else ""
    if state not in SIMSV1_STATE_PREFIXES:
        raise TargetError(f"database centre {centre.code!r} has invalid state {state or 'NULL'!r}")
    existing = session.exec(select(DatabaseCentre)).all()
    if existing and existing[0].centre_id != centre.id:
        raise TargetError("target already has a different database centre")
    if not existing:
        session.add(DatabaseCentre(centre_id=centre.id))
        session.flush()
    metadata = {
        "requested_code": requested_code,
        "resolved_centre_id": centre.id,
        "resolved_centre_code": centre.code,
        "resolved_state": state,
    }
    session.commit()
    return metadata, state


def reconciliation_digest(session: Session) -> str:
    """Hash semantic projections, excluding operational provenance and audit times."""
    tables = (
        "centre",
        "database_centre",
        "legacy_configuration_code",
        "suburb",
        "sangat",
        "sangat_address",
        "family",
        "family_sangat",
        "user",
        "identity_account",
        "local_credential",
        "role",
        "user_centre_role",
        "role_permission",
        "sevadar",
        "language",
        "sevadar_language",
        "emergency_contact",
        "qr_credential",
        "external_identifier_alias",
        "event_type",
        "seva_area",
        "event",
        "seva",
        "waitlist_type",
        "waitlist_entry",
        "waitlist_seva_restriction",
        "waitlist_contact_attempt",
        "id_card",
        "id_card_event",
        "sevadar_attendance",
        "sangat_attendance",
    )
    inspected = sa.inspect(session.get_bind())
    digest = hashlib.sha256(b"legacy-reconciliation-v1\0[")
    connection = session.connection()
    for table_index, table_name in enumerate(tables):
        if table_index:
            digest.update(b",")
        columns = [column["name"] for column in inspected.get_columns(table_name)]
        columns = [name for name in columns if name not in {"created_at", "updated_at"}]
        selected = ", ".join(f'"{name}"' for name in columns)
        order_columns = '"role_id", "permission_id"' if table_name == "role_permission" else '"id"'
        query = sa.text(f'SELECT {selected} FROM "{table_name}" ORDER BY {order_columns}')
        prefix = json.dumps(
            {"columns": columns},
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()[:-1]
        digest.update(prefix + b',"rows":[')
        result = connection.execute(query)
        first_row = True
        while rows := result.fetchmany(256):
            for row in rows:
                if not first_row:
                    digest.update(b",")
                first_row = False
                digest.update(
                    json.dumps(
                        [_json_value(value) for value in row],
                        ensure_ascii=True,
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode()
                )
        digest.update(b'],"table":')
        digest.update(json.dumps(table_name, ensure_ascii=True, separators=(",", ":")).encode())
        digest.update(b"}")
    digest.update(b"]")
    return digest.hexdigest()


def _verify_sevadar_reconciliation(
    source: sqlite3.Connection, session: Session, source_system: str
) -> None:
    source_total = int(source.execute('SELECT COUNT(*) FROM "sevamgmt_sevadar"').fetchone()[0])
    source_qr_total = int(
        source.execute(
            'SELECT COUNT(*) FROM "sevamgmt_sevadar" '
            'WHERE "qr_code" IS NOT NULL AND TRIM("qr_code") <> ""'
        ).fetchone()[0]
    )
    connection = session.connection()
    target_total = int(connection.execute(sa.text('SELECT COUNT(*) FROM "sevadar"')).scalar_one())
    target_qr_total = int(
        connection.execute(sa.text('SELECT COUNT(*) FROM "qr_credential"')).scalar_one()
    )
    if target_total != source_total:
        raise RuntimeError(
            f"sevadar source/target count mismatch: {source_total} != {target_total}"
        )
    if target_qr_total != source_qr_total:
        raise RuntimeError(
            f"sevadar QR source/target count mismatch: {source_qr_total} != {target_qr_total}"
        )
    duplicate_tokens = connection.execute(
        sa.text(
            'SELECT "id_qr_code" FROM "qr_credential" GROUP BY "id_qr_code" HAVING COUNT(*) <> 1'
        )
    ).fetchall()
    if duplicate_tokens:
        raise RuntimeError("global QR token must have exactly one target owner")
    for source_id, token in source.execute(
        'SELECT "id", "qr_code" FROM "sevamgmt_sevadar" '
        'WHERE "qr_code" IS NOT NULL AND TRIM("qr_code") <> "" ORDER BY "id"'
    ):
        if not isinstance(token, str):
            raise RuntimeError("source QR token is not text")
        rows = connection.execute(
            sa.text(
                'SELECT s."id", s."simsv1_sevadar_id", g."centre_id", '
                'q."sevadar_id", q."centre_id", q."id_qr_code", '
                'q."status", q."kind" '
                'FROM "sevadar" s '
                'JOIN "sangat" g ON g."id" = s."sangat_id" '
                'JOIN "qr_credential" q ON q."sevadar_id" = s."id" '
                'WHERE s."simsv1_sevadar_id" = :source_id '
                "AND q.\"status\" = 'ACTIVE' AND q.\"kind\" = 'LEGACY'"
            ),
            {"source_id": source_id},
        ).fetchall()
        if len(rows) != 1:
            raise RuntimeError(
                f"source QR token does not have exactly one active legacy owner: {source_id}"
            )
        target_id, target_source_id, centre_id, qr_sevadar_id, qr_centre_id, digest, _, _ = rows[0]
        expected_id = str(source_to_target_id(source_system, "sevamgmt_sevadar", source_id))
        if (
            target_id != expected_id
            or target_source_id != source_id
            or qr_sevadar_id != target_id
            or qr_centre_id != centre_id
            or digest != token
        ):
            raise RuntimeError(f"source QR ownership reconciliation failed: {source_id}")


def _assignment_projection_digest(
    source: sqlite3.Connection,
    session: Session,
    ledger: DispositionLedger,
    source_system: str,
    bundle: MappingBundle,
    decisions: tuple[Mapping[str, object], ...] = (),
) -> str:
    digest = hashlib.sha256(b"[")
    first_projection = True

    def source_ref(table: str, key: object) -> SourceRef | None:
        row = source.execute(
            f'SELECT * FROM "{table}" WHERE "id" = ?',
            (key,),
        ).fetchone()
        return None if row is None else SourceRef.from_row(table, key, dict(row))

    connection = session.connection()
    for row in source.execute('SELECT * FROM "sevamgmt_seva" ORDER BY "id"'):
        record = next(
            ledger.iter_records(
                source_table="sevamgmt_seva",
                source_primary_key=row["id"],
            ),
            None,
        )
        if record is None:
            raise RuntimeError(f"missing assignment ledger record for source row {row['id']}")
        projection: dict[str, object] = {
            "source_id": row["id"],
            "source_row_hash": record["source_row_hash"],
            "disposition": record["disposition"],
            "archive_ref": record["archive_ref"],
            "reason": record["reason"],
            "target_ref": record["target_ref"],
            "target": None,
        }
        if record["target_ref"] is not None:
            target = (
                connection.execute(
                    sa.text(
                        'SELECT "id", "sevadar_id", "event_id", "seva_area_id", '
                        '"role", "status", "start_date", "end_date", "comments", '
                        '"created_by", "updated_by", "deleted_at" '
                        'FROM "seva" WHERE "id" = :target_id'
                    ),
                    {"target_id": record["target_ref"]},
                )
                .mappings()
                .one_or_none()
            )
            if target is None:
                raise RuntimeError(f"missing assignment target for source row {row['id']}")
            projection["target"] = dict(target)
            dependencies = tuple(
                ref
                for ref in (
                    source_ref("sevamgmt_event", row["event_id"]),
                    source_ref("sevamgmt_seva_area_detail", row["assigned_team_id"]),
                    source_ref("sevamgmt_sevadar", row["sevadar_id"]),
                )
                if ref is not None
            )
            assignment_issue = MigrationIssue(
                "SEVA_SCOPE_CONFLICT",
                SourceRef.from_row("sevamgmt_seva", row["id"], dict(row)),
                "assignment centre, event, sevadar and area scopes conflict",
                tuple(f"{ref.source_table}:{ref.source_primary_key}" for ref in dependencies),
                tuple(ref.source_row_hash for ref in dependencies),
            )
            assignment_decision = next(
                (
                    decision
                    for decision in decisions
                    if decision.get("issue_id") == assignment_issue.issue_id
                ),
                {},
            )
            selected_area = assignment_decision.get("selected_area_id")
            expected_status = (
                "INACTIVE"
                if assignment_decision.get("resolution") == "DEACTIVATE"
                else bundle.code("Status", str(row["status_id"]), "seva", "status")
            )
            expected_area_id = str(
                source_to_target_id(
                    source_system, "sevamgmt_seva_area_detail", row["assigned_team_id"]
                )
            )
            if selected_area is not None:
                selected_area_text = str(selected_area)
                expected_area_id = (
                    str(
                        source_to_target_id(
                            source_system,
                            "sevamgmt_seva_area_detail",
                            int(selected_area_text),
                        )
                    )
                    if selected_area_text.isdigit()
                    else selected_area_text
                )
                selected_area_event_type = connection.execute(
                    sa.text('SELECT "event_type_id" FROM "seva_area" WHERE "id" = :area_id'),
                    {"area_id": expected_area_id},
                ).scalar_one_or_none()
                event_source = source.execute(
                    'SELECT "centre_id", "type_id" FROM "sevamgmt_event" WHERE "id" = ?',
                    (row["event_id"],),
                ).fetchone()
                if event_source is not None:
                    event_centre = str(
                        source_to_target_id(
                            source_system,
                            "configmgmt_centre",
                            event_source["centre_id"],
                        )
                    )
                    event_type = str(
                        source_to_target_id(
                            source_system,
                            "configmgmt_codes",
                            event_source["type_id"],
                        )
                    )
                    if (
                        selected_area_event_type is not None
                        and str(selected_area_event_type) != event_type
                    ):
                        expected_area_id = str(
                            source_to_target_id(
                                source_system,
                                "sevamgmt_seva_area_detail",
                                f"derived:{selected_area}:{event_type}:{event_centre}",
                            )
                        )
            expected_start_date = (
                date.fromisoformat(str(row["start_date"])[:10]).isoformat()
                if row["start_date"] not in (None, "")
                else None
            )
            expected_end_date = (
                date.fromisoformat(str(row["end_date"])[:10]).isoformat()
                if row["end_date"] not in (None, "")
                else None
            )
            expected = {
                "id": str(source_to_target_id(source_system, "sevamgmt_seva", row["id"])),
                "sevadar_id": str(
                    source_to_target_id(source_system, "sevamgmt_sevadar", row["sevadar_id"])
                ),
                "event_id": str(
                    source_to_target_id(source_system, "sevamgmt_event", row["event_id"])
                ),
                "seva_area_id": expected_area_id,
                "role": bundle.code("Role", str(row["role_id"]), "seva", "role"),
                "status": expected_status,
                "start_date": expected_start_date,
                "end_date": expected_end_date,
                "comments": row["comments"],
                "created_by": row["created_by"],
                "updated_by": row["updated_by"],
            }
            mismatches = {
                key: {"expected": value, "actual": target.get(key)}
                for key, value in expected.items()
                if str(target.get(key)) != str(value)
            }
            if mismatches:
                raise RuntimeError(
                    f"assignment projection mismatch for source row {row['id']}: {mismatches}"
                )
        if not first_projection:
            digest.update(b",")
        digest.update(
            json.dumps(projection, sort_keys=True, default=str, separators=(",", ":")).encode()
        )
        first_projection = False
    digest.update(b"]")
    return digest.hexdigest()


_ASSIGNMENT_DISPOSITIONS = (
    "MIGRATE",
    "TRANSFORMED",
    "ARCHIVED_EXCEPTION",
    "SKIP",
    "QUARANTINED",
)


def _assignment_disposition_breakdown(ledger: DispositionLedger) -> dict[str, int]:
    counts = Counter(
        str(record["disposition"]) for record in ledger.iter_records(source_table="sevamgmt_seva")
    )
    breakdown = {name: int(counts.get(name, 0)) for name in _ASSIGNMENT_DISPOSITIONS}
    return breakdown


def _report_counts(
    source: sqlite3.Connection,
    session: Session,
    stages: list[StageResult],
    issue_ids: list[str],
) -> dict[str, int]:
    counts: dict[str, int] = {"issues": len(issue_ids)}
    source_tables = source.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
    ).fetchall()
    for (table,) in source_tables:
        if not str(table).startswith("sqlite_"):
            counts[f"source:{table}"] = int(
                source.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            )
    target_connection = session.connection()
    target_tables = list(
        target_connection.execute(
            sa.text("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")
        ).scalars()
    )
    for table in target_tables:
        if not str(table).startswith("sqlite_"):
            counts[f"target:{table}"] = int(
                target_connection.execute(sa.text(f'SELECT COUNT(*) FROM "{table}"')).scalar_one()
            )
    for result in stages:
        counts[f"stage:{result.stage}:processed"] = result.processed
        counts[f"stage:{result.stage}:issues"] = len(result.issue_ids)
        for name, value in result.counts:
            counts[f"stage:{result.stage}:{name}"] = value
    return counts


def _verify_operations_reconciliation(
    source: sqlite3.Connection,
    session: Session,
    ledger: DispositionLedger,
) -> bool:
    tables = (
        "sevamgmt_event",
        "sevamgmt_seva_area_detail",
        "sevamgmt_seva",
        "sevamgmt_waitlist",
    )
    source_counts = {
        table: int(source.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
        for table in tables
    }
    record_counts: Counter[str] = Counter()
    dispositions: dict[str, Counter[str]] = {table: Counter() for table in tables}
    for record in ledger.iter_records():
        table = record["source_table"]
        if table not in dispositions:
            continue
        disposition = str(record["disposition"])
        record_counts[table] += 1
        dispositions[table][disposition] += 1
    if any(record_counts[table] != source_counts[table] for table in tables):
        raise RuntimeError(
            "operations source/disposition invariant failed: "
            f"{sum(record_counts.values())} ledger rows for "
            f"{sum(source_counts.values())} source rows"
        )
    allowed = set(_ASSIGNMENT_DISPOSITIONS)
    if any(
        disposition not in allowed
        for table_counts in dispositions.values()
        for disposition in table_counts
    ):
        raise RuntimeError("operations source/disposition invariant has an unsupported outcome")
    connection = session.connection()
    target_counts = {
        "event": int(connection.execute(sa.text('SELECT COUNT(*) FROM "event"')).scalar_one()),
        "area_leaf": int(
            connection.execute(
                sa.text('SELECT COUNT(*) FROM "seva_area" WHERE depth = 2')
            ).scalar_one()
        ),
        "seva": int(connection.execute(sa.text('SELECT COUNT(*) FROM "seva"')).scalar_one()),
        "waitlist_entry": int(
            connection.execute(sa.text('SELECT COUNT(*) FROM "waitlist_entry"')).scalar_one()
        ),
    }
    derived_area_count = int(
        connection.execute(
            sa.text(
                'SELECT COUNT(*) FROM "seva_area" '
                "WHERE depth = 2 AND code LIKE 'legacy-derived-%'"
            )
        ).scalar_one()
    )
    expected_targets = {
        "event": dispositions["sevamgmt_event"]["MIGRATE"],
        "area_leaf": dispositions["sevamgmt_seva_area_detail"]["MIGRATE"] + derived_area_count,
        "seva": dispositions["sevamgmt_seva"]["MIGRATE"],
        "waitlist_entry": dispositions["sevamgmt_waitlist"]["TRANSFORMED"],
    }
    if target_counts != expected_targets:
        raise RuntimeError(
            f"operations projection invariant failed: {target_counts} != {expected_targets}"
        )
    if sum(sum(table_counts.values()) for table_counts in dispositions.values()) != sum(
        source_counts.values()
    ):
        raise RuntimeError("operations outcome total does not equal source total")
    return True


def _verify_cards_reconciliation(
    source: sqlite3.Connection,
    session: Session,
    ledger: DispositionLedger,
) -> dict[str, object]:
    source_rows = source.execute(
        'SELECT "id", "sevadar_id" FROM "sevamgmt_sevadar_idcard"'
    ).fetchall()
    source_groups = Counter(str(row[1]) for row in source_rows)
    records = list(ledger.iter_records(source_table="sevamgmt_sevadar_idcard"))
    dispositions = Counter(str(record["disposition"]) for record in records)
    transformed_by_sevadar: Counter[str] = Counter()
    source_sevadar_by_id = {str(row[0]): str(row[1]) for row in source_rows}
    for record in records:
        if record["disposition"] == "TRANSFORMED":
            sevadar_id = source_sevadar_by_id.get(str(record["source_primary_key"]))
            if sevadar_id is not None:
                transformed_by_sevadar[sevadar_id] += 1
    expected_cards = sum(
        count == transformed_by_sevadar.get(sevadar_id, 0)
        for sevadar_id, count in source_groups.items()
    )
    connection = session.connection()
    target_events = int(
        connection.execute(sa.text('SELECT COUNT(*) FROM "id_card_event"')).scalar_one()
    )
    target_cards = int(connection.execute(sa.text('SELECT COUNT(*) FROM "id_card"')).scalar_one())
    invalid_links = int(
        connection.execute(
            sa.text(
                'SELECT COUNT(*) FROM "id_card_event" event '
                'LEFT JOIN "id_card" card ON card.id = event.id_card_id '
                "WHERE card.id IS NULL OR card.centre_id <> event.centre_id"
            )
        ).scalar_one()
    )
    draft_cards = int(
        connection.execute(
            sa.text("SELECT COUNT(*) FROM \"id_card\" WHERE status = 'DRAFT'")
        ).scalar_one()
    )
    draft_events = int(
        connection.execute(
            sa.text("SELECT COUNT(*) FROM \"id_card_event\" WHERE event_type = 'ISSUED'")
        ).scalar_one()
    )
    invalid_cards = int(
        connection.execute(
            sa.text(
                'SELECT COUNT(*) FROM "id_card" card '
                'LEFT JOIN "qr_credential" qr ON qr.id = card.qr_credential_id '
                "WHERE card.status NOT IN ('ACTIVE', 'PRINTED', 'DRAFT') "
                "OR card.active_key IS NULL OR card.active_key <> card.sevadar_id "
                "OR (card.status <> 'DRAFT' AND qr.id IS NULL) "
                "OR (qr.id IS NOT NULL AND (qr.sevadar_id <> card.sevadar_id "
                "OR qr.centre_id <> card.centre_id))"
            )
        ).scalar_one()
    )
    projection_rows = {
        "cards": [
            tuple(row)
            for row in connection.execute(
                sa.text(
                    "SELECT id, centre_id, sevadar_id, status, issued_at, "
                    "qr_credential_id, replaced_by_id, replaces_id, handed_over_at, "
                    "handed_to, handover_details, comments, active_key "
                    'FROM "id_card" ORDER BY id'
                )
            ).fetchall()
        ],
        "events": [
            tuple(row)
            for row in connection.execute(
                sa.text(
                    "SELECT id, id_card_id, centre_id, event_type, actor_user_id, source, "
                    "reason, occurred_at, evidence_ref "
                    'FROM "id_card_event" ORDER BY id'
                )
            ).fetchall()
        ],
    }
    projection_digest = hashlib.sha256(
        json.dumps(projection_rows, default=str, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    ok = (
        len(records) == len(source_rows)
        and target_events == dispositions.get("TRANSFORMED", 0) + draft_events
        and draft_events == draft_cards
        and target_cards == expected_cards + draft_cards
        and invalid_links == 0
        and invalid_cards == 0
    )
    return {
        "ok": ok,
        "source_event_rows": len(source_rows),
        "ledger_event_rows": len(records),
        "ledger_dispositions": dict(dispositions),
        "transformed_event_rows": dispositions.get("TRANSFORMED", 0),
        "target_event_rows": target_events,
        "draft_card_rows": draft_cards,
        "expected_current_cards": expected_cards,
        "target_current_cards": target_cards,
        "invalid_event_links": invalid_links,
        "invalid_card_fields": invalid_cards,
        "projection_digest": projection_digest,
    }


def _media_reconciliation_blocked(media_ledger: MediaLedger) -> bool:
    return any(entry.disposition == "REVIEW" for entry in media_ledger)


def _checkpoint_and_digest(path: Path) -> str:
    connection = sqlite3.connect(path)
    try:
        checkpoint = connection.execute("PRAGMA wal_checkpoint(FULL)").fetchone()
        if checkpoint is None or checkpoint[0] != 0:
            raise RuntimeError("SQLite WAL checkpoint was busy")
        connection.commit()
    finally:
        connection.close()
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(f"{path}{suffix}")
        if sidecar.exists() or sidecar.is_symlink():
            raise RuntimeError(f"SQLite sidecar remains after checkpoint: {sidecar.name}")
    descriptor = os.open(path, os.O_RDWR)
    try:
        os.fchmod(descriptor, 0o400)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    _fsync_directory(path.parent)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1_048_576):
            digest.update(chunk)
    return digest.hexdigest()


def _media_tree_digest(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    count = 0
    for item in sorted(path.rglob("*")):
        if item.is_symlink():
            raise TargetError(f"candidate media contains unsafe path: {item}")
        if item.is_dir():
            continue
        if not item.is_file():
            raise TargetError(f"candidate media contains non-regular path: {item}")
        relative = item.relative_to(path).as_posix().encode()
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(bytes.fromhex(_file_digest(item)))
        count += 1
    return digest.hexdigest(), count


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1_048_576):
            digest.update(chunk)
    return digest.hexdigest()


def _candidate_manifest(
    path: Path,
    root: Path,
    run_id: str,
    reconciliation: Mapping[str, Any],
) -> Path:
    manifest = root / "candidate-manifest.json"
    database_digest = _checkpoint_and_digest(path)
    media_digest, media_count = _media_tree_digest(root / "target" / "media")
    artefacts: dict[str, dict[str, int | str]] = {}

    def add_file(candidate: Path, name: str) -> None:
        if candidate.is_file():
            artefacts[name] = {
                "sha256": _file_digest(candidate),
                "size": candidate.stat().st_size,
            }

    add_file(path, f"target/{path.name}")
    for name in (
        "source-manifest.json",
        "media-manifest.jsonl",
        "media-references.json",
        "issues.json",
        "media-ledger.jsonl",
        "ledger.jsonl",
        "disposition.json",
        "resolved-decisions.json",
        "issue-details.jsonl",
        "final-report.json",
    ):
        add_file(root / name, name)
    target_media = root / "target" / "media"
    if target_media.is_dir():
        for candidate in sorted(item for item in target_media.rglob("*") if item.is_file()):
            add_file(candidate, candidate.relative_to(root).as_posix())
    add_file(root / "retired-archive.zip", "retired-archive.zip")
    mapping_bundle = root / "mapping-bundle"
    if mapping_bundle.is_dir():
        for candidate in sorted(item for item in mapping_bundle.rglob("*") if item.is_file()):
            add_file(candidate, candidate.relative_to(root).as_posix())
    mapping_digest = hashlib.sha256()
    for name, value in sorted(artefacts.items()):
        if name.startswith("mapping-bundle/"):
            mapping_digest.update(name.encode())
            mapping_digest.update(bytes.fromhex(str(value["sha256"])))

    def artefact_digest(name: str) -> str | None:
        value = artefacts.get(name)
        return str(value["sha256"]) if value else None

    semantic_payload = dict(reconciliation)
    semantic_digest = reconciliation_payload_digest(semantic_payload)
    payload = {
        "format": "legacy-candidate-v2",
        "run_id": run_id,
        "database": path.name,
        "database_sha256": database_digest,
        "media_manifest_sha256": artefact_digest("media-manifest.jsonl"),
        "archive_sha256": artefact_digest("retired-archive.zip"),
        "mappings_sha256": mapping_digest.hexdigest(),
        "decisions_sha256": artefact_digest("resolved-decisions.json"),
        "reconciliation_digest": semantic_digest,
        "reconciliation_payload": semantic_payload,
        "media_sha256": media_digest,
        "media_file_count": media_count,
        "artefacts": artefacts,
    }
    payload["candidate_digest"] = hashlib.sha256(
        json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    _atomic_json_write(manifest, payload)
    return manifest


def _stage_sources(
    source: sqlite3.Connection,
    config: SourceConfig,
    *,
    include_retired: bool = False,
) -> Iterator[SourceRef]:
    tables = (
        "configmgmt_sotsuser",
        "configmgmt_sotsgroup",
        "configmgmt_sotsuser_groups",
        "configmgmt_sotsuser_user_permissions",
        "auth_group",
        "auth_group_permissions",
        "auth_permission",
        "django_content_type",
        "django_session",
        "configmgmt_centre",
        "configmgmt_codes",
        "configmgmt_address",
        "sangat_person",
        "sangat_family",
        "sangat_family_member",
        "sevamgmt_sevadar",
        "sevamgmt_sevadar_languages",
        "sevamgmt_certificate",
        "sevamgmt_sevadar_certificate",
        "sevamgmt_sevadardoc",
        "sevamgmt_sevadar_document",
        "sevamgmt_event",
        "sevamgmt_waitlist",
        "sevamgmt_sevadar_idcard",
        "attandancemgmt_attendance",
        "attandancemgmt_sangat_attendance",
        "sevamgmt_seva_area_detail",
        "sevamgmt_seva",
        "django_admin_log",
    )
    if include_retired:
        tables += (
            "sevamgmt_sevadar_availability",
            "sevamgmt_skill",
            "sevamgmt_sevadar_skills",
            "configmgmt_dataimport",
            "django_migrations",
        )
    for table in tables:
        for row in iter_row_manifests(source, table, batch_size=config.batch_size):
            primary_key = row.primary_key
            if table == "django_session":
                primary_key = hashlib.sha256(str(primary_key).encode("utf-8")).hexdigest()
            yield SourceRef(table, primary_key, row.digest)


def _canonical_media_path(value: Any) -> str:
    return canonical_media_ledger_path(value) or ""


def _profile_variant_metadata(
    media_root: Path,
    relative_path: str,
) -> tuple[tuple[str, int], ...]:
    normalised = normalise_media_file(media_root, safe_media_path(relative_path))
    metadata = [(normalised.sha256, normalised.size)]
    for variant in HEADSHOT_VARIANTS:
        data = headshot_variant_bytes(normalised.data, variant)
        metadata.append((hashlib.sha256(data).hexdigest(), len(data)))
    return tuple(metadata)


def _build_media_ledger(
    source: sqlite3.Connection,
    media_manifest: tuple[MediaManifestEntry, ...],
    media_root: Path | None = None,
    decisions: tuple[Mapping[str, Any], ...] = (),
) -> MediaLedger:
    manifest_by_path = {
        _canonical_media_path(entry.relative_path): entry
        for entry in media_manifest
        if not _canonical_media_path(entry.relative_path).startswith("__unsafe__/")
    }
    referenced_paths: set[str] = set()
    non_profile_referenced_paths: set[str] = set()
    profile_outputs: dict[str, tuple[tuple[str, int], ...]] = {}
    database_entries: list[MediaLedgerEntry] = []
    for row in source.execute('SELECT * FROM "sevamgmt_sevadar" ORDER BY "id"'):
        image = row["image"]
        if image is None or not str(image).strip():
            continue
        relative_path = _canonical_media_path(image)
        media = manifest_by_path.get(relative_path)
        valid_media = media is not None
        if valid_media and media_root is not None:
            try:
                validate_media_content(media_root, safe_media_path(relative_path))
                profile_outputs[relative_path] = _profile_variant_metadata(
                    media_root,
                    relative_path,
                )
            except MediaCopyError, SourceError:
                valid_media = False
                profile_outputs.pop(relative_path, None)
        source_ref = SourceRef.from_row("sevamgmt_sevadar", row["id"], dict(row))
        issue_kind = (
            None
            if valid_media
            else "PHOTO_MEDIA_MISSING"
            if media is None
            else "PHOTO_MEDIA_INVALID"
        )
        approved = False
        if issue_kind is not None:
            expected_issue_id = issue_id_for(
                issue_kind,
                source_ref.source_table,
                source_ref.source_primary_key,
                source_ref.source_row_hash,
            )
            approved = any(
                item.get("issue_id") == expected_issue_id and item.get("resolution") == "ARCHIVE"
                for item in decisions
            )
        if valid_media and not relative_path.startswith("__unsafe__/"):
            referenced_paths.add(relative_path)
        stored_master = profile_outputs.get(relative_path)
        database_entries.append(
            MediaLedgerEntry(
                "database",
                f"sevamgmt_sevadar:{row['id']}:image",
                relative_path,
                stored_master[0][0]
                if stored_master is not None
                else media.sha256
                if media is not None
                else source_ref.source_row_hash,
                stored_master[0][1]
                if stored_master is not None
                else media.size
                if media is not None
                else 0,
                "MIGRATE" if valid_media else "MISSING_APPROVED" if approved else "REVIEW",
            )
        )
    for table, column, primary_key in (
        ("sevamgmt_sevadar_certificate", "document", "id"),
        ("sevamgmt_sevadar_document", "document_path", "id"),
        ("sangat_person", "phonetree_form", "id"),
        ("sangat_family", "family_phonetree_form", "family_id"),
    ):
        for row in source.execute(f'SELECT * FROM "{table}" ORDER BY "{primary_key}"'):
            value = row[column]
            if value is None or not str(value).strip():
                continue
            relative_path = _canonical_media_path(value)
            archive_only = table in {"sangat_person", "sangat_family"}
            if not archive_only and not relative_path.startswith("__unsafe__/"):
                referenced_paths.add(relative_path)
                non_profile_referenced_paths.add(relative_path)
            source_ref = SourceRef.from_row(table, row[primary_key], dict(row))
            media = manifest_by_path.get(relative_path)
            database_entries.append(
                MediaLedgerEntry(
                    "database",
                    f"{table}:{row[primary_key]}:{column}",
                    relative_path,
                    media.sha256 if media is not None else source_ref.source_row_hash,
                    media.size if media is not None else 0,
                    "ARCHIVED_RETIRED"
                    if archive_only
                    else "MIGRATE"
                    if media is not None
                    else "REVIEW",
                )
            )
    blob_entries: list[MediaLedgerEntry] = []
    seen_digests: set[str] = set()
    for media in media_manifest:
        relative_path = _canonical_media_path(media.relative_path)
        if relative_path in referenced_paths:
            outputs = list(profile_outputs.get(relative_path, ()))
            if relative_path in non_profile_referenced_paths or not outputs:
                outputs.append((media.sha256, media.size))
            for digest, size in outputs:
                if digest in seen_digests:
                    continue
                seen_digests.add(digest)
                blob_entries.append(
                    MediaLedgerEntry("blob", None, relative_path, digest, size, "MIGRATE")
                )
        else:
            blob_entries.append(
                MediaLedgerEntry(
                    "unreferenced",
                    None,
                    relative_path,
                    media.sha256,
                    media.size,
                    "ARCHIVED_RETIRED",
                )
            )
    expected = [*database_entries, *blob_entries]
    return MediaLedger(blob_entries, expected_sources=expected)


def _write_media_references(root: Path, references: dict[str, list[dict[str, object]]]) -> None:
    path = root / "media-references.json"
    _atomic_json_write(path, references)


def _write_final_report(
    root: Path,
    status: RunStatus,
    stages: list[StageResult],
    issue_ids: list[str],
    *,
    reconciliation: Mapping[str, object] | None = None,
    counts: Mapping[str, int] | None = None,
) -> None:
    semantic_reconciliation = dict(reconciliation or {})
    payload: dict[str, object] = {
        "format": "legacy-final-report-v2",
        "status": "SUCCESS" if status in {RunStatus.SUCCEEDED, RunStatus.SEALED} else status.value,
        "stages": [
            {
                "stage": result.stage,
                "status": result.status.value,
                "processed": result.processed,
                "issue_count": len(result.issue_ids),
                "error": result.error,
            }
            for result in stages
        ],
        "issue_count": len(issue_ids),
        "counts": dict(sorted((counts or {}).items())),
        "reconciliation": semantic_reconciliation,
        "reconciliation_digest": reconciliation_payload_digest(semantic_reconciliation),
    }
    payload["report_digest"] = final_report_payload_digest(payload)
    path = root / "final-report.json"
    _atomic_json_write(path, payload)


def _write_failed_final_report(
    root: Path,
    stages: list[StageResult],
    issue_ids: list[str],
    *,
    counts: Mapping[str, int] | None = None,
) -> None:
    os.chmod(root, 0o700)
    _write_final_report(root, RunStatus.FAILED, stages, issue_ids, counts=counts)
    _seal_evidence(root)


def _write_publication_failure_receipt(
    destination: Path, target: Path, run_id: str, error: Exception
) -> Path:
    receipt = destination.parent / f".{destination.name}.publication-failure-{run_id}.json"
    _atomic_json_write(
        receipt,
        {
            "destination": str(destination),
            "error": str(error),
            "run_id": run_id,
            "status": RunStatus.FAILED.value,
            "target": str(target),
        },
    )
    return receipt


def _source_manifest(
    source_db: Path, source_media: Path, config: SourceConfig
) -> tuple[SourceManifest, str, tuple[MediaManifestEntry, ...]]:
    media = build_media_manifest(source_media, chunk_size=config.hash_chunk_size)
    digest = media_manifest_digest(media)
    return (
        build_source_manifest(source_db, config=config, media_manifest_digest=digest),
        digest,
        media,
    )


def _source_manifest_payload(manifest: SourceManifest) -> dict[str, Any]:
    return {
        "ordered_row_digests": list(manifest.ordered_row_digests),
        "schema_signature": manifest.schema_signature,
        "source_identity_digest": manifest.source_identity_digest,
        "source_path": str(manifest.source_path),
        "source_sha256": manifest.source_sha256,
        "tables": [
            {
                "columns": [
                    {
                        "declared_type": column.declared_type,
                        "default": column.default,
                        "name": column.name,
                        "not_null": column.not_null,
                        "primary_key_order": column.primary_key_order,
                    }
                    for column in table.columns
                ],
                "indexes": [
                    {
                        "columns": list(index.columns),
                        "name": index.name,
                        "origin": index.origin,
                        "partial": index.partial,
                        "unique": index.unique,
                    }
                    for index in table.indexes
                ],
                "name": table.name,
                "primary_key": list(table.primary_key),
                "row_count": table.row_count,
                "row_digests": list(table.row_digests),
            }
            for table in manifest.tables
        ],
    }


def _write_source_evidence(
    root: Path, manifest: SourceManifest, media: tuple[MediaManifestEntry, ...]
) -> None:
    payload = _source_manifest_payload(manifest)
    payload["media_manifest_digest"] = media_manifest_digest(media)
    _atomic_protected_json_write(root / "source-manifest.json", payload)
    media_lines = "".join(
        json.dumps(
            {
                "relative_path": entry.relative_path,
                "sha256": entry.sha256,
                "size": entry.size,
            },
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
        for entry in media
    )
    _atomic_protected_write(root / "media-manifest.jsonl", media_lines)


def run_migration(
    source_db: Path,
    source_media: Path,
    destination_db: Path,
    database_centre_code: str,
    source_system: str = "legacy-django",
    source_config: SourceConfig | None = None,
    application_revision: str | None = None,
    decisions: tuple[dict[str, Any], ...] = (),
    archive_destination: Path | None = None,
    passphrase_file: Path | None = None,
    publish: bool = True,
    progress: StageProgress | None = None,
) -> MigrationResult:
    """Validate immutable inputs, migrate ordered stages and seal a fresh target."""
    if not isinstance(database_centre_code, str):
        raise TargetError("database_centre_code must be text")
    database_centre_code = database_centre_code.strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{1,10}", database_centre_code):
        raise TargetError("database_centre_code must be a valid centre code")
    if (archive_destination is None) != (passphrase_file is None):
        raise TargetError("archive_destination and passphrase_file must be supplied together")
    source_db = Path(source_db).expanduser()
    source_media = Path(source_media).expanduser()
    destination_db = Path(destination_db).expanduser().absolute()
    config = source_config or SourceConfig()
    _reject_destination_inside_media(source_media, destination_db)
    destination_db = _assert_fresh_target(destination_db)
    if archive_destination is not None:
        archive_path = Path(os.path.normpath(Path(archive_destination).absolute()))
        _reject_destination_inside_media(source_media, archive_path)
        target_media_root = Path(os.path.normpath((destination_db.parent / "media").absolute()))
        try:
            archive_path.relative_to(target_media_root)
        except ValueError:
            pass
        else:
            raise TargetError("archive destination cannot be inside target media root")
        try:
            _, archive_parent_fd = _open_archive_parent(archive_path)
            if os.fstat(archive_parent_fd).st_dev != os.stat(destination_db.parent).st_dev:
                raise TargetError("archive destination must use the migration filesystem")
        except OSError as error:
            raise TargetError("archive destination parent must exist and be safe") from error
        finally:
            if "archive_parent_fd" in locals():
                os.close(archive_parent_fd)
    manifest, media_digest, media_manifest = _source_manifest(source_db, source_media, config)
    run_id = uuid.uuid4().hex
    run_root = destination_db.parent / f".{destination_db.name}.migration-{run_id}"
    target = run_root / "target" / destination_db.name
    stage_results: list[StageResult] = []
    sealed = False
    archive_staged = False
    archive_published = False
    try:
        _mkdir_durable(run_root, mode=0o700, exist_ok=False)
        os.chmod(run_root, 0o700)
        _fsync_directory(run_root)
        _write_source_evidence(run_root, manifest, media_manifest)
        _mkdir_durable(target.parent, mode=0o700)
        initialise_target(target)
    except Exception as error:
        failed = StageResult("runner", RunStatus.FAILED, error=str(error))
        if run_root.is_dir():
            try:
                _write_failed_final_report(run_root, [failed], [])
            except Exception:
                pass
        return MigrationResult(run_id, RunStatus.FAILED, target, (failed,))
    engine = create_engine(
        _sqlite_url(target),
        connect_args={"check_same_thread": False},
        poolclass=sa.pool.NullPool,
    )
    sa.event.listen(engine, "connect", _enable_sqlite_foreign_keys)
    issue_ids: list[str] = []
    report_counts: dict[str, int] = {}

    def refresh_report_counts() -> None:
        nonlocal report_counts
        try:
            with (
                closing(sqlite3.connect(source_db)) as failure_source,
                failure_source,
                Session(engine) as failure_session,
            ):
                report_counts = _report_counts(
                    failure_source,
                    failure_session,
                    stage_results,
                    issue_ids,
                )
        except Exception:
            report_counts = {"issues": len(issue_ids)}
            report_counts.update(
                {f"stage:{result.stage}:processed": result.processed for result in stage_results}
            )

    try:
        stopped: StageResult | None = None
        blocked = False
        digest: str | None = None
        with open_source(source_db, config=config) as source:
            current_manifest, current_media_digest, _ = _source_manifest(
                source_db, source_media, config
            )
            if (
                current_manifest.source_sha256 != manifest.source_sha256
                or current_manifest.source_identity_digest != manifest.source_identity_digest
                or current_media_digest != media_digest
            ):
                raise RuntimeError("source or media changed after manifest creation")
            bundle = MappingBundle.load(source_connection=source)
            bundle.copy_to(run_root)
            ledger = DispositionLedger(
                expected_sources=_stage_sources(
                    source,
                    config,
                    include_retired=archive_destination is not None,
                )
            )
            identity = source_identity_for(
                manifest.schema_signature,
                manifest.ordered_row_digests,
                media_digest,
            )
            known_issues = (
                tuple(
                    family_decision_issues(
                        source,
                        batch_size=config.batch_size,
                        max_family_members=config.max_family_members,
                    )
                )
                + identity_decision_issues(source, bundle, batch_size=config.batch_size)
                + sevadars_decision_issues(source, bundle, source_media)
                + evidence_decision_issues(source, source_media)
                + operations_decision_issues(
                    source,
                    batch_size=config.batch_size,
                )
                + attendance_decision_issues(
                    source,
                    decisions=tuple(decisions),
                    source_system=source_system,
                    batch_size=config.batch_size,
                )
            )
            known_centre_ids = tuple(
                value
                for row in source.execute('SELECT "centre_id" FROM "configmgmt_centre"')
                for value in (
                    str(row[0]),
                    str(source_to_target_id(source_system, "configmgmt_centre", row[0])),
                )
            )
            validated_decisions = validate_decisions(
                decisions,
                identity,
                known_issues,
                known_centre_ids=known_centre_ids,
            )
            resolved_path = run_root / "resolved-decisions.json"
            _atomic_json_write(
                resolved_path,
                _json_value(validated_decisions),
            )
            media_ledger = _build_media_ledger(
                source,
                media_manifest,
                source_media,
                validated_decisions,
            )
            with Session(engine) as session:
                context = MigrationContext(
                    source_system,
                    session,
                    run_root / "target" / "media",
                    ledger,
                    mapping_bundle=bundle,
                    decisions=validated_decisions,
                    source_media_root=source_media,
                    media_ledger=media_ledger,
                )
                for issue in known_issues:
                    if issue.kind in {"PHOTO_MEDIA_MISSING", "PHOTO_MEDIA_INVALID"}:
                        context.add_issue(issue)
                database_centre_metadata: dict[str, str] = {
                    "requested_code": database_centre_code,
                }
                _database_centre_state: str | None = None
                ledger_outcomes = ledger.disposition_counts() if progress is not None else {}
                for stage in STAGE_ORDER:
                    if stage == "archive" and archive_destination is None:
                        continue
                    if stage == "reference":
                        result = migrate_reference(context, source, batch_size=config.batch_size)
                        stage_results.append(result)
                        ledger_outcomes = _send_progress(progress, result, ledger, ledger_outcomes)
                        if result.status is RunStatus.BLOCKED:
                            blocked = True
                            break
                        if result.status is RunStatus.FAILED:
                            stopped = result
                            break
                        try:
                            database_centre_metadata, _database_centre_state = (
                                _configure_database_centre(session, database_centre_code)
                            )
                        except Exception as error:
                            stopped = StageResult(
                                "database-centre",
                                RunStatus.FAILED,
                                error=str(error),
                            )
                            stage_results.append(stopped)
                            _send_progress(progress, stopped, ledger, ledger_outcomes)
                            break
                        continue
                    if stage == "sevadars" and _database_centre_state is None:
                        raise RuntimeError("database centre state is unavailable")
                    result = (
                        migrate_archive(
                            context,
                            source,
                            destination=run_root / "retired-archive.zip",
                            passphrase_file=Path(passphrase_file),
                            mapping_bundle=bundle,
                            media_root=source_media,
                        )
                        if stage == "archive"
                        else migrate_identities(
                            context,
                            source,
                            validated_decisions,
                            batch_size=config.batch_size,
                        )
                        if stage == "identities"
                        else migrate_people(
                            context,
                            source,
                            validated_decisions,
                            batch_size=config.batch_size,
                            max_family_members=config.max_family_members,
                        )
                        if stage == "people"
                        else migrate_sevadars(
                            context,
                            source,
                            validated_decisions,
                            database_centre_state=_database_centre_state,
                        )
                        if stage == "sevadars"
                        else migrate_references(context)
                        if stage == "references"
                        else migrate_cards(
                            context,
                            source,
                            validated_decisions,
                            batch_size=config.batch_size,
                        )
                        if stage == "cards"
                        else migrate_evidence(context, source, validated_decisions)
                        if stage == "evidence"
                        else migrate_operations(
                            context,
                            source,
                            validated_decisions,
                            batch_size=config.batch_size,
                        )
                        if stage == "operations"
                        else migrate_attendance(
                            context,
                            source,
                            validated_decisions,
                            batch_size=config.batch_size,
                        )
                        if stage == "attendance"
                        else migrate_admin_log(context, source, batch_size=config.batch_size)
                    )
                    if stage == "archive" and result.status is RunStatus.SUCCEEDED:
                        archive_staged = True
                    stage_results.append(result)
                    ledger_outcomes = _send_progress(progress, result, ledger, ledger_outcomes)
                    if result.status is RunStatus.BLOCKED:
                        blocked = True
                    if result.status is RunStatus.FAILED:
                        stopped = result
                        break
                card_reconciliation = _verify_cards_reconciliation(source, session, ledger)
                if not card_reconciliation["ok"]:
                    blocked = True
                    reconciliation_issue = "cards_projection_invariant"
                    if reconciliation_issue not in issue_ids:
                        issue_ids.append(reconciliation_issue)
                    stage_results.append(
                        StageResult(
                            "cards-reconciliation",
                            RunStatus.BLOCKED,
                            issue_ids=(reconciliation_issue,),
                        )
                    )
                invalid_seva_ids = (
                    frozenset(
                        str(record["source_primary_key"])
                        for record in context.ledger.iter_records(source_table="sevamgmt_seva")
                        if record["disposition"]
                        in {Disposition.QUARANTINED.value, Disposition.ARCHIVED_EXCEPTION.value}
                    )
                    if context.ledger is not None
                    else frozenset()
                )
                attendance_reconciliation = reconcile_attendance(
                    source,
                    session,
                    source_system,
                    batch_size=config.batch_size,
                    decisions=validated_decisions,
                    invalid_seva_ids=invalid_seva_ids,
                )
                if not attendance_reconciliation["ok"]:
                    blocked = True
                    reconciliation_issue = "attendance_projection_invariant"
                    if reconciliation_issue not in issue_ids:
                        issue_ids.append(reconciliation_issue)
                    stage_results.append(
                        StageResult(
                            "attendance-reconciliation",
                            RunStatus.BLOCKED,
                            issue_ids=(reconciliation_issue,),
                        )
                    )
                final_media_digest = media_manifest_digest(
                    build_media_manifest(
                        source_media,
                        chunk_size=config.hash_chunk_size,
                    )
                )
                if final_media_digest != media_digest:
                    raise RuntimeError("source media changed during migration")
                _verify_foreign_keys(engine)
                _write_media_references(run_root, context.media_references)
                write_ledgers(run_root, ledger, media_ledger)
                report_issues = _unresolved_issues(context.issues, validated_decisions)
                write_issue_artifacts(run_root, report_issues)
                report_status = (
                    RunStatus.FAILED
                    if stopped is not None
                    else RunStatus.BLOCKED
                    if blocked
                    else RunStatus.SUCCEEDED
                )
                issue_ids = [issue.issue_id for issue in report_issues]
                if not card_reconciliation["ok"] and "cards_projection_invariant" not in issue_ids:
                    issue_ids.append("cards_projection_invariant")
                if (
                    not attendance_reconciliation["ok"]
                    and "attendance_projection_invariant" not in issue_ids
                ):
                    issue_ids.append("attendance_projection_invariant")
                if stopped is None:
                    ledger.seal()
                report_counts = _report_counts(source, session, stage_results, issue_ids)
                _write_final_report(
                    run_root,
                    report_status,
                    stage_results,
                    issue_ids,
                    reconciliation={"database_centre": database_centre_metadata},
                    counts=report_counts,
                )
                assignment_disposition_breakdown = _assignment_disposition_breakdown(ledger)
                assignment_disposition_total = sum(assignment_disposition_breakdown.values())
                reconciliation_detail: Mapping[str, object] | None = None
                assignment_projection_digest: str | None = None
                if stopped is None:
                    observed_assignments = int(
                        source.execute('SELECT COUNT(*) FROM "sevamgmt_seva"').fetchone()[0]
                    )
                    if assignment_disposition_total != observed_assignments:
                        blocked = True
                        reconciliation_issue = "operations_assignment_count_invariant"
                        if reconciliation_issue not in issue_ids:
                            issue_ids.append(reconciliation_issue)
                        stage_results.append(
                            StageResult(
                                "operations-reconciliation",
                                RunStatus.BLOCKED,
                                issue_ids=(reconciliation_issue,),
                            )
                        )
                        reconciliation_detail = {
                            "issue": reconciliation_issue,
                            "observed_assignments": observed_assignments,
                            "expected_assignments": observed_assignments,
                            "assignment_disposition_total": assignment_disposition_total,
                            "assignment_disposition_breakdown": assignment_disposition_breakdown,
                        }
                if stopped is None and not blocked:
                    if _media_reconciliation_blocked(media_ledger):
                        blocked = True
                        reconciliation_detail = {
                            "issue": "media_review_gate",
                            "review_count": sum(
                                entry.disposition == "REVIEW" for entry in media_ledger
                            ),
                            "assignment_disposition_breakdown": assignment_disposition_breakdown,
                            "assignment_disposition_total": assignment_disposition_total,
                        }
                    else:
                        _verify_sevadar_reconciliation(source, session, source_system)
                        if not _verify_operations_reconciliation(source, session, ledger):
                            blocked = True
                            reconciliation_issue = "operations_assignment_count_invariant"
                            if reconciliation_issue not in issue_ids:
                                issue_ids.append(reconciliation_issue)
                            stage_results.append(
                                StageResult(
                                    "operations-reconciliation",
                                    RunStatus.BLOCKED,
                                    issue_ids=(reconciliation_issue,),
                                )
                            )
                            reconciliation_detail = {
                                "issue": reconciliation_issue,
                                "observed_assignments": int(
                                    source.execute(
                                        'SELECT COUNT(*) FROM "sevamgmt_seva"'
                                    ).fetchone()[0]
                                ),
                                "expected_assignments": observed_assignments,
                                "assignment_disposition_total": assignment_disposition_total,
                                "assignment_disposition_breakdown": (
                                    assignment_disposition_breakdown,
                                ),
                            }
                        else:
                            assignment_projection_digest = _assignment_projection_digest(
                                source,
                                session,
                                ledger,
                                source_system,
                                bundle,
                                validated_decisions,
                            )
                            digest = reconciliation_digest(session)
                            revision = application_revision or os.getenv("APP_REVISION")
                            if not revision:
                                raise RuntimeError(
                                    "APP_REVISION is required before candidate sealing"
                                )
                            session.commit()
                            with session.begin():
                                session.add(
                                    MigrationProvenance(
                                        id=str(uuid.uuid4()),
                                        run_id=run_id,
                                        source_identity_digest=manifest.source_identity_digest,
                                        source_schema_digest=manifest.schema_signature,
                                        source_media_digest=media_digest,
                                        mapping_version="v1",
                                        application_revision=revision,
                                        completed_at=datetime.now(timezone.utc),
                                        reconciliation_digest=digest,
                                    )
                                )
                            report_counts = _report_counts(
                                source, session, stage_results, issue_ids
                            )
                if stopped is None and blocked and reconciliation_detail is None:
                    reconciliation_detail = {
                        "issue": "stage_blocked",
                        "expected_assignments": (
                            int(
                                source.execute('SELECT COUNT(*) FROM "sevamgmt_seva"').fetchone()[0]
                            )
                            if stopped is None
                            else assignment_disposition_total
                        ),
                        "assignment_disposition_total": assignment_disposition_total,
                        "assignment_disposition_breakdown": assignment_disposition_breakdown,
                    }
                if reconciliation_detail is not None:
                    reconciliation_detail = dict(reconciliation_detail)
                    reconciliation_detail["database_centre"] = database_centre_metadata
                    reconciliation_detail["attendance_reconciliation"] = attendance_reconciliation
                    reconciliation_detail["card_reconciliation"] = card_reconciliation
                if reconciliation_detail is not None:
                    report_counts = _report_counts(source, session, stage_results, issue_ids)
                    _write_final_report(
                        run_root,
                        RunStatus.BLOCKED,
                        stage_results,
                        issue_ids,
                        reconciliation=reconciliation_detail,
                        counts=report_counts,
                    )
        if archive_published and (stopped is not None or blocked):
            _remove_published_archive(Path(archive_destination))
        if stopped is not None:
            engine.dispose()
            return MigrationResult(run_id, RunStatus.FAILED, target, tuple(stage_results))
        if blocked:
            engine.dispose()
            return MigrationResult(run_id, RunStatus.BLOCKED, target, tuple(stage_results))
        assert digest is not None
        target_checks = run_target_checks(
            target,
            expected_alembic_head=current_alembic_head(),
            uniqueness=(("alembic_version", ("version_num",)),),
            invariants=(
                (
                    "alembic_head_present",
                    "SELECT 1 WHERE (SELECT count(*) FROM alembic_version) < 1",
                ),
            ),
        )
        if not target_checks["ok"]:
            _write_final_report(
                run_root,
                RunStatus.BLOCKED,
                stage_results,
                issue_ids,
                reconciliation={
                    "database_centre": database_centre_metadata,
                    "source_comparison": {"ok": False, "checks": target_checks},
                },
                counts=report_counts,
            )
            engine.dispose()
            return MigrationResult(run_id, RunStatus.BLOCKED, target, tuple(stage_results))
        ledger_records = ledger.records()
        ledger_requires_archive = archive_destination is not None and any(
            entry.get("disposition")
            in {
                "ARCHIVED_EXCEPTION",
                "SECURITY_RETIRED",
                "RETAIN",
                "SKIP",
                "REVIEW",
                "QUARANTINED",
                "TRANSFORMED",
            }
            for entry in ledger_records
        )
        ledger_publishable = all(
            result.status in {RunStatus.SUCCEEDED, RunStatus.SEALED} for result in stage_results
        ) and (not ledger_requires_archive or archive_staged)
        if not ledger_publishable:
            _write_final_report(
                run_root,
                RunStatus.BLOCKED,
                stage_results,
                issue_ids,
                reconciliation={
                    "database_centre": database_centre_metadata,
                    "ledger": {
                        "publishable": False,
                        "archive_required": ledger_requires_archive,
                        "archive_staged": archive_staged,
                    },
                },
                counts=report_counts,
            )
            engine.dispose()
            return MigrationResult(run_id, RunStatus.BLOCKED, target, tuple(stage_results))
        final_reconciliation = {
            "database_centre": database_centre_metadata,
            "assignment_projection_digest": assignment_projection_digest,
            "assignment_disposition_breakdown": assignment_disposition_breakdown,
            "assignment_disposition_total": assignment_disposition_total,
            "ledger": {"publishable": ledger_publishable},
            "source_comparison": {
                "ok": bool(
                    target_checks["ok"]
                    and card_reconciliation["ok"]
                    and attendance_reconciliation["ok"]
                ),
                "checks": target_checks,
                "mapped_reconciliation": {
                    "cards": card_reconciliation,
                    "attendance": attendance_reconciliation,
                    "assignment_projection_digest": assignment_projection_digest,
                },
                "reconciliation_digest": digest,
            },
            "card_reconciliation": card_reconciliation,
            "attendance_reconciliation": attendance_reconciliation,
        }
        _write_final_report(
            run_root,
            RunStatus.SEALED,
            stage_results,
            issue_ids,
            reconciliation=final_reconciliation,
            counts=report_counts,
        )
        candidate = _candidate_manifest(target, run_root, run_id, final_reconciliation)
        published_media = False
        published_target = False
        try:
            candidate_media_digest, candidate_media_count = _media_tree_digest(
                run_root / "target" / "media"
            )
            candidate_payload = json.loads(candidate.read_text())
            if (
                candidate_media_digest != candidate_payload["media_sha256"]
                or candidate_media_count != candidate_payload["media_file_count"]
            ):
                raise RuntimeError("candidate media changed before publication")
            _seal_evidence(run_root)
            sealed_media_digest, sealed_media_count = _media_tree_digest(
                run_root / "target" / "media"
            )
            if (
                sealed_media_digest != candidate_payload["media_sha256"]
                or sealed_media_count != candidate_payload["media_file_count"]
            ):
                raise RuntimeError("candidate media changed while sealing")
            sealed = True
            if not publish:
                engine.dispose()
                return MigrationResult(
                    run_id, RunStatus.SEALED, target, tuple(stage_results), digest, candidate
                )
            if archive_staged:
                archive_published = _publish_staged_archive(
                    run_root / "retired-archive.zip",
                    Path(archive_destination),
                    Path(passphrase_file),
                )
            media_root = destination_db.parent / "media"
            _validate_migration_storage_contract(media_root)
            if os.path.lexists(media_root):
                raise TargetError(f"published media root already exists: {media_root}")
            media_root.mkdir(mode=0o700)
            published_media = True
            _publish_media_tree(
                run_root / "target" / "media" / "blobs",
                media_root / "blobs",
            )
            os.chmod(media_root, 0o500)
            _fsync_directory(media_root)
            _publish_target(target, destination_db)
            published_target = True
        except Exception as error:
            failure_error: Exception = error
            if archive_published:
                try:
                    _remove_published_archive(Path(archive_destination))
                except Exception as cleanup_error:
                    failure_error = TargetError(
                        f"{error}; archive rollback failed: {cleanup_error}"
                    )
            if published_target:
                try:
                    _remove_published_target(destination_db)
                except Exception as cleanup_error:
                    failure_error = TargetError(
                        f"{failure_error}; target rollback failed: {cleanup_error}"
                    )
            if published_media:
                media_destination = destination_db.parent / "media"
                try:
                    _remove_published_media(media_destination)
                except Exception as cleanup_error:
                    failure_error = TargetError(
                        f"{failure_error}; media rollback failed: {cleanup_error}"
                    )
            receipt: Path | None = None
            try:
                receipt = _write_publication_failure_receipt(
                    destination_db, target, run_id, failure_error
                )
            except Exception:
                pass
            failure = str(failure_error)
            if receipt is not None:
                failure = f"{failure} (failure receipt: {receipt})"
            failed = StageResult("runner", RunStatus.FAILED, error=failure)
            stage_results.append(failed)
            refresh_report_counts()
            try:
                _write_failed_final_report(run_root, stage_results, issue_ids, counts=report_counts)
            except Exception:
                pass
            engine.dispose()
            return MigrationResult(run_id, RunStatus.FAILED, target, tuple(stage_results))
        engine.dispose()
        return MigrationResult(
            run_id, RunStatus.SEALED, destination_db, tuple(stage_results), digest, candidate
        )
    except Exception as error:
        failed = StageResult("runner", RunStatus.FAILED, error=str(error))
        stage_results.append(failed)
        refresh_report_counts()
        engine.dispose()
        if sealed:
            try:
                _write_failed_final_report(run_root, stage_results, issue_ids, counts=report_counts)
            except Exception:
                pass
            return MigrationResult(run_id, RunStatus.FAILED, target, tuple(stage_results))
        if archive_published:
            try:
                _remove_published_archive(Path(archive_destination))
            except Exception:
                pass
        candidate_root = run_root / "target"
        try:
            _remove_candidate_tree(candidate_root)
        except Exception:
            pass
        try:
            _write_failed_final_report(run_root, stage_results, issue_ids, counts=report_counts)
        except Exception:
            pass
        return MigrationResult(run_id, RunStatus.FAILED, target, tuple(stage_results))


create_target = initialise_target
run = run_migration

__all__ = [
    "MigrationResult",
    "TargetError",
    "create_target",
    "initialise_target",
    "reconciliation_digest",
    "run",
    "run_migration",
]
