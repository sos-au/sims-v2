"""Spec 10 RPT-08 — Attendance register row CSV export.

One row per ``sevadar_attendance`` check-in/out. Distinct from the
``/attendance/dashboard/export`` month-bucket CSV and from RPT-01
(``/reports/attendance``). Permission ``attendance.export``.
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

from app.core.sql import duration_minutes_expr
from app.models.base import new_uuid
from app.services import audit_service
from app.services.export_bounds import mark_limit_reached
from app.services.export_presentation import (
    centre_name,
    centre_scope,
    seva_area_path,
    sevadar_reference,
)
from app.services.identifiers import current_human_references, display_reference

CLASSIFICATION = "TRANSIENT"
STREAM_TTL = timedelta(minutes=15)
_FORMULA_PREFIX = re.compile(r"^[\s\u200b\u200c\u200d\ufeff]*[=+\-@]")
_INTERNAL_UUID_GLOBAL = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)
CSV_COLUMNS = [
    "Sevadar ID",
    "SIMSv1_Sevadar_ID",
    "SIMSv1_Card_ID",
    "First Name",
    "Last Name",
    "Centre",
    "Seva Area",
    "Business Day",
    "Start",
    "End",
    "Status",
    "Duration Minutes",
    "Source",
    "Capture Method",
    "Card Reference",
    "Manual Reason",
]


def csv_neutralise(value: Any) -> str:
    if value is None:
        return ""
    text_value = str(value)
    if _FORMULA_PREFIX.match(text_value):
        return f"'{text_value}"
    return text_value


def _safe_card_reference(value: str | None) -> str | None:
    if value is None:
        return None
    return _INTERNAL_UUID_GLOBAL.sub("Unavailable", value)


def _as_iso_utc(value: datetime | str | None) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value)
    else:
        parsed = value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _as_date(value: date | datetime | str | None) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)[:10]


@dataclass(frozen=True)
class AttendanceRegisterExportRow:
    sevadar_id: str
    simsv1_sevadar_id: int | None
    simsv1_card_id: str | None
    first_name: str | None
    last_name: str | None
    centre_name: str
    seva_area: str
    business_day: str
    start: str
    end: str
    status: str
    duration_minutes: str
    source: str
    capture_method: str
    card_reference: str | None
    manual_reason: str | None


@dataclass(frozen=True)
class AttendanceRegisterExportResult:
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
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None,
    date_from: str | None,
    date_to: str | None,
    seva_area_id: str | None,
    sevadar_id: str | None,
    category: str | None,
    limit: int,
    event_type_id: str | None = None,
) -> dict[str, Any]:
    return {
        "centres": centre_scope(db, allowed_centres),
        "selected_centre": centre_name(db, centre_id),
        "from": date_from,
        "to": date_to,
        "seva_area": seva_area_path(db, seva_area_id),
        "sevadar": sevadar_reference(db, sevadar_id),
        "category": category,
        "event_type_id": event_type_id,
        "limit": limit,
    }


def build_attendance_register_export_rows(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    seva_area_id: str | None = None,
    sevadar_id: str | None = None,
    category: str | None = None,
    event_type_id: str | None = None,
    limit: int = 10000,
) -> list[AttendanceRegisterExportRow]:
    if limit < 1 or limit > 10000:
        raise ValueError("limit must be between 1 and 10000")

    where = [
        "att.deleted_at IS NULL",
    ]
    params: dict[str, Any] = {"lim": limit}

    if allowed_centres is not None:
        if not allowed_centres:
            return []
        keys = [f"c{i}" for i in range(len(allowed_centres))]
        where.append("m.centre_id IN (" + ",".join(f":{k}" for k in keys) + ")")
        params.update(dict(zip(keys, sorted(allowed_centres), strict=True)))
    elif centre_id is not None:
        where.append("m.centre_id = :centre_id")
        params["centre_id"] = centre_id

    if date_from is not None:
        where.append("att.business_day >= :dfrom")
        params["dfrom"] = date_from
    if date_to is not None:
        where.append("att.business_day < :dto")
        params["dto"] = date_to + timedelta(days=1)
    if seva_area_id:
        # Attendance stamped with this area, or ACTIVE seva at/under this node
        # (migrated rows often leave seva_area_id null).
        where.append(
            "(att.seva_area_id = :area OR EXISTS ("
            "SELECT 1 FROM seva s JOIN seva_area leaf ON leaf.id = s.seva_area_id "
            "LEFT JOIN seva_area p1 ON p1.id = leaf.parent_id "
            "LEFT JOIN seva_area p2 ON p2.id = p1.parent_id "
            "WHERE s.sevadar_id = att.sevadar_id AND s.status = 'ACTIVE' "
            "AND (leaf.id = :area OR p1.id = :area OR p2.id = :area)))"
        )
        params["area"] = seva_area_id
    if sevadar_id:
        where.append("att.sevadar_id = :sid")
        params["sid"] = sevadar_id
    if event_type_id:
        where.append(
            "EXISTS (SELECT 1 FROM seva s JOIN seva_area leaf ON leaf.id = s.seva_area_id "
            "WHERE s.sevadar_id = att.sevadar_id AND s.status = 'ACTIVE' "
            "AND leaf.event_type_id = :event_type_id)"
        )
        params["event_type_id"] = event_type_id
    if category:
        where.append(
            "EXISTS (SELECT 1 FROM seva s JOIN seva_area leaf ON leaf.id = s.seva_area_id "
            "LEFT JOIN seva_area p1 ON p1.id = leaf.parent_id "
            "LEFT JOIN seva_area p2 ON p2.id = p1.parent_id "
            "WHERE s.sevadar_id = att.sevadar_id AND s.status = 'ACTIVE' "
            "AND ((leaf.depth = 2 AND p2.name = :cat) OR (leaf.depth = 1 AND p1.name = :cat) "
            "OR (leaf.depth = 0 AND leaf.name = :cat))"
            + (" AND leaf.event_type_id = :event_type_id" if event_type_id else "")
            + ")"
        )
        params["cat"] = category
    duration = duration_minutes_expr("att.event_time", "att.event_end_time", db)
    wsql = " AND ".join(where)

    sql = f"""
        SELECT
            att.sevadar_id AS sevadar_id,
            sv.simsv1_sevadar_id AS simsv1_sevadar_id,
            sv.simsv1_card_id AS simsv1_card_id,
            m.first_name AS first_name,
            m.last_name AS last_name,
            ctr.name AS centre_name,
            COALESCE(a.name, '') AS seva_area,
            att.business_day AS business_day,
            COALESCE(att.event_time, att.start_time) AS start_time,
            COALESCE(att.event_end_time, att.end_time) AS end_time,
            {duration} AS dur,
            att.source AS source,
            att.capture_method AS capture_method,
            att.card_reference AS card_reference,
            att.manual_reason AS manual_reason
        FROM sevadar_attendance att
        JOIN sevadar sv ON sv.id = att.sevadar_id
        JOIN sangat m ON m.id = sv.sangat_id
        JOIN centre ctr ON ctr.id = m.centre_id
        LEFT JOIN seva_area a ON a.id = att.seva_area_id
        WHERE {wsql}
        ORDER BY att.business_day DESC, att.event_time DESC, att.id
        LIMIT :lim
    """
    raw_rows = db.execute(text(sql), params).all()
    sevadar_refs = current_human_references(
        db, entity_type="sevadar", entity_uuids=[r.sevadar_id for r in raw_rows]
    )
    rows: list[AttendanceRegisterExportRow] = []
    for r in raw_rows:
        end = _as_iso_utc(r.end_time)
        rows.append(
            AttendanceRegisterExportRow(
                sevadar_id=display_reference(sevadar_refs.get(r.sevadar_id), r.simsv1_sevadar_id),
                simsv1_sevadar_id=r.simsv1_sevadar_id,
                simsv1_card_id=r.simsv1_card_id,
                first_name=r.first_name,
                last_name=r.last_name,
                centre_name=r.centre_name or "",
                seva_area=r.seva_area or "",
                business_day=_as_date(r.business_day),
                start=_as_iso_utc(r.start_time),
                end=end,
                status="CLOSED" if end else "OPEN",
                duration_minutes=str(int(r.dur)) if r.dur is not None else "",
                source=str(r.source) if r.source is not None else "",
                capture_method=str(r.capture_method) if r.capture_method is not None else "",
                card_reference=_safe_card_reference(r.card_reference),
                manual_reason=r.manual_reason,
            )
        )
    return rows


def render_attendance_register_csv(
    rows: list[AttendanceRegisterExportRow],
    *,
    generation_id: str,
    generated_at: datetime,
    filter_scope: dict[str, Any],
) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["# SIMS attendance register export"])
    writer.writerow(["# generated_at", generated_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")])
    writer.writerow(["# classification", CLASSIFICATION])
    writer.writerow(["# filter_scope", json.dumps(filter_scope, sort_keys=True)])
    writer.writerow([])
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        writer.writerow(
            [
                csv_neutralise(row.sevadar_id),
                csv_neutralise(row.simsv1_sevadar_id if row.simsv1_sevadar_id is not None else ""),
                csv_neutralise(row.simsv1_card_id),
                csv_neutralise(row.first_name),
                csv_neutralise(row.last_name),
                csv_neutralise(row.centre_name),
                csv_neutralise(row.seva_area),
                csv_neutralise(row.business_day),
                csv_neutralise(row.start),
                csv_neutralise(row.end),
                csv_neutralise(row.status),
                csv_neutralise(row.duration_minutes),
                csv_neutralise(row.source),
                csv_neutralise(row.capture_method),
                csv_neutralise(row.card_reference),
                csv_neutralise(row.manual_reason),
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
        entity_type="attendance_register_export",
        entity_id=new_uuid(),
        action="attendance.register.export.denied",
        actor_id=actor_id,
        centre_id=centre_id,
        field="export",
        old_value=filter_scope,
        new_value=reason,
    )
    db.commit()


def build_attendance_register_export(
    db: Session,
    *,
    actor_id: str,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    seva_area_id: str | None = None,
    sevadar_id: str | None = None,
    category: str | None = None,
    event_type_id: str | None = None,
    limit: int = 10000,
    centre_id_for_audit: str | None = None,
) -> AttendanceRegisterExportResult:
    filter_scope = freeze_filter_scope(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        date_from=date_from.isoformat() if date_from else None,
        date_to=date_to.isoformat() if date_to else None,
        seva_area_id=seva_area_id,
        sevadar_id=sevadar_id,
        category=category,
        event_type_id=event_type_id,
        limit=limit,
    )
    rows = build_attendance_register_export_rows(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        date_from=date_from,
        date_to=date_to,
        seva_area_id=seva_area_id,
        sevadar_id=sevadar_id,
        category=category,
        event_type_id=event_type_id,
        limit=limit,
    )
    mark_limit_reached(filter_scope, row_count=len(rows), limit=limit)
    generation_id = new_uuid()
    generated_at = datetime.now(UTC)
    body = render_attendance_register_csv(
        rows,
        generation_id=generation_id,
        generated_at=generated_at,
        filter_scope=filter_scope,
    )
    checksum = hashlib.sha256(body).hexdigest()
    audit_service.record_audit(
        db,
        entity_type="attendance_register_export",
        entity_id=generation_id,
        action="attendance.register.export",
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
    fname_from = date_from.isoformat() if date_from else "all"
    fname_to = date_to.isoformat() if date_to else "all"
    return AttendanceRegisterExportResult(
        body=body,
        generation_id=generation_id,
        generated_at=generated_at,
        stream_expires_at=generated_at + STREAM_TTL,
        checksum_sha256=checksum,
        classification=CLASSIFICATION,
        filter_scope=filter_scope,
        filename=f"attendance_register_{fname_from}_{fname_to}.csv",
        row_count=len(rows),
    )
