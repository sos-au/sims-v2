"""Spec 10 EXP-05 — Seva assignment changelist CSV export.

Distinct from RPT-04 (``/reports/seva``): assignment lifecycle rows including
CLOSED/INACTIVE, no dynamic certificate columns. Permission ``seva.export``.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlmodel import Session, select

from app.models.base import new_uuid
from app.models.seva_area import SevaArea
from app.services import audit_service
from app.services.code_labels import classification_text, plain_code
from app.services.display_time import export_date, export_generated
from app.services.export_bounds import mark_limit_reached
from app.services.export_presentation import (
    centre_name,
    centre_scope,
    event_name,
    seva_area_path,
)
from app.services.files import photo_url as _photo_url
from app.services.filter_description import filter_text
from app.services.identifiers import current_human_references, display_reference
from app.services.people_search import build_search_clauses

CLASSIFICATION = "TRANSIENT"
STREAM_TTL = timedelta(minutes=15)
_FORMULA_PREFIX = re.compile(r"^[\s\u200b\u200c\u200d\ufeff]*[=+\-@]")

CSV_COLUMNS = [
    "Sevadar ID",
    "SIMS v1 Sevadar ID",
    "Card ID",
    "First Name",
    "Last Name",
    "Centre",
    "Category",
    "Seva Area",
    "Sub-area",
    "Role",
    "Status",
    "Start",
    "End",
    "Event",
    "Comments",
]


def csv_neutralise(value: Any) -> str:
    if value is None:
        return ""
    text_value = str(value)
    if _FORMULA_PREFIX.match(text_value):
        return f"'{text_value}"
    return text_value


def _as_date(value: date | datetime | str | None) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


@dataclass(frozen=True)
class SevaAssignmentExportRow:
    sevadar_id: str
    simsv1_sevadar_id: int | None
    card_id: str | None
    first_name: str | None
    last_name: str | None
    centre_name: str
    category: str
    area: str
    sub_area: str
    role: str
    status: str
    start_date: str
    end_date: str
    event_name: str
    comments: str | None


@dataclass(frozen=True)
class SevaAssignmentExportResult:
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
    category: str | None,
    status: str | None,
    role: str | None,
    seva_area_id: str | None,
    event_id: str | None,
    search: str | None,
    limit: int,
) -> dict[str, Any]:
    return {
        "centres": centre_scope(db, allowed_centres),
        "selected_centre": centre_name(db, centre_id),
        "category": category,
        "status": status,
        "role": role,
        "seva_area": seva_area_path(db, seva_area_id),
        "event": event_name(db, event_id),
        "search": search,
        "limit": limit,
    }


def _taxonomy_labels(r: Any) -> tuple[str, str, str]:
    if r.leaf_depth == 2:
        return (
            (r.grand_name or "").upper(),
            (r.parent_name or "").upper(),
            r.leaf_name or "",
        )
    if r.leaf_depth == 1:
        return (
            (r.parent_name or "").upper(),
            (r.leaf_name or "").upper(),
            "",
        )
    return ((r.leaf_name or "").upper(), "", "")


def _assignments_where(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    category: str | None = None,
    status: str | None = None,
    role: str | None = None,
    seva_area_id: str | None = None,
    event_id: str | None = None,
    search: str | None = None,
    seva_ids: list[str] | None = None,
) -> tuple[str, dict[str, Any]] | None:
    """Shared WHERE for the assignment changelist (export + paged list).

    Returns ``None`` when the filter combination can match no rows (empty
    centre scope or an unknown category), so callers return an empty result
    instead of running SQL.

    "Attendance Register" rows are excluded: that area is an admin artefact
    written by check-in, hidden everywhere else in the UI and never directly
    assignable, so the changelist conforms (product decision, 2026-10-21).
    """
    where = [
        "s.deleted_at IS NULL",
        "(leaf.name <> :excluded_area "
        "AND COALESCE(parent.name, '') <> :excluded_area "
        "AND COALESCE(grand.name, '') <> :excluded_area)",
    ]
    params: dict[str, Any] = {"excluded_area": "Attendance Register"}

    if allowed_centres is not None:
        if not allowed_centres:
            return None
        keys = [f"c{i}" for i in range(len(allowed_centres))]
        where.append("m.centre_id IN (" + ",".join(f":{k}" for k in keys) + ")")
        params.update(dict(zip(keys, sorted(allowed_centres), strict=True)))
    elif centre_id is not None:
        where.append("m.centre_id = :centre_id")
        params["centre_id"] = centre_id

    if status is not None:
        where.append("s.status = :status")
        params["status"] = status
    if role is not None:
        where.append("s.role = :role")
        params["role"] = role
    if event_id is not None:
        where.append("s.event_id = :event_id")
        params["event_id"] = event_id
    if seva_area_id is not None:
        where.append(
            "(leaf.id = :seva_area_id OR leaf.parent_id = :seva_area_id "
            "OR parent.parent_id = :seva_area_id)"
        )
        params["seva_area_id"] = seva_area_id
    if seva_ids is not None:
        if not seva_ids:
            return None
        keys = [f"sid{i}" for i in range(len(seva_ids))]
        where.append("s.id IN (" + ",".join(f":{k}" for k in keys) + ")")
        params.update(dict(zip(keys, seva_ids, strict=True)))

    if category is not None and category != "All":
        roots = db.exec(
            select(SevaArea.id).where(SevaArea.name == category, SevaArea.depth == 0)
        ).all()
        if not roots:
            return None
        root_keys = []
        for i, rid in enumerate(roots):
            key = f"cat{i}"
            root_keys.append(f":{key}")
            params[key] = rid
        where.append(
            f"(leaf.id IN ({', '.join(root_keys)}) "
            f"OR leaf.parent_id IN ({', '.join(root_keys)}) "
            f"OR parent.parent_id IN ({', '.join(root_keys)}) "
            f"OR grand.id IN ({', '.join(root_keys)}))"
        )

    if search:
        frags, sparams = build_search_clauses(
            search,
            alias="m",
            phone_cols=["mobile", "alt_phone"],
            numeric_id_cols=["sv.simsv1_sevadar_id", "sv.card_id"],
        )
        where.extend(frags)
        params.update(sparams)

    return " AND ".join(where), params


def build_seva_assignment_export_rows(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    category: str | None = None,
    status: str | None = None,
    role: str | None = None,
    seva_area_id: str | None = None,
    event_id: str | None = None,
    search: str | None = None,
    seva_ids: list[str] | None = None,
    limit: int = 10000,
) -> list[SevaAssignmentExportRow]:
    if limit < 1 or limit > 10000:
        raise ValueError("limit must be between 1 and 10000")

    built = _assignments_where(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        category=category,
        status=status,
        role=role,
        seva_area_id=seva_area_id,
        event_id=event_id,
        search=search,
        seva_ids=seva_ids,
    )
    if built is None:
        return []
    wsql, params = built
    params["lim"] = limit
    sql = f"""
        SELECT
            s.id AS seva_id,
            sv.id AS sevadar_id,
            sv.simsv1_sevadar_id AS simsv1_sevadar_id,
            sv.card_id AS card_id,
            m.first_name AS first_name,
            m.last_name AS last_name,
            c.name AS centre_name,
            leaf.id AS leaf_id,
            leaf.name AS leaf_name,
            leaf.depth AS leaf_depth,
            parent.id AS parent_id,
            parent.name AS parent_name,
            parent.depth AS parent_depth,
            grand.id AS grand_id,
            grand.name AS grand_name,
            grand.depth AS grand_depth,
            s.role AS role,
            s.status AS status,
            s.start_date AS start_date,
            s.end_date AS end_date,
            e.name AS event_name,
            s.comments AS comments
        FROM seva s
        JOIN sevadar sv ON sv.id = s.sevadar_id
        JOIN sangat m ON m.id = sv.sangat_id
        JOIN centre c ON c.id = m.centre_id
        JOIN seva_area leaf ON leaf.id = s.seva_area_id
        LEFT JOIN seva_area parent ON parent.id = leaf.parent_id
        LEFT JOIN seva_area grand ON grand.id = parent.parent_id
        LEFT JOIN event e ON e.id = s.event_id
        WHERE {wsql}
        ORDER BY c.name, grand.name, parent.name, leaf.name,
                 m.first_name, m.last_name, s.start_date, s.id
        LIMIT :lim
    """
    raw_rows = db.execute(text(sql), params).all()
    sevadar_refs = current_human_references(
        db, entity_type="sevadar", entity_uuids=[r.sevadar_id for r in raw_rows]
    )
    rows: list[SevaAssignmentExportRow] = []
    for r in raw_rows:
        category_name, area_name, sub_area = _taxonomy_labels(r)
        start = _as_date(r.start_date)
        end = _as_date(r.end_date)
        rows.append(
            SevaAssignmentExportRow(
                sevadar_id=display_reference(sevadar_refs.get(r.sevadar_id), r.simsv1_sevadar_id),
                simsv1_sevadar_id=r.simsv1_sevadar_id,
                card_id=r.card_id,
                first_name=r.first_name,
                last_name=r.last_name,
                centre_name=r.centre_name or "",
                category=category_name,
                area=area_name,
                sub_area=sub_area,
                role=str(r.role) if r.role is not None else "",
                status=str(r.status) if r.status is not None else "",
                start_date=export_date(start) if start else "",
                end_date=export_date(end) if end else "",
                event_name=r.event_name or "",
                comments=r.comments,
            )
        )
    return rows


@dataclass(frozen=True)
class SevaAssignmentListRow:
    """One changelist row for the paged Seva Assignments screen."""

    id: str
    sevadar_id: str
    sevadar_ref: str | None
    simsv1_sevadar_id: int | None
    card_id: str | None
    first_name: str | None
    last_name: str | None
    mobile: str | None
    photo_url: str | None
    centre_id: str
    centre_name: str
    seva_area_id: str
    category: str | None
    area: str | None
    sub_area: str | None
    role: str
    status: str
    start_date: str | None
    end_date: str | None
    event_id: str
    event_name: str | None
    comments: str | None


_ASSIGNMENTS_FROM = """
        FROM seva s
        JOIN sevadar sv ON sv.id = s.sevadar_id
        JOIN sangat m ON m.id = sv.sangat_id
        JOIN centre c ON c.id = m.centre_id
        JOIN seva_area leaf ON leaf.id = s.seva_area_id
        LEFT JOIN seva_area parent ON parent.id = leaf.parent_id
        LEFT JOIN seva_area grand ON grand.id = parent.parent_id
        LEFT JOIN event e ON e.id = s.event_id
