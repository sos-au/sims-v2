"""Spec 10 EXP-06 — ID-card register changelist CSV export.

Permission ``id_cards.export`` (never implied by ``id_cards.read``). Distinct from
Paper Print PDF (``POST /id-cards/paper-print``).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlmodel import Session

from app.core.sql import cast_text_expr, concat_expr
from app.core.time import centre_today
from app.models.base import new_uuid
from app.services import audit_service
from app.services.export_bounds import mark_limit_reached
from app.services.id_cards import display_card_code
from app.services.identifiers import current_human_references, display_reference

CLASSIFICATION = "TRANSIENT"
STREAM_TTL = timedelta(minutes=15)
_FORMULA_PREFIX = re.compile(r"^[\s\u200b\u200c\u200d\ufeff]*[=+\-@]")
_INTERNAL_UUID_GLOBAL = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)

CSV_COLUMNS = [
    "Card ID",
    "Card Code",
    "Sevadar ID",
    "Legacy ID",
    "First Name",
    "Last Name",
    "Centre",
    "Status",
    "Issued",
    "Expires",
    "Is Expired",
    "Handed Over At",
    "Handed To",
    "Handover Details",
    "Replaces Card ID",
    "Replaced By Card ID",
    "Comments",
]


def csv_neutralise(value: Any) -> str:
    if value is None:
        return ""
    text_value = str(value)
    if _FORMULA_PREFIX.match(text_value):
        return f"'{text_value}"
    return text_value


def _safe_card_identifier(value: str | None) -> str:
    if not value:
        return ""
    return _INTERNAL_UUID_GLOBAL.sub("Internal reference", value)


def _as_date(value: date | datetime | str | None) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _as_iso_utc(value: datetime | str | None) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, str):
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class IdCardExportRow:
    card_id: str
    card_code: str
    sevadar_id: str
    legacy_sevadar_id: int | None
    first_name: str | None
    last_name: str | None
    centre_name: str
    status: str
    issued_at: str
    expires_at: str
    is_expired: str
    handed_over_at: str
    handed_to: str
    handover_details: str | None
    replaces_id: str
    replaced_by_id: str
    comments: str | None


@dataclass(frozen=True)
class IdCardExportResult:
    body: bytes
    generation_id: str
    generated_at: datetime
    stream_expires_at: datetime
    checksum_sha256: str
    classification: str
    filter_scope: dict[str, Any]
    filename: str
    row_count: int


def freeze_filter_scope(
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None,
    sevadar_id: str | None,
    status: str | None,
    expires_before: str | None,
    q: str | None,
    limit: int,
) -> dict[str, Any]:
    return {
        "allowed_centres": None if allowed_centres is None else sorted(allowed_centres),
        "centre_id": centre_id,
        "sevadar_id": sevadar_id,
        "status": status,
        "expires_before": expires_before,
        "q": q,
        "limit": limit,
    }


def build_id_card_export_rows(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    sevadar_id: str | None = None,
    status: str | None = None,
    expires_before: date | None = None,
    q: str | None = None,
    limit: int = 10000,
    today: date | None = None,
) -> list[IdCardExportRow]:
    if limit < 1 or limit > 10000:
        raise ValueError("limit must be between 1 and 10000")

    today_by_centre: dict[str, date] = {}
    where = [
        "sd.deleted_at IS NULL",
        "m.deleted_at IS NULL",
    ]
    params: dict[str, Any] = {"lim": limit}

    if allowed_centres is not None:
        if not allowed_centres:
            return []
        keys = [f"c{i}" for i in range(len(allowed_centres))]
        where.append("c.centre_id IN (" + ",".join(f":{k}" for k in keys) + ")")
        params.update(dict(zip(keys, sorted(allowed_centres), strict=True)))
    elif centre_id is not None:
        where.append("c.centre_id = :centre_id")
        params["centre_id"] = centre_id

    if sevadar_id is not None:
        where.append("c.sevadar_id = :sevadar_id")
        params["sevadar_id"] = sevadar_id
    if status is not None:
        where.append("c.status = :status")
        params["status"] = status
    if expires_before is not None:
        where.append("c.expires_at IS NOT NULL AND c.expires_at < :expires_before")
        params["expires_before"] = expires_before.isoformat()
    if q:
        human_card_code = concat_expr(["'IDC-'", "alias.external_id"], db)
        legacy_card_code = concat_expr(["'IDC-'", cast_text_expr("sd.legacy_sevadar_id", db)], db)
        where.append(
            "(c.card_code LIKE :q OR m.first_name LIKE :q OR m.last_name LIKE :q "
            f"OR {cast_text_expr('sd.legacy_sevadar_id', db)} LIKE :q "
            f"OR {legacy_card_code} LIKE :q OR EXISTS ("
            "SELECT 1 FROM external_identifier_alias alias "
            "WHERE alias.entity_type = 'sevadar' "
            "AND alias.entity_uuid = c.sevadar_id "
            "AND alias.identifier_type = 'HUMAN_REF' "
            "AND alias.valid_from <= CURRENT_TIMESTAMP "
            "AND (alias.valid_to IS NULL OR alias.valid_to > CURRENT_TIMESTAMP) "
            f"AND {human_card_code} LIKE :q))"
        )
        params["q"] = f"%{q.strip()}%"

    wsql = " AND ".join(where)
    sql = f"""
        SELECT
            c.id AS card_id,
            c.card_code AS card_code,
            c.sevadar_id AS sevadar_id,
            sd.legacy_sevadar_id AS legacy_sevadar_id,
            m.first_name AS first_name,
            m.last_name AS last_name,
            c.centre_id AS centre_id,
            ctr.name AS centre_name,
            c.status AS status,
            c.issued_at AS issued_at,
            c.expires_at AS expires_at,
            c.handed_over_at AS handed_over_at,
            c.handed_to AS handed_to,
            c.handover_details AS handover_details,
            c.replaces_id AS replaces_id,
            c.replaced_by_id AS replaced_by_id,
            c.comments AS comments
        FROM id_card c
        JOIN sevadar sd ON sd.id = c.sevadar_id
        JOIN sangat m ON m.id = sd.sangat_id
        JOIN centre ctr ON ctr.id = c.centre_id
        WHERE {wsql}
        ORDER BY c.issued_at DESC, c.id
        LIMIT :lim
    """
    raw_rows = db.execute(text(sql), params).all()
    sevadar_refs = current_human_references(
        db, entity_type="sevadar", entity_uuids=[r.sevadar_id for r in raw_rows]
    )
    rows: list[IdCardExportRow] = []
    for r in raw_rows:
        expires = _as_date(r.expires_at)
        if today is not None:
            effective_today = today
        else:
            effective_today = today_by_centre.get(r.centre_id)
            if effective_today is None:
                effective_today = centre_today(db, r.centre_id)
                today_by_centre[r.centre_id] = effective_today
        is_expired = "true" if expires is not None and expires < effective_today else "false"
        rows.append(
            IdCardExportRow(
                card_id=_safe_card_identifier(r.card_id),
                card_code=display_card_code(
                    r.card_code or "",
                    human_reference=sevadar_refs.get(r.sevadar_id),
                    legacy_id=r.legacy_sevadar_id,
                ),
                sevadar_id=display_reference(sevadar_refs.get(r.sevadar_id), r.legacy_sevadar_id),
                legacy_sevadar_id=r.legacy_sevadar_id,
                first_name=r.first_name,
                last_name=r.last_name,
                centre_name=r.centre_name or "",
                status=str(r.status) if r.status is not None else "",
                issued_at=_as_iso_utc(r.issued_at),
                expires_at=expires.isoformat() if expires else "",
                is_expired=is_expired,
                handed_over_at=_as_iso_utc(r.handed_over_at),
                handed_to=str(r.handed_to) if r.handed_to is not None else "",
                handover_details=r.handover_details,
                replaces_id=_safe_card_identifier(r.replaces_id),
                replaced_by_id=_safe_card_identifier(r.replaced_by_id),
                comments=r.comments,
            )
        )
    return rows


def render_id_card_list_csv(
    rows: list[IdCardExportRow],
    *,
    generation_id: str,
    generated_at: datetime,
    filter_scope: dict[str, Any],
) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["# SIMS ID-card register list export"])
    writer.writerow(["# generation_id", generation_id])
    writer.writerow(["# generated_at", generated_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")])
    writer.writerow(["# classification", CLASSIFICATION])
    writer.writerow(["# filter_scope", json.dumps(filter_scope, sort_keys=True)])
    writer.writerow([])
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        writer.writerow(
            [
                csv_neutralise(row.card_id),
                csv_neutralise(row.card_code),
                csv_neutralise(row.sevadar_id),
                csv_neutralise(row.legacy_sevadar_id if row.legacy_sevadar_id is not None else ""),
                csv_neutralise(row.first_name),
                csv_neutralise(row.last_name),
                csv_neutralise(row.centre_name),
                csv_neutralise(row.status),
                csv_neutralise(row.issued_at),
                csv_neutralise(row.expires_at),
                csv_neutralise(row.is_expired),
                csv_neutralise(row.handed_over_at),
                csv_neutralise(row.handed_to),
                csv_neutralise(row.handover_details),
                csv_neutralise(row.replaces_id),
                csv_neutralise(row.replaced_by_id),
                csv_neutralise(row.comments),
            ]
        )
    return buf.getvalue().encode("utf-8")


def record_export_denied(
    db: Session,
    *,
    actor_id: str,
    centre_id: str | None,
    filter_scope: dict[str, Any],
    reason: str,
) -> None:
    audit_service.record_audit(
        db,
        entity_type="id_card_list_export",
        entity_id=new_uuid(),
        action="id_cards.export.denied",
        actor_id=actor_id,
        centre_id=centre_id,
        field="export",
        old_value=filter_scope,
        new_value=reason,
    )
    db.commit()


def build_id_card_list_export(
    db: Session,
    *,
    actor_id: str,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    sevadar_id: str | None = None,
    status: str | None = None,
    expires_before: date | None = None,
    q: str | None = None,
    limit: int = 10000,
    centre_id_for_audit: str | None = None,
) -> IdCardExportResult:
    filter_scope = freeze_filter_scope(
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        sevadar_id=sevadar_id,
        status=status,
        expires_before=expires_before.isoformat() if expires_before else None,
        q=q,
        limit=limit,
    )
    rows = build_id_card_export_rows(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        sevadar_id=sevadar_id,
        status=status,
        expires_before=expires_before,
        q=q,
        limit=limit,
    )
    if sevadar_id:
        filter_scope["sevadar_id"] = display_reference(
            current_human_references(db, entity_type="sevadar", entity_uuids=[sevadar_id]).get(
                sevadar_id
            )
        )
    mark_limit_reached(filter_scope, row_count=len(rows), limit=limit)
    generation_id = new_uuid()
    generated_at = datetime.now(UTC)
    body = render_id_card_list_csv(
        rows,
        generation_id=generation_id,
        generated_at=generated_at,
        filter_scope=filter_scope,
    )
    checksum = hashlib.sha256(body).hexdigest()
    audit_service.record_audit(
        db,
        entity_type="id_card_list_export",
        entity_id=generation_id,
        action="id_cards.export",
        actor_id=actor_id,
        centre_id=centre_id_for_audit,
        field="export",
        old_value=filter_scope,
        new_value={
            "rows": len(rows),
            "checksum_sha256": checksum,
            "classification": CLASSIFICATION,
        },
    )
    db.commit()
    return IdCardExportResult(
        body=body,
        generation_id=generation_id,
        generated_at=generated_at,
        stream_expires_at=generated_at + STREAM_TTL,
        checksum_sha256=checksum,
        classification=CLASSIFICATION,
        filter_scope=filter_scope,
        filename="id_card_list.csv",
        row_count=len(rows),
    )
