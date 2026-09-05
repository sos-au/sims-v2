"""Standalone, fresh-target legacy migration runner."""

from __future__ import annotations

import gc

import hashlib
import json
import os
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlmodel import Session, create_engine

from app.legacy_migration.context import MigrationContext
from app.legacy_migration.manifest import build_media_manifest, media_manifest_digest
from app.legacy_migration.source import SourceConfig, SourceManifest, build_source_manifest, open_source
from app.legacy_migration.stages import STAGE_ORDER, migrate_people, migrate_reference
from app.legacy_migration.types import RunStatus, StageResult
from app.models.migration_provenance import MigrationProvenance


class TargetError(ValueError):
    """Raised when a destination is not a new run-owned target."""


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


def _sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.resolve()}"


def _assert_fresh_target(path: Path) -> None:
    if path.exists():
        if path.is_symlink():
            raise TargetError("destination database must not be a symlink")
        if path.is_dir():
            raise TargetError("destination database must be a file")
        if path.stat().st_size:
            raise TargetError("destination target must be empty and run-owned")
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    if parent.is_symlink():
        raise TargetError("destination parent must not be a symlink")


def initialise_target(destination_db: Path) -> Path:
    """Create a blank target and upgrade it through the normal Alembic head."""
    path = Path(destination_db).expanduser()
    _assert_fresh_target(path)
    path.touch(mode=0o600, exist_ok=True)
    os.chmod(path, 0o600)
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parent.parent / "alembic"))
    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = _sqlite_url(path)
    try:
        command.upgrade(config, "head")
    except Exception as error:
        raise TargetError(f"could not initialise destination through Alembic: {path}") from error
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url
        gc.collect()
    return path


def _json_value(value: Any) -> Any:
    if isinstance(value, (datetime,)):
        return value.isoformat()
    if hasattr(value, "value"):
        return value.value
    return value


def reconciliation_digest(session: Session) -> str:
    """Hash semantic projections, excluding operational provenance and audit times."""
    tables = (
        "centre",
        "legacy_configuration_code",
        "suburb",
        "sangat",
        "sangat_address",
        "family",
        "family_sangat",
    )
    inspected = sa.inspect(session.get_bind())
    payload: list[dict[str, Any]] = []
    for table_name in tables:
        columns = [column["name"] for column in inspected.get_columns(table_name)]
        columns = [name for name in columns if name not in {"created_at", "updated_at"}]
        selected = ", ".join(f'"{name}"' for name in columns)
        query = sa.text(
            f'SELECT {selected} FROM "{table_name}" ORDER BY "id"'
        )
        rows = session.connection().execute(query).all()
        payload.append(
            {
                "table": table_name,
                "columns": columns,
                "rows": [[_json_value(value) for value in row] for row in rows],
            }
        )
    encoded = json.dumps(
        payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(b"legacy-reconciliation-v1\0" + encoded).hexdigest()


def _checkpoint_and_digest(path: Path) -> str:
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA wal_checkpoint(FULL)")
        connection.commit()
    finally:
        connection.close()
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1_048_576):
            digest.update(chunk)
    return digest.hexdigest()


def _candidate_manifest(path: Path, run_id: str, reconciliation: str) -> Path:
    manifest = path.with_name(f"{path.name}.candidate-manifest.json")
    payload = {
        "run_id": run_id,
        "database": path.name,
        "database_sha256": _checkpoint_and_digest(path),
        "reconciliation_digest": reconciliation,
    }
    manifest.write_text(
        json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    os.chmod(manifest, 0o600)
    return manifest


def _source_manifest(
    source_db: Path, source_media: Path, config: SourceConfig
) -> tuple[SourceManifest, str]:
    media = build_media_manifest(source_media, chunk_size=config.hash_chunk_size)
    digest = media_manifest_digest(media)
    return (
        build_source_manifest(source_db, config=config, media_manifest_digest=digest),
        digest,
    )


def run_migration(
    source_db: Path,
    source_media: Path,
    destination_db: Path,
    *,
    source_system: str = "legacy-django",
    source_config: SourceConfig | None = None,
    application_revision: str | None = None,
) -> MigrationResult:
    """Validate immutable inputs, migrate ordered stages and seal a fresh target."""
    source_db = Path(source_db).expanduser()
    source_media = Path(source_media).expanduser()
    destination_db = Path(destination_db).expanduser()
    config = source_config or SourceConfig()
    manifest, media_digest = _source_manifest(source_db, source_media, config)
    run_id = uuid.uuid4().hex
    target = initialise_target(destination_db)
    engine = create_engine(_sqlite_url(target), connect_args={"check_same_thread": False})
    stage_results: list[StageResult] = []
    try:
        stopped: StageResult | None = None
        digest: str | None = None
        with open_source(source_db, config=config) as source, Session(engine) as session:
            context = MigrationContext(source_system, session, target.parent, None)
            for stage in STAGE_ORDER:
                result = (
                    migrate_reference(context, source)
                    if stage == "reference"
                    else migrate_people(context, source)
                )
                stage_results.append(result)
                if result.status in {RunStatus.FAILED, RunStatus.BLOCKED}:
                    stopped = result
                    break
            if stopped is None:
                digest = reconciliation_digest(session)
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
                            application_revision=application_revision
                            or os.getenv("APP_REVISION", "unknown"),
                            completed_at=datetime.now(timezone.utc),
                            reconciliation_digest=digest,
                        )
                    )
        engine.dispose()
        if stopped is not None:
            return MigrationResult(run_id, stopped.status, target, tuple(stage_results))
        assert digest is not None
        candidate = _candidate_manifest(target, run_id, digest)
        return MigrationResult(
            run_id, RunStatus.SEALED, target, tuple(stage_results), digest, candidate
        )
    except Exception as error:
        engine.dispose()
        failed = StageResult("runner", RunStatus.FAILED, error=str(error))
        return MigrationResult(run_id, RunStatus.FAILED, target, tuple(stage_results) + (failed,))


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