"""


def list_seva_assignment_rows(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    category: str | None = None,
    status: str | None = None,
    role: str | None = None,
    seva_area_id: str | None = None,
    event_id: str | None = None,
    search: str | None = None,
    offset: int = 0,
    limit: int = 50,
) -> tuple[int, list[SevaAssignmentListRow]]:
    """Paged changelist query (legacy Seva admin equivalent)."""
    if limit < 1 or limit > 200:
        raise ValueError("limit must be between 1 and 200")
    if offset < 0:
        raise ValueError("offset must be >= 0")

    built = _assignments_where(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        category=category,
        status=status,
        role=role,
        seva_area_id=seva_area_id,
        event_id=event_id,
        search=search,
    )
    if built is None:
        return 0, []
    wsql, params = built

    total = db.execute(
        text(f"SELECT COUNT(*) {_ASSIGNMENTS_FROM} WHERE {wsql}"), params
    ).scalar_one()
    page_params = {**params, "lim": limit, "off": offset}
    raw_rows = db.execute(
        text(
            f"""
        SELECT
            s.id AS seva_id,
            sv.id AS sevadar_id,
            sv.simsv1_sevadar_id AS simsv1_sevadar_id,
            sv.card_id AS card_id,
            sv.photo_file_id AS photo_file_id,
            m.first_name AS first_name,
            m.last_name AS last_name,
            m.mobile AS mobile,
            m.centre_id AS centre_id,
            c.name AS centre_name,
            leaf.id AS leaf_id,
            leaf.name AS leaf_name,
            leaf.depth AS leaf_depth,
            parent.name AS parent_name,
            grand.name AS grand_name,
            s.role AS role,
            s.status AS status,
            s.start_date AS start_date,
            s.end_date AS end_date,
            s.event_id AS event_id,
            e.name AS event_name,
            s.comments AS comments
        {_ASSIGNMENTS_FROM}
        WHERE {wsql}
        ORDER BY c.name, grand.name, parent.name, leaf.name,
                 m.first_name, m.last_name, s.start_date, s.id
        LIMIT :lim OFFSET :off
    """
        ),
        page_params,
    ).all()
    sevadar_refs = current_human_references(
        db, entity_type="sevadar", entity_uuids=[r.sevadar_id for r in raw_rows]
    )
    rows: list[SevaAssignmentListRow] = []
    for r in raw_rows:
        # Raw-case labels for the screen (the CSV export upper-cases them).
        if r.leaf_depth == 2:
            category_name, area_name, sub_area = r.grand_name, r.parent_name, r.leaf_name
        elif r.leaf_depth == 1:
            category_name, area_name, sub_area = r.parent_name, r.leaf_name, ""
        else:
            category_name, area_name, sub_area = r.leaf_name, "", ""
        start = _as_date(r.start_date)
        end = _as_date(r.end_date)
        rows.append(
            SevaAssignmentListRow(
                id=r.seva_id,
                sevadar_id=r.sevadar_id,
                sevadar_ref=sevadar_refs.get(r.sevadar_id),
                simsv1_sevadar_id=r.simsv1_sevadar_id,
                card_id=r.card_id,
                first_name=r.first_name,
                last_name=r.last_name,
                mobile=r.mobile,
                photo_url=_photo_url(r.photo_file_id, "thumbnail"),
                centre_id=r.centre_id,
                centre_name=r.centre_name or "",
                seva_area_id=r.leaf_id,
                category=category_name or None,
                area=area_name or None,
                sub_area=sub_area or None,
                role=str(r.role) if r.role is not None else "",
                status=str(r.status) if r.status is not None else "",
                start_date=start.isoformat() if start else None,
                end_date=end.isoformat() if end else None,
                event_id=r.event_id,
                event_name=r.event_name,
                comments=r.comments,
            )
        )
    return int(total), rows


def render_seva_assignment_list_csv(
    rows: list[SevaAssignmentExportRow],
    *,
    generation_id: str,
    generated_label: str,
    filter_text: str,
) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["# SIMS seva assignment list export"])
    writer.writerow(["# Generated", generated_label])
    writer.writerow(["# Classification", classification_text(CLASSIFICATION)])
    writer.writerow(["# Filters", filter_text])
    writer.writerow([])
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        writer.writerow(
            [
                csv_neutralise(row.sevadar_id),
                csv_neutralise(row.simsv1_sevadar_id if row.simsv1_sevadar_id is not None else ""),
                csv_neutralise(row.card_id),
                csv_neutralise(row.first_name),
                csv_neutralise(row.last_name),
                csv_neutralise(row.centre_name),
                csv_neutralise(row.category),
                csv_neutralise(row.area),
                csv_neutralise(row.sub_area),
                csv_neutralise(plain_code("role", row.role)),
                csv_neutralise(plain_code("status", row.status)),
                csv_neutralise(row.start_date),
                csv_neutralise(row.end_date),
                csv_neutralise(row.event_name),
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
        entity_type="seva_assignment_list_export",
        entity_id=new_uuid(),
        action="seva.export.denied",
        actor_id=actor_id,
        centre_id=centre_id,
        field="export",
        old_value=filter_scope,
        new_value=reason,
    )
    db.commit()


def build_seva_assignment_list_export(
    db: Session,
    *,
    actor_id: str,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    category: str | None = None,
    status: str | None = None,
    role: str | None = None,
    seva_area_id: str | None = None,
    event_id: str | None = None,
    search: str | None = None,
    seva_ids: list[str] | None = None,
    limit: int = 10000,
    centre_id_for_audit: str | None = None,
) -> SevaAssignmentExportResult:
    filter_scope = freeze_filter_scope(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        category=category,
        status=status,
        role=role,
        seva_area_id=seva_area_id,
        event_id=event_id,
        search=search,
        limit=limit,
    )
    rows = build_seva_assignment_export_rows(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        category=category,
        status=status,
        role=role,
        seva_area_id=seva_area_id,
        event_id=event_id,
        search=search,
        seva_ids=seva_ids,
        limit=limit,
    )
    mark_limit_reached(filter_scope, row_count=len(rows), limit=limit)
    generation_id = new_uuid()
    generated_at = datetime.now(UTC)
    body = render_seva_assignment_list_csv(
        rows,
        generation_id=generation_id,
        generated_label=export_generated(db, generated_at),
        filter_text=filter_text(db, filter_scope),
    )
    checksum = hashlib.sha256(body).hexdigest()
    audit_service.record_audit(
        db,
        entity_type="seva_assignment_list_export",
        entity_id=generation_id,
        action="seva.export",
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
    return SevaAssignmentExportResult(
        body=body,
        generation_id=generation_id,
        generated_at=generated_at,
        stream_expires_at=generated_at + STREAM_TTL,
        checksum_sha256=checksum,
        classification=CLASSIFICATION,
        filter_scope=filter_scope,
        filename="seva_assignment_list.csv",
        row_count=len(rows),
    )
