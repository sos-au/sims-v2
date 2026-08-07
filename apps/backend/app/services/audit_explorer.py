"""Plan 10 Package 4 — bounded audit explorer query + redacted export."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlmodel import Session

from app.core.sql import full_name_expr
from app.core.time import as_utc, utc_now
from app.models.audit_log import AuditLogRead
from app.models.base import new_uuid
from app.services import audit_service
from app.services.audit_contract import redact_reason, redact_value
from app.services.audit_registry import AUDIT_LIST_MAX_LIMIT
from app.services.identifiers import current_human_references

CLASSIFICATION = "INTERNAL_AUDIT_EVIDENCE"
EXPORT_FORMATS = frozenset({"csv", "json"})

CSV_COLUMNS = (
    "id",
    "created_at",
    "entity_type",
    "entity_id",
    "action",
    "event_class",
    "source",
    "field",
    "old_value",
    "new_value",
    "reason",
    "correlation_id",
    "subject_version",
    "redaction_policy",
    "centre_id",
    "actor_name",
    "schema_version",
)
_INTERNAL_UUID_GLOBAL = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class AuditQueryFilters:
    entity_type: str | None = None
    entity_id: str | None = None
    centre_id: str | None = None
    event_class: str | None = None
    action: str | None = None
    source: str | None = None
    correlation_id: str | None = None


@dataclass(frozen=True)
class AuditExportResult:
    body: bytes
    media_type: str
    filename: str
    generation_id: str
    generated_at: datetime
    checksum_sha256: str
    classification: str
    filter_scope: dict[str, Any]
    row_count: int
    matched_row_count: int
    truncated: bool
    manifest: dict[str, Any]


def freeze_filter_scope(
    filters: AuditQueryFilters,
    *,
    scoped_centres: set[str] | None,
    limit: int,
    offset: int = 0,
    snapshot_at: datetime | None = None,
    export_format: str | None = None,
) -> dict[str, Any]:
    if scoped_centres is None:
        centres: list[str] | None = None
    else:
        centres = sorted(scoped_centres)
    return {
        "entity_type": filters.entity_type,
        "entity_id": filters.entity_id,
        "centre_id": filters.centre_id,
        "event_class": filters.event_class,
        "action": filters.action,
        "source": filters.source,
        "correlation_id": filters.correlation_id,
        "centre_ids": centres,
        "limit": limit,
        "offset": offset,
        "snapshot_at": snapshot_at.isoformat() if snapshot_at else None,
        "format": export_format,
    }


def filter_scope_digest(filter_scope: dict[str, Any]) -> str:
    payload = json.dumps(filter_scope, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_where(
    filters: AuditQueryFilters,
    *,
    scoped: set[str] | None,
) -> tuple[str, dict[str, Any]]:
    where = ["1=1"]
    params: dict[str, Any] = {}
    if scoped is not None:
        ph = ",".join(f":c{i}" for i in range(len(scoped)))
        where.append(f"a.centre_id IN ({ph})")
        for i, cid in enumerate(sorted(scoped)):
            params[f"c{i}"] = cid
    if filters.entity_type:
        where.append("a.entity_type = :etype")
        params["etype"] = filters.entity_type
    if filters.entity_id:
        where.append("a.entity_id = :eid")
        params["eid"] = filters.entity_id
    if filters.event_class:
        where.append("a.event_class = :eclass")
        params["eclass"] = filters.event_class
    if filters.action:
        where.append("a.action = :action")
        params["action"] = filters.action
    if filters.source:
        where.append("a.source = :source")
        params["source"] = filters.source
    if filters.correlation_id:
        where.append("a.correlation_id = :corr")
        params["corr"] = filters.correlation_id
    return " AND ".join(where), params


def entity_references_for_rows(db: Session, rows: list[Any]) -> dict[tuple[str, str], str]:
    references: dict[tuple[str, str], str] = {}
    for entity_type in ("sangat", "family", "sevadar"):
        entity_ids = list({row.entity_id for row in rows if row.entity_type == entity_type})
        references.update(
            {
                (entity_type, entity_id): reference
                for entity_id, reference in current_human_references(
                    db,
                    entity_type=entity_type,
                    entity_uuids=entity_ids,
                ).items()
            }
        )

    missing_sevadar_ids = [
        row.entity_id
        for row in rows
        if row.entity_type == "sevadar" and (row.entity_type, row.entity_id) not in references
    ]
    if missing_sevadar_ids:
        placeholders = ", ".join(f":sid{index}" for index in range(len(missing_sevadar_ids)))
        legacy_rows = db.execute(
            text(f"SELECT id, legacy_sevadar_id FROM sevadar WHERE id IN ({placeholders})"),
            {f"sid{index}": value for index, value in enumerate(missing_sevadar_ids)},
        ).all()
        references.update(
            {("sevadar", row[0]): f"#{row[1]}" for row in legacy_rows if row[1] is not None}
        )
    return references


def row_to_read(
    row: Any,
    *,
    entity_reference: str | None = None,
    redact_entity_id: bool = False,
) -> AuditLogRead:
    return AuditLogRead(
        id=row.id,
        entity_type=row.entity_type,
        entity_id=(
            _redact_internal_uuid(entity_reference or row.entity_id)
            if redact_entity_id
            else row.entity_id
        ),
        entity_reference=entity_reference,
        action=row.action,
        event_class=row.event_class,
        source=row.source,
        schema_version=row.schema_version,
        field=row.field,
        old_value=_redact_internal_uuid(redact_value(row.field, row.old_value)),
        new_value=_redact_internal_uuid(redact_value(row.field, row.new_value)),
        correlation_id=_redact_internal_uuid(row.correlation_id, replacement="Internal trace"),
        reason=_redact_internal_uuid(redact_reason(row.reason)),
        subject_version=row.subject_version,
        redaction_policy=row.redaction_policy,
        centre_id=row.centre_id,
        actor_name=(row.actor_name or None),
        created_at=row.created_at,
    )


def _redact_internal_uuid(
    value: str | None, *, replacement: str = "Internal reference"
) -> str | None:
    if value is None:
        return None
    return _INTERNAL_UUID_GLOBAL.sub(replacement, value)


def _redact_export_value(value: Any) -> Any:
    if isinstance(value, str):
        return _redact_internal_uuid(value)
    if isinstance(value, list):
        return [_redact_export_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _redact_export_value(item) for key, item in value.items()}
    return value


def select_sql(db: Session) -> str:
    return (
        "SELECT a.id, a.entity_type, a.entity_id, a.action, a.event_class, a.source, "
        "a.schema_version, a.field, a.old_value, a.new_value, a.correlation_id, a.reason, "
        "a.subject_version, a.redaction_policy, a.centre_id, a.created_at, "
        "CASE WHEN a.created_by = 'system' THEN 'System' "
        f"ELSE COALESCE(NULLIF({full_name_expr('u.first_name', 'u.last_name', db)}, ''), "
        "u.username) "
        "END AS actor_name "
        "FROM audit_log a LEFT JOIN user u ON u.id = a.created_by"
    )


def query_audit_rows(
    db: Session,
    *,
    filters: AuditQueryFilters,
    scoped: set[str] | None,
    limit: int,
    offset: int = 0,
    snapshot_at: datetime | None = None,
) -> tuple[int, list[Any]]:
    if limit < 1 or limit > AUDIT_LIST_MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {AUDIT_LIST_MAX_LIMIT}")
    if offset < 0 or offset > 100_000:
        raise ValueError("offset must be between 0 and 100000")
    where_sql, params = build_where(filters, scoped=scoped)
    snapshot_at = _database_snapshot_at(db, snapshot_at or utc_now())
    snapshot_where = f"{where_sql} AND a.created_at <= :snapshot_at"
    snapshot_bind = snapshot_at.replace(tzinfo=None)
    query_params = {**params, "snapshot_at": snapshot_bind}
    total = db.execute(
        text(f"SELECT COUNT(*) FROM audit_log a WHERE {snapshot_where}"), query_params
    ).scalar()
    rows = db.execute(
        text(
            f"{select_sql(db)} WHERE {snapshot_where} "
            "ORDER BY a.created_at DESC, a.id DESC LIMIT :lim OFFSET :off"
        ),
        {**query_params, "lim": limit, "off": offset},
    ).all()
    return int(total or 0), list(rows)


def _database_snapshot_at(db: Session, value: datetime) -> datetime:
    snapshot_at = as_utc(value)
    if db.get_bind().dialect.name == "mysql" and snapshot_at.microsecond:
        return snapshot_at.replace(microsecond=0) - timedelta(seconds=1)
    return snapshot_at


def is_investigative_list(filters: AuditQueryFilters) -> bool:
    """Selective access evidence: entity-targeted or correlation lookups only."""
    return bool(filters.entity_id or filters.correlation_id)


def record_list_access(
    db: Session,
    *,
    actor_id: str,
    filters: AuditQueryFilters,
    scoped: set[str] | None,
    total: int,
    limit: int,
    offset: int,
    snapshot_at: datetime,
) -> None:
    if not is_investigative_list(filters):
        return
    scope = freeze_filter_scope(
        filters,
        scoped_centres=scoped,
        limit=limit,
        offset=offset,
        snapshot_at=snapshot_at,
    )
    digest = filter_scope_digest(scope)
    audit_service.record_registered(
        db,
        action="audit.log.list",
        entity_type="audit_log_query",
        entity_id=new_uuid(),
        actor_id=actor_id,
        centre_id=filters.centre_id,
        field="filter_digest",
        old_value=digest,
        new_value=str(total),
        correlation_id=filters.correlation_id,
    )
    db.commit()


def render_csv(items: list[AuditLogRead], *, manifest: dict[str, Any]) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["# SIMS audit evidence export"])
    writer.writerow(["# generation_id", manifest["generation_id"]])
    writer.writerow(["# generated_at", manifest["generated_at"]])
    writer.writerow(["# classification", manifest["classification"]])
    writer.writerow(["# filter_scope", json.dumps(manifest["filter_scope"], sort_keys=True)])
    writer.writerow(["# row_count", manifest["row_count"]])
    writer.writerow(["# matched_row_count", manifest["matched_row_count"]])
    writer.writerow(["# truncated", str(manifest["truncated"]).lower()])
    writer.writerow([])
    writer.writerow(list(CSV_COLUMNS))
    for item in items:
        writer.writerow(
            [
                csv_neutralise(item.id),
                item.created_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
                if item.created_at.tzinfo
                else item.created_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                csv_neutralise(item.entity_type),
                csv_neutralise(item.entity_id),
                csv_neutralise(item.action),
                csv_neutralise(item.event_class),
                csv_neutralise(item.source),
                csv_neutralise(item.field or ""),
                csv_neutralise(item.old_value or ""),
                csv_neutralise(item.new_value or ""),
                csv_neutralise(item.reason or ""),
                csv_neutralise(item.correlation_id or ""),
                csv_neutralise(item.subject_version if item.subject_version is not None else ""),
                csv_neutralise(item.redaction_policy),
                csv_neutralise(item.centre_id or ""),
                csv_neutralise(item.actor_name or ""),
                csv_neutralise(item.schema_version),
            ]
        )
    return buf.getvalue().encode("utf-8")


def csv_neutralise(value: object) -> str:
    """Prefix formula-like cells so spreadsheet apps treat them as text."""
    text_value = "" if value is None else str(value)
    first_visible = next(
        (
            character
            for character in text_value
            if not character.isspace() and unicodedata.category(character) not in {"Cc", "Cf"}
        ),
        "",
    )
    if first_visible in {"=", "+", "-", "@"}:
        return "'" + text_value
    return text_value


def render_json(items: list[AuditLogRead], *, manifest: dict[str, Any]) -> bytes:
    payload = {
        "manifest": manifest,
        "items": [item.model_dump(mode="json") for item in items],
    }
    return (json.dumps(payload, sort_keys=True, indent=2) + "\n").encode("utf-8")


def export_audit_evidence(
    db: Session,
    *,
    actor_id: str,
    filters: AuditQueryFilters,
    scoped: set[str] | None,
    export_format: str,
    limit: int = AUDIT_LIST_MAX_LIMIT,
) -> AuditExportResult:
    if export_format not in EXPORT_FORMATS:
        raise ValueError(f"Unsupported export format: {export_format}")
    if limit < 1 or limit > AUDIT_LIST_MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {AUDIT_LIST_MAX_LIMIT}")

    generation_id = new_uuid()
    generated_at = _database_snapshot_at(db, utc_now())
    filter_scope = _redact_export_value(
        freeze_filter_scope(
            filters,
            scoped_centres=scoped,
            limit=limit,
            snapshot_at=generated_at,
            export_format=export_format,
        )
    )
    total, rows = query_audit_rows(
        db,
        filters=filters,
        scoped=scoped,
        limit=limit,
        offset=0,
        snapshot_at=generated_at,
    )
    entity_references = entity_references_for_rows(db, rows)
    items = [
        row_to_read(
            row,
            entity_reference=entity_references.get((row.entity_type, row.entity_id)),
            redact_entity_id=True,
        )
        for row in rows
    ]
    draft_manifest = {
        "generation_id": generation_id,
        "generated_at": generated_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "classification": CLASSIFICATION,
        "filter_scope": filter_scope,
        "row_count": len(items),
        "matched_row_count": total,
        "truncated": total > len(items),
        "format": export_format,
        "redaction": "read-time redact_value/redact_reason",
    }
    if export_format == "csv":
        body = render_csv(items, manifest=draft_manifest)
        media_type = "text/csv; charset=utf-8"
        filename = f"audit_evidence_{generated_at.strftime('%Y%m%dT%H%M%SZ')}.csv"
    else:
        body = render_json(items, manifest=draft_manifest)
        media_type = "application/json; charset=utf-8"
        filename = f"audit_evidence_{generated_at.strftime('%Y%m%dT%H%M%SZ')}.json"

    checksum = hashlib.sha256(body).hexdigest()
    manifest = {
        **draft_manifest,
        "checksum_sha256": checksum,
        "filter_scope_digest": filter_scope_digest(filter_scope),
    }

    audit_service.record_registered(
        db,
        action="audit.log.export",
        entity_type="audit_log_export",
        entity_id=generation_id,
        actor_id=actor_id,
        centre_id=filters.centre_id,
        field="checksum",
        old_value=filter_scope_digest(filter_scope),
        new_value=checksum,
        reason="audit_evidence_export",
    )
    db.commit()

    return AuditExportResult(
        body=body,
        media_type=media_type,
        filename=filename,
        generation_id=generation_id,
        generated_at=generated_at,
        checksum_sha256=checksum,
        classification=CLASSIFICATION,
        filter_scope=filter_scope,
        row_count=len(items),
        matched_row_count=total,
        truncated=total > len(items),
        manifest=manifest,
    )
