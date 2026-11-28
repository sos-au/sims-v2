"""Deterministic reconciliation and candidate sealing for legacy migrations."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import tempfile
import zipfile
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from app.legacy_migration.archive import verify_archive
from app.legacy_migration.ledger import DispositionLedger
from app.legacy_migration.source import SOURCE_TABLES
from app.legacy_migration.types import Disposition

_SQLITE_SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")
MAX_EXPORT_MEMBERS = 10_000
MAX_EXPORT_TOTAL_BYTES = 8 * 1024 * 1024 * 1024
MAX_EXPORT_MEMBER_BYTES = 512 * 1024 * 1024


def safe_path(path: Path, *, must_exist: bool = False, directory: bool = False) -> Path:
    """Reject symlinked path components before any migration file operation."""
    candidate = Path(os.path.abspath(os.path.expanduser(path)))
    if os.path.lexists(candidate) and candidate.is_symlink():
        raise ValueError(f"unsafe symlink path: {candidate}")
    for parent in candidate.parents:
        if parent == candidate.anchor:
            break
        if os.path.lexists(parent) and parent.is_symlink():
            raise ValueError(f"unsafe symlink parent: {parent}")
    if must_exist and (
        not candidate.exists()
        or (directory and not candidate.is_dir())
        or (not directory and not candidate.is_file())
    ):
        raise ValueError(f"path does not meet required type: {candidate}")
    return candidate


def _parse_bounded_json(raw: bytes, *, max_bytes: int = 8 * 1024 * 1024) -> Any:
    if len(raw) > max_bytes:
        raise ValueError("JSON evidence is too large")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("JSON evidence must be UTF-8") from error
    depth = 0
    in_string = False
    escaped = False
    for character in text:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            continue
        if character == '"':
            in_string = True
        elif character in "[{":
            depth += 1
            if depth > 32:
                raise ValueError("JSON evidence nesting is too deep")
        elif character in "]}":
            depth -= 1
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError("JSON evidence is invalid") from error


def _read_bounded_json(path: Path, *, max_bytes: int = 8 * 1024 * 1024) -> Any:
    safe_file = safe_path(path, must_exist=True)
    return _parse_bounded_json(safe_file.read_bytes(), max_bytes=max_bytes)


_HEX = frozenset("0123456789abcdef")
_OPERATIONAL_KEYS = frozenset(
    {
        "run_id",
        "created_at",
        "updated_at",
        "timestamp",
        "timestamps",
        "ciphertext",
        "source_path",
        "target_path",
        "sqlite_path",
        "provenance",
        "operational_provenance",
    }
)


@dataclass(frozen=True, slots=True)
class StageSpec:
    """A fixed stage contract. Every stage must declare both sides of its boundary."""

    name: str
    source_tables: tuple[str, ...]
    target_models: tuple[str, ...] = ()
    artefacts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("stage name is required")
        if not self.source_tables:
            raise ValueError(f"stage {self.name} must declare source tables read")
        if not self.target_models and not self.artefacts:
            raise ValueError(f"stage {self.name} must declare target models or artefacts written")
        if any(
            not isinstance(value, str) or not value.strip()
            for value in (*self.source_tables, *self.target_models, *self.artefacts)
        ):
            raise ValueError(f"stage {self.name} contains an empty declaration")
        object.__setattr__(self, "source_tables", tuple(self.source_tables))
        object.__setattr__(self, "target_models", tuple(self.target_models))
        object.__setattr__(self, "artefacts", tuple(self.artefacts))


_FIXED_STAGE_DATA = (
    (
        "reference",
        ("configmgmt_codes", "configmgmt_centre", "configmgmt_address"),
        ("centre", "legacy_configuration_code", "suburb", "event_type", "seva_area"),
        (),
    ),
    (
        "identities",
        (
            "configmgmt_sotsuser",
            "configmgmt_sotsgroup",
            "configmgmt_sotsuser_groups",
            "configmgmt_sotsuser_user_permissions",
            "auth_group",
            "auth_group_permissions",
            "auth_permission",
            "django_content_type",
        ),
        (
            "user",
            "identity_account",
            "local_credential",
            "role",
            "user_centre_role",
            "role_permission",
        ),
        ("resolved-decisions.json",),
    ),
    (
        "people",
        ("sangat_person", "sangat_family", "sangat_family_member"),
        ("sangat", "sangat_address", "family", "family_sangat"),
        ("ledger.jsonl",),
    ),
    (
        "sevadars",
        ("sevamgmt_sevadar", "sevamgmt_sevadar_languages"),
        (
            "sevadar",
            "language",
            "sevadar_language",
            "emergency_contact",
            "qr_credential",
        ),
        ("ledger.jsonl",),
    ),
    (
        "references",
        ("sangat_person", "sangat_family", "sevamgmt_sevadar"),
        ("external_identifier_alias", "identifier_namespace"),
        (),
    ),
    ("cards", ("sevamgmt_sevadar_idcard",), ("id_card", "id_card_event"), ("ledger.jsonl",)),
    (
        "evidence",
        (
            "sevamgmt_certificate",
            "sevamgmt_sevadar_certificate",
            "sevamgmt_sevadardoc",
            "sevamgmt_sevadar_document",
        ),
        ("document", "certificate", "sevadar_document"),
        ("media-ledger.jsonl",),
    ),
    (
        "operations",
        ("sevamgmt_event", "sevamgmt_seva_area_detail", "sevamgmt_seva", "sevamgmt_waitlist"),
        (
            "event",
            "seva",
            "waitlist_type",
            "waitlist_entry",
            "waitlist_seva_restriction",
            "waitlist_contact_attempt",
        ),
        ("ledger.jsonl",),
    ),
    (
        "attendance",
        ("attandancemgmt_attendance", "attandancemgmt_sangat_attendance"),
        ("sevadar_attendance", "sangat_attendance"),
        ("ledger.jsonl",),
    ),
    ("admin_log", ("django_admin_log",), ("audit_log",), ("ledger.jsonl",)),
    (
        "archive",
        (
            "sevamgmt_sevadar_availability",
            "sevamgmt_skill",
            "sevamgmt_sevadar_skills",
            "configmgmt_dataimport",
            "django_migrations",
            "django_session",
        ),
        (),
        ("retired-archive.zip",),
    ),
)
FIXED_STAGE_REGISTRY = tuple(StageSpec(*item) for item in _FIXED_STAGE_DATA)
STAGE_REGISTRY = FIXED_STAGE_REGISTRY


def validate_stage_registry(
    registry: Iterable[StageSpec] = FIXED_STAGE_REGISTRY,
) -> tuple[StageSpec, ...]:
    stages = tuple(registry)
    if not stages or len({stage.name for stage in stages}) != len(stages):
        raise ValueError("stage registry must contain unique non-empty stages")
    for stage in stages:
        if not isinstance(stage, StageSpec):
            raise TypeError("stage registry entries must be StageSpec values")
        StageSpec(stage.name, stage.source_tables, stage.target_models, stage.artefacts)
    if stages == FIXED_STAGE_REGISTRY:
        covered = {table for stage in stages for table in stage.source_tables}
        missing = set(SOURCE_TABLES) - covered
        if missing:
            raise ValueError(f"fixed stage registry omits source tables: {sorted(missing)}")
    return stages


def _normalise(value: Any, *, root: bool = False) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): _normalise(item)
            for key, item in sorted(value.items(), key=lambda item: str(item[0]))
            if str(key) not in _OPERATIONAL_KEYS
        }
    if isinstance(value, (list, tuple, set, frozenset)):
        values = [_normalise(item) for item in value]
        return sorted(
            values,
            key=lambda item: json.dumps(
                item, ensure_ascii=True, sort_keys=True, separators=(",", ":")
            ),
        )
    if hasattr(value, "value"):
        return _normalise(value.value)
    if isinstance(value, Path):
        return value.name
    if isinstance(value, bytes):
        return {"sha256": hashlib.sha256(value).hexdigest(), "size": len(value)}
    return value


def reconciliation_payload(
    *,
    source: Mapping[str, Any] | None = None,
    target: Mapping[str, Any] | None = None,
    ledger: Iterable[Mapping[str, Any]] = (),
    media: Iterable[Mapping[str, Any]] = (),
    archive: Iterable[Mapping[str, Any]] = (),
    security_retired: Iterable[Mapping[str, Any]] = (),
    decisions: Iterable[Mapping[str, Any]] = (),
    issues: Iterable[Mapping[str, Any]] = (),
    checks: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build semantic inputs only; IDs and operational provenance are excluded."""
    rows = [dict(row) for row in ledger]
    media_rows = [dict(row) for row in media]
    archived = [dict(row) for row in archive]
    retired = [dict(row) for row in security_retired]
    payload = {
        "format": "legacy-reconciliation-v2",
        "source": _normalise(source or {}),
        "target": _normalise(target or {}),
        "ledger": _normalise(rows),
        "media": _normalise(media_rows),
        "archive": _normalise(archived),
        "security_retired": _normalise(retired),
        "decisions": _normalise(list(decisions)),
        "issues": _normalise(list(issues)),
        "checks": _normalise(checks or {}),
    }
    return payload


def reconciliation_payload_digest(payload: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        _normalise(payload), ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(b"legacy-reconciliation-payload-v2\0" + encoded).hexdigest()


semantic_reconciliation_digest = reconciliation_payload_digest


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _is_sqlite_sidecar(path: Path | PurePosixPath) -> bool:
    return any(path.name.endswith(suffix) for suffix in _SQLITE_SIDECAR_SUFFIXES)


def _reject_sqlite_sidecars(path: Path) -> None:
    for suffix in _SQLITE_SIDECAR_SUFFIXES:
        sidecar = Path(f"{path}{suffix}")
        if os.path.lexists(sidecar):
            raise ValueError("SQLite sidecar files are not allowed")


def _count_rows(path: Path) -> dict[str, int]:
    with closing(sqlite3.connect(path)) as connection, connection:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        return {
            table: int(connection.execute(f' SELECT count(*) FROM "{table}"').fetchone()[0])
            for table in sorted(tables)
            if not table.startswith("sqlite_")
        }


def run_target_checks(
    target: Path | sqlite3.Connection,
    *,
    expected_alembic_head: str | None = None,
    uniqueness: Sequence[tuple[str, Sequence[str]]] = (),
    invariants: Iterable[tuple[str, str]] = (),
) -> dict[str, Any]:
    """Run bounded SQLite integrity, FK, head, uniqueness and business checks."""
    close = False
    if isinstance(target, (str, Path)):
        database = safe_path(Path(target), must_exist=True)
        sidecars = any(
            os.path.lexists(f"{database}{suffix}") for suffix in _SQLITE_SIDECAR_SUFFIXES
        )
        mode = "mode=ro" if sidecars else "mode=ro&immutable=1"
        connection = sqlite3.connect(f"file:{database}?{mode}", uri=True)
        close = True
    else:
        connection = target
    try:
        integrity = str(connection.execute("PRAGMA integrity_check").fetchone()[0])
        foreign_keys = [
            tuple(row) for row in connection.execute("PRAGMA foreign_key_check").fetchmany(1000)
        ]
        alembic_head: str | None = None
        if connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version'"
        ).fetchone():
            rows = connection.execute(
                "SELECT version_num FROM alembic_version ORDER BY version_num"
            ).fetchall()
            alembic_head = ",".join(str(row[0]) for row in rows)
        unique_failures: list[str] = []
        for table, columns in uniqueness:
            names = tuple(columns)
            columns_sql = ",".join('"' + name.replace('"', '""') + '"' for name in names)
            if connection.execute(
                f'SELECT 1 FROM "{table}" GROUP BY {columns_sql} HAVING count(*) > 1 LIMIT 1'
            ).fetchone():
                unique_failures.append(f"{table}:{','.join(names)}")
        invariant_failures: list[str] = []
        for name, query in invariants:
            if connection.execute(query).fetchone():
                invariant_failures.append(name)
        checks = {
            "integrity_check": integrity == "ok",
            "foreign_key_check": not foreign_keys,
            "alembic_head": alembic_head,
            "alembic_head_match": expected_alembic_head is None
            or alembic_head == expected_alembic_head,
            "uniqueness": not unique_failures,
            "business_invariants": not invariant_failures,
            "foreign_key_violations": foreign_keys,
            "uniqueness_failures": unique_failures,
            "invariant_failures": invariant_failures,
        }
        checks["ok"] = all(
            (
                checks["integrity_check"],
                checks["foreign_key_check"],
                checks["alembic_head_match"],
                checks["uniqueness"],
                checks["business_invariants"],
            )
        )
        return checks
    finally:
        if close:
            connection.close()


def reconcile_ledgers(
    ledger: DispositionLedger | Iterable[Mapping[str, Any]],
    *,
    archive_projection: Iterable[Mapping[str, Any]] = (),
    security_retired: Iterable[Mapping[str, Any]] = (),
    media_projection: Iterable[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    records = list(ledger.records() if isinstance(ledger, DispositionLedger) else ledger)
    archived = list(archive_projection)
    retired = list(security_retired)
    media_rows = list(media_projection)
    allowed_dispositions = {item.value for item in Disposition}
    invalid_dispositions = sorted(
        {
            str(row.get("disposition", "UNKNOWN"))
            for row in records
            if not isinstance(row, Mapping)
            or str(row.get("disposition", "UNKNOWN")) not in allowed_dispositions
        }
    )
    counts = Counter(str(row.get("disposition", "UNKNOWN")) for row in records)
    media_allowed_dispositions = {
        "MIGRATE",
        "REUSE",
        "RETAIN",
        "SKIP",
        "REVIEW",
        "ARCHIVED_RETIRED",
        "QUARANTINED",
        "MISSING_APPROVED",
    }
    invalid_media_dispositions = sorted(
        {
            str(row.get("disposition", "UNKNOWN"))
            for row in media_rows
            if not isinstance(row, Mapping)
            or str(row.get("disposition", "UNKNOWN")) not in media_allowed_dispositions
        }
    )
    media_quarantined = sum(
        str(row.get("disposition")) in {"QUARANTINED", "REVIEW"} for row in media_rows
    )
    quarantined = [row for row in records if row.get("disposition") in {"QUARANTINED", "REVIEW"}]
    archive_keys = {str(row.get("archive_ref")) for row in archived if row.get("archive_ref")}
    archive_refs = {
        ref for row in records for ref in str(row.get("archive_ref") or "").split("|") if ref
    }
    ledger_security_digests = {
        str(row.get("archive_ref")).rsplit("sha256:", 1)[1]
        for row in records
        if row.get("disposition") == "SECURITY_RETIRED"
        and "sha256:" in str(row.get("archive_ref") or "")
    }
    security_digests = sorted(ledger_security_digests)
    ledger_security_row_hashes = {
        str(row.get("source_row_hash"))
        for row in records
        if row.get("disposition") == "SECURITY_RETIRED" and row.get("source_row_hash")
    }
    projected_security_row_hashes: set[str] = set()
    for row in retired:
        if isinstance(row.get("row_digests"), list):
            projected_security_row_hashes.update(str(digest) for digest in row["row_digests"])
        if row.get("source_row_hash"):
            projected_security_row_hashes.add(str(row["source_row_hash"]))
    archive_missing = sorted(archive_refs - archive_keys)
    if archive_refs and not archived:
        archive_missing.append("archive_projection_missing")
    if any(row.get("disposition") == "SECURITY_RETIRED" for row in records) and not retired:
        archive_missing.append("security_retired_projection_missing")
    projected_security_digests = {str(row.get("sha256")) for row in retired if row.get("sha256")}
    if projected_security_digests != ledger_security_digests:
        archive_missing.append("security_archive_digest_mismatch")
    if ledger_security_row_hashes != projected_security_row_hashes:
        archive_missing.append("security_retired_row_hash_mismatch")
    return {
        "counts": dict(sorted(counts.items())),
        "media_counts": dict(
            sorted(Counter(str(row.get("disposition", "UNKNOWN")) for row in media_rows).items())
        ),
        "total": len(records),
        "archive_projection_count": len(archived),
        "archive_references_missing": sorted(set(archive_missing)),
        "security_retired_digests": security_digests,
        "quarantined_count": len(quarantined) + media_quarantined,
        "invalid_dispositions": invalid_dispositions,
        "invalid_media_dispositions": invalid_media_dispositions,
        "publishable": not invalid_dispositions
        and not invalid_media_dispositions
        and not quarantined
        and not media_quarantined
        and not archive_missing,
    }


CANONICAL_MAPPING_FILES = (
    "tables.v1.json",
    "fields.v1.json",
    "codes.v1.json",
    "roles.v1.json",
    "decisions.schema.json",
)


def _mapping_bundle_files(root: Path) -> tuple[Path, ...]:
    bundle = root / "mapping-bundle"
    if not bundle.is_dir():
        raise ValueError("candidate mapping bundle is required")
    actual = {item.relative_to(bundle).as_posix() for item in bundle.rglob("*")}
    expected = set(CANONICAL_MAPPING_FILES)
    if actual != expected:
        raise ValueError("candidate mapping bundle must contain exact canonical files")
    return tuple(bundle / name for name in CANONICAL_MAPPING_FILES)


def _mapping_bundle_digest(artefacts: Mapping[str, Any]) -> str:
    expected = {f"mapping-bundle/{name}" for name in CANONICAL_MAPPING_FILES}
    names = {name for name in artefacts if name.startswith("mapping-bundle/")}
    if names != expected:
        raise ValueError("candidate mapping bundle evidence is incomplete")
    digest = hashlib.sha256()
    for name in sorted(expected):
        value = artefacts[name]
        digest.update(name.encode())
        digest.update(bytes.fromhex(str(value["sha256"])))
    return digest.hexdigest()


def create_candidate_manifest(
    run_path: Path,
    *,
    run_id: str | None = None,
    reconciliation: Mapping[str, Any] | None = None,
    archive_path: Path | None = None,
    mapping_paths: Iterable[Path] = (),
    decisions_path: Path | None = None,
    issue_details_path: Path | None = None,
) -> Path:
    root = safe_path(run_path, must_exist=True, directory=True)
    output = root / "candidate-manifest.json"
    if output.exists():
        raise ValueError("candidate manifest already exists and is immutable")
    candidates: list[Path] = []
    target = root / "target"
    if target.is_dir() and any(
        _is_sqlite_sidecar(item) for item in target.rglob("*") if item.is_file()
    ):
        raise ValueError("candidate target contains SQLite sidecar files")
    if target.is_dir():
        candidates.extend(item for item in target.rglob("*") if item.is_file())
    candidates.extend(
        item
        for item in (
            root / name
            for name in (
                "source-manifest.json",
                "media-manifest.jsonl",
                "media-references.json",
                "issues.json",
                "media-ledger.jsonl",
                "ledger.jsonl",
                "disposition.json",
                "issue-details.jsonl",
                "resolved-decisions.json",
                "final-report.json",
            )
        )
        if item.is_file()
    )
    candidates.extend(_mapping_bundle_files(root))
    if archive_path is not None and Path(archive_path).is_file():
        candidates.append(Path(archive_path))
    candidates.extend(Path(path) for path in mapping_paths if Path(path).is_file())
    if decisions_path is not None and Path(decisions_path).is_file():
        candidates.append(Path(decisions_path))
    if issue_details_path is not None and Path(issue_details_path).is_file():
        candidates.append(Path(issue_details_path))
    unique: dict[str, Path] = {}
    for path in candidates:
        resolved = path.resolve()
        if resolved == output.resolve():
            continue
        try:
            name = resolved.relative_to(root).as_posix()
        except ValueError as error:
            raise ValueError("candidate artefact must be inside run path") from error
        unique[name] = resolved
    artefacts = {
        name: {"sha256": _sha256(path), "size": path.stat().st_size}
        for name, path in sorted(unique.items())
    }
    target_database_files = (
        sorted(item for item in target.iterdir() if item.is_file()) if target.is_dir() else []
    )
    if len(target_database_files) != 1:
        raise ValueError("candidate target must contain exactly one database file")
    target_database_name = target_database_files[0].relative_to(root).as_posix()

    def digest_for(name: str) -> str | None:
        item = unique.get(name)
        return _sha256(item) if item is not None else None

    mappings_sha256 = _mapping_bundle_digest(artefacts)
    payload = dict(reconciliation or {})
    semantic_digest = reconciliation_payload_digest(payload)
    manifest = {
        "format": "legacy-candidate-v2",
        "run_id": run_id,
        "database": Path(target_database_name).name,
        "reconciliation_payload": payload,
        "reconciliation_digest": semantic_digest,
        "database_sha256": artefacts[target_database_name]["sha256"],
        "media_manifest_sha256": digest_for("media-manifest.jsonl"),
        "archive_sha256": digest_for("retired-archive.zip"),
        "mappings_sha256": mappings_sha256,
        "decisions_sha256": digest_for("resolved-decisions.json"),
        "issue_details_sha256": digest_for("issue-details.jsonl"),
        "artefacts": artefacts,
    }
    manifest["candidate_digest"] = hashlib.sha256(
        json.dumps(manifest, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    _write_immutable_json(output, manifest)
    return output


def _write_immutable_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(
                json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n"
            )
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o400)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def verify_candidate_manifest(path: Path) -> dict[str, Any]:
    manifest_path = safe_path(path, must_exist=True)
    payload = _read_bounded_json(manifest_path)
    if (
        not isinstance(payload, dict)
        or len(payload) > 1_000
        or payload.get("format") != "legacy-candidate-v2"
    ):
        raise ValueError("unsupported candidate manifest")
    artefacts = payload.get("artefacts")
    if not isinstance(artefacts, Mapping) or len(artefacts) > MAX_EXPORT_MEMBERS:
        raise ValueError("candidate artefacts are invalid")
    root = manifest_path.parent
    failures: list[str] = []
    root_resolved = root.resolve()
    for name, expected in artefacts.items():
        if not isinstance(name, str) or not isinstance(expected, Mapping):
            failures.append(str(name))
            continue
        relative = Path(name)
        try:
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError
            candidate_path = root / relative
            artefact = candidate_path.resolve()
            artefact.relative_to(root_resolved)
        except ValueError, OSError:
            failures.append(str(name))
            continue
        if (
            name.startswith("external/")
            or _is_sqlite_sidecar(relative)
            or candidate_path.is_symlink()
            or not candidate_path.is_file()
        ):
            failures.append(name)
            continue
        if _sha256(artefact) != expected.get("sha256") or artefact.stat().st_size != expected.get(
            "size"
        ):
            failures.append(name)
    if failures:
        raise ValueError("candidate artefact digest mismatch")
    database_name = payload.get("database")
    database_target = f"target/{database_name}" if isinstance(database_name, str) else ""
    database_value = artefacts.get(database_target)
    database_bound = (
        bool(database_name)
        and PurePosixPath(str(database_name)).name == database_name
        and isinstance(database_value, Mapping)
        and constant_time_equal(
            str(database_value.get("sha256", "")), str(payload.get("database_sha256", ""))
        )
    )
    if "final-report.json" not in artefacts or not database_bound:
        raise ValueError("candidate manifest is missing required evidence")
    try:
        from app.legacy_migration.mappings import MappingBundle

        _mapping_bundle_files(root)
        MappingBundle.load(root / "mapping-bundle")
        mapping_digest = _mapping_bundle_digest(artefacts)
    except (OSError, TypeError, ValueError, KeyError) as error:
        raise ValueError("candidate mapping bundle evidence is invalid") from error
    if not hmac.compare_digest(str(payload.get("mappings_sha256", "")), mapping_digest):
        raise ValueError("candidate mapping bundle digest mismatch")
    candidate_digest = payload.get("candidate_digest")
    if not isinstance(candidate_digest, str) or not candidate_digest:
        raise ValueError("candidate manifest self-digest is required")
    reconciliation = payload.get("reconciliation_payload")
    if not isinstance(reconciliation, Mapping) or not hmac.compare_digest(
        str(payload.get("reconciliation_digest", "")), reconciliation_payload_digest(reconciliation)
    ):
        raise ValueError("candidate reconciliation digest mismatch")
    unsigned = dict(payload)
    unsigned.pop("candidate_digest", None)
    expected_digest = hashlib.sha256(
        json.dumps(unsigned, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if not hmac.compare_digest(candidate_digest, expected_digest):
        raise ValueError("candidate manifest digest mismatch")
    return payload


def _bounded_export_files(root: Path) -> list[Path]:
    files: list[Path] = []
    total_bytes = 0
    for item in root.rglob("*"):
        if item.is_symlink():
            raise ValueError("run contains unsafe symlink")
        if not item.is_file():
            continue
        if len(files) >= MAX_EXPORT_MEMBERS:
            raise ValueError("export contains too many members")
        size = item.stat().st_size
        if size > MAX_EXPORT_MEMBER_BYTES:
            raise ValueError("export member is too large")
        total_bytes += size
        if total_bytes > MAX_EXPORT_TOTAL_BYTES:
            raise ValueError("export is too large")
        files.append(item)
    return sorted(files)


def export_run(run_path: Path, destination: Path, *, passphrase_file: Path | None = None) -> Path:
    root = safe_path(run_path, must_exist=True, directory=True)
    files = _bounded_export_files(root)
    candidate = root / "candidate-manifest.json"
    manifest = verify_candidate_manifest(candidate)
    from app.legacy_migration.reports import read_final_report

    read_final_report(root)
    archive = root / "retired-archive.zip"
    if archive.exists():
        if passphrase_file is None:
            raise ValueError("passphrase file is required to verify retired archive")
        verify_archive(archive, Path(passphrase_file))
    output = safe_path(destination)
    if os.path.lexists(output):
        raise ValueError("export destination already exists")
    listed = set(manifest.get("artefacts", {})) | {"candidate-manifest.json"}
    extras = [item for item in files if item.relative_to(root).as_posix() not in listed]
    if extras:
        raise ValueError("run contains unlisted export evidence")
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{output.name}.", dir=output.parent)
    os.close(fd)
    temporary = Path(temporary_name)
    temporary.unlink()
    try:
        with zipfile.ZipFile(temporary, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
            for path in files:
                bundle.write(path, path.relative_to(root).as_posix())
        os.replace(temporary, output)
        os.chmod(output, 0o400)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return output


def _canonical_zip_member(name: str) -> PurePosixPath:
    if not name or "\x00" in name or "\\" in name:
        raise ValueError("unsafe export member")
    parts = name.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("unsafe export member")
    path = PurePosixPath(name)
    if path.as_posix() != name:
        raise ValueError("unsafe export member")
    return path


def import_run(bundle: Path, destination: Path, *, passphrase_file: Path | None = None) -> Path:
    bundle = safe_path(bundle, must_exist=True)
    output = safe_path(destination)
    if os.path.lexists(output):
        raise ValueError("import destination already exists")
    output.mkdir(parents=True, mode=0o700)
    try:
        with zipfile.ZipFile(bundle) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_EXPORT_MEMBERS:
                raise ValueError("export contains too many members")
            total_size = 0
            for info in infos:
                if info.file_size > MAX_EXPORT_MEMBER_BYTES:
                    raise ValueError("export member is too large")
                total_size += info.file_size
                if total_size > MAX_EXPORT_TOTAL_BYTES:
                    raise ValueError("export is too large")
            names = [info.filename for info in infos]
            if any(_is_sqlite_sidecar(PurePosixPath(name)) for name in names):
                raise ValueError("export contains SQLite sidecar files")
            member_paths = [_canonical_zip_member(name) for name in names]
            if len(set(names)) != len(names):
                raise ValueError("export member aliases or directories are not allowed")
            candidate_info = next(
                (info for info in infos if info.filename == "candidate-manifest.json"), None
            )
            if candidate_info is None:
                raise ValueError("candidate manifest is required")
            if candidate_info.file_size > 8 * 1024 * 1024:
                raise ValueError("candidate manifest is too large")
            imported_manifest = _parse_bounded_json(archive.read(candidate_info))
            if not isinstance(imported_manifest, Mapping) or len(imported_manifest) > 1_000:
                raise ValueError("candidate manifest is invalid")
            imported_artefacts = imported_manifest.get("artefacts")
            if (
                not isinstance(imported_artefacts, Mapping)
                or len(imported_artefacts) > MAX_EXPORT_MEMBERS
            ):
                raise ValueError("candidate artefacts are invalid")
            expected_names = set(imported_artefacts) | {"candidate-manifest.json"}
            if set(names) != expected_names:
                raise ValueError("export members do not match candidate manifest")
            seen: set[str] = set()
            for info, name in zip(infos, member_paths, strict=True):
                if info.filename in seen:
                    raise ValueError("unsafe export member")
                seen.add(info.filename)
                target = output / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(info))
                target.chmod(0o400)
        for path in sorted(output.rglob("*"), key=lambda item: len(item.parts), reverse=True):
            if path.is_dir():
                path.chmod(0o500)
        output.chmod(0o500)
        verify_candidate_manifest(output / "candidate-manifest.json")
        from app.legacy_migration.reports import read_final_report

        read_final_report(output)
        archive_path = output / "retired-archive.zip"
        if archive_path.exists():
            if passphrase_file is None:
                raise ValueError("passphrase file is required to verify retired archive")
            verify_archive(archive_path, Path(passphrase_file))
    except BaseException:
        output.chmod(0o700)
        descendants = sorted(output.rglob("*"), key=lambda item: len(item.parts), reverse=True)
        for path in descendants:
            if path.is_dir():
                path.chmod(0o700)
        for path in descendants:
            if path.is_file():
                path.unlink()
            elif path.is_dir():
                path.rmdir()
        output.rmdir()
        raise
    return output


def _typed_sqlite_value(value: Any) -> list[Any]:
    if value is None:
        return ["null", None]
    if isinstance(value, bytes):
        return ["blob", value.hex()]
    if isinstance(value, bool):
        return ["integer", int(value)]
    if isinstance(value, int):
        return ["integer", value]
    if isinstance(value, float):
        return ["real", value]
    return ["text", str(value)]


def _canonical_db_digest(path: Path) -> tuple[dict[str, int], str]:
    path = Path(path).expanduser()
    if path.is_symlink() or not path.is_file():
        raise ValueError("database must be an existing regular file")
    _reject_sqlite_sidecars(path)
    digest = hashlib.sha256()
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as connection:
        connection.execute("CREATE TEMP TABLE _legacy_digest_rows (row_key TEXT NOT NULL)")
        tables = sorted(
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if not row[0].startswith("sqlite_")
        )
        counts: dict[str, int] = {}
        for table in tables:
            table_name = table.replace('"', '""')
            columns = [row[1] for row in connection.execute(f'PRAGMA table_info("{table_name}")')]
            connection.execute("DELETE FROM _legacy_digest_rows")
            pending: list[tuple[str]] = []
            for raw_row in connection.execute(f'SELECT * FROM "{table_name}"'):
                typed_row = [_typed_sqlite_value(value) for value in raw_row]
                pending.append((json.dumps(typed_row, ensure_ascii=True, separators=(",", ":")),))
                if len(pending) >= 4096:
                    connection.executemany(
                        "INSERT INTO _legacy_digest_rows (row_key) VALUES (?)", pending
                    )
                    connection.commit()
                    pending.clear()
            if pending:
                connection.executemany(
                    "INSERT INTO _legacy_digest_rows (row_key) VALUES (?)", pending
                )
                connection.commit()
            header = json.dumps(
                [table, columns], ensure_ascii=True, sort_keys=True, separators=(",", ":")
            )
            digest.update((header[:-1] + ",[").encode())
            count = 0
            for (row_key,) in connection.execute(
                "SELECT row_key FROM _legacy_digest_rows ORDER BY row_key"
            ):
                if count:
                    digest.update(b",")
                digest.update(row_key.encode())
                count += 1
            digest.update(b"]]")
            counts[table] = count
        connection.execute("DROP TABLE _legacy_digest_rows")
    return counts, digest.hexdigest()


def _database_projection_rows(path: Path) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as connection:
        tables = sorted(
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if not row[0].startswith("sqlite_")
        )
        for table in tables:
            table_name = table.replace('"', '""')
            columns = [row[1] for row in connection.execute(f'PRAGMA table_info("{table_name}")')]
            for raw_row in connection.execute(f'SELECT * FROM "{table_name}"'):
                key = json.dumps(
                    [columns, [_typed_sqlite_value(value) for value in raw_row]],
                    ensure_ascii=True,
                    sort_keys=True,
                    separators=(",", ":"),
                )
                rows.append(
                    {"table": table, "key": key, "digest": hashlib.sha256(key.encode()).hexdigest()}
                )
                if len(rows) > MAX_EXPORT_MEMBERS:
                    raise ValueError("projection contains too many database rows")
    return sorted(rows, key=lambda row: (row["table"], row["key"]))


def _stable_canonical_db_digest(path: Path) -> tuple[dict[str, int], str, str]:
    initial_digest = _sha256(path)
    counts, canonical = _canonical_db_digest(path)
    if _sha256(path) != initial_digest:
        raise ValueError("database changed during reconciliation")
    return counts, canonical, initial_digest


def _validate_projection_content(projection: Mapping[str, Any]) -> dict[str, int]:
    counts = projection.get("counts")
    rows = projection.get("rows")
    canonical = projection.get("canonical_sha256")
    if (
        not isinstance(canonical, str)
        or len(canonical) != 64
        or not all(character in _HEX for character in canonical)
        or not isinstance(counts, Mapping)
        or not isinstance(rows, list)
        or len(rows) > MAX_EXPORT_MEMBERS
    ):
        raise ValueError("projection canonical schema is incomplete")
    normalised_counts: dict[str, int] = {}
    for table, count in counts.items():
        if (
            not isinstance(table, str)
            or not table
            or not isinstance(count, int)
            or isinstance(count, bool)
            or count < 0
        ):
            raise ValueError("projection counts are invalid")
        normalised_counts[table] = count
    observed_counts: Counter[str] = Counter()
    for row in rows:
        if not isinstance(row, Mapping):
            raise ValueError("projection row records are invalid")
        if set(row) != {"table", "key", "digest"}:
            raise ValueError("projection row records are incomplete")
        table = row["table"]
        key = row["key"]
        digest = row["digest"]
        if (
            not isinstance(table, str)
            or not table
            or (not isinstance(key, (str, int)) or isinstance(key, bool))
            or not isinstance(digest, str)
            or len(digest) != 64
            or not all(character in _HEX for character in digest)
        ):
            raise ValueError("projection row records are invalid")
        observed_counts[table] += 1
    expected_counts = {table: count for table, count in normalised_counts.items() if count}
    if dict(sorted(observed_counts.items())) != dict(sorted(expected_counts.items())):
        raise ValueError("projection counts do not match row records")
    expected_projection_digest = reconciliation_payload_digest(
        {"counts": normalised_counts, "rows": rows}
    )
    if not hmac.compare_digest(canonical, expected_projection_digest):
        raise ValueError("projection canonical digest does not match row records")
    return normalised_counts


def compare_source_target(
    source_db: Path,
    target_db: Path,
    *,
    source_projection: Mapping[str, Any] | None = None,
    target_projection: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    source_db = safe_path(source_db, must_exist=True)
    target_db = safe_path(target_db, must_exist=True)
    _reject_sqlite_sidecars(source_db)
    _reject_sqlite_sidecars(target_db)
    if (source_projection is None) != (target_projection is None):
        raise ValueError("source and target projections must be supplied together")
    projection_rows_match = True
    if source_projection is not None and target_projection is not None:
        source_db_sha256 = _sha256(source_db)
        target_db_sha256 = _sha256(target_db)
        if (
            source_projection.get("database_sha256") != source_db_sha256
            or target_projection.get("database_sha256") != target_db_sha256
        ):
            raise ValueError("projections are not bound to supplied databases")
        source_projection_counts = _validate_projection_content(source_projection)
        target_projection_counts = _validate_projection_content(target_projection)
        if _sha256(source_db) != source_db_sha256 or _sha256(target_db) != target_db_sha256:
            raise ValueError("database changed during reconciliation")
        source_database_counts, source_database_canonical, stable_source_digest = (
            _stable_canonical_db_digest(source_db)
        )
        target_database_counts, target_database_canonical, stable_target_digest = (
            _stable_canonical_db_digest(target_db)
        )
        if stable_source_digest != source_db_sha256 or stable_target_digest != target_db_sha256:
            raise ValueError("projections are not bound to supplied databases")
        source_projection_rows = source_projection.get("rows")
        target_projection_rows = target_projection.get("rows")
        expected_source_rows = _database_projection_rows(source_db)
        expected_target_rows = _database_projection_rows(target_db)
        projection_rows_match = source_projection_rows == target_projection_rows
        if (
            source_projection.get("database_canonical_sha256") != source_database_canonical
            or target_projection.get("database_canonical_sha256") != target_database_canonical
            or source_projection_counts != source_database_counts
            or target_projection_counts != target_database_counts
            or source_projection_rows != expected_source_rows
            or target_projection_rows != expected_target_rows
        ):
            raise ValueError("projection content does not match supplied database")
        source_counts = source_projection_counts
        target_counts = target_projection_counts
        source_canonical = str(source_projection["canonical_sha256"])
        target_canonical = str(target_projection["canonical_sha256"])
    else:
        source_counts, source_canonical, source_db_sha256 = _stable_canonical_db_digest(source_db)
        target_counts, target_canonical, target_db_sha256 = _stable_canonical_db_digest(target_db)
        source_database_canonical = source_canonical
        target_database_canonical = target_canonical
    return {
        "source_counts": source_counts,
        "target_counts": target_counts,
        "source_db_sha256": source_db_sha256,
        "target_db_sha256": target_db_sha256,
        "source_canonical_sha256": source_canonical,
        "target_canonical_sha256": target_canonical,
        "source_database_canonical_sha256": source_database_canonical,
        "target_database_canonical_sha256": target_database_canonical,
        "canonical_match": hmac.compare_digest(source_canonical, target_canonical),
        "projection_rows_match": projection_rows_match,
        "ok": source_counts == target_counts
        and hmac.compare_digest(source_canonical, target_canonical)
        and projection_rows_match,
        "matching_tables": sorted(set(source_counts) & set(target_counts)),
    }


def constant_time_equal(left: str, right: str) -> bool:
    return hmac.compare_digest(str(left), str(right))


reconcile_run = reconciliation_payload
build_reconciliation_payload = reconciliation_payload
reconciliation_digest = reconciliation_payload_digest
build_candidate_manifest = create_candidate_manifest
export_artifacts = export_run
import_artifacts = import_run

__all__ = [
    "FIXED_STAGE_REGISTRY",
    "STAGE_REGISTRY",
    "StageSpec",
    "build_candidate_manifest",
    "build_reconciliation_payload",
    "compare_source_target",
    "constant_time_equal",
    "create_candidate_manifest",
    "export_artifacts",
    "export_run",
    "import_artifacts",
    "import_run",
    "reconcile_ledgers",
    "reconcile_run",
    "reconciliation_digest",
    "reconciliation_payload",
    "reconciliation_payload_digest",
    "run_target_checks",
    "safe_path",
    "semantic_reconciliation_digest",
    "validate_stage_registry",
    "verify_candidate_manifest",
]
