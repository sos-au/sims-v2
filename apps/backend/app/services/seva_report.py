"""Seva Report read model (Spec 10 RPT-04 / v1 Seva Report).

One row per ACTIVE non-deleted seva assignment. Dynamic certificate columns
come from ``certificate_type.show_on_report`` (v1 ``add_to_seva_report``).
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
from sqlmodel import Session, SQLModel

from app.models.base import new_uuid
from app.models.sangat import TitleEnum
from app.services import audit_service

_FORMULA_PREFIX = re.compile(r"^[\s\u200b\u200c\u200d\ufeff]*[=+\-@]")
STREAM_TTL = timedelta(hours=1)
CLASSIFICATION = "TRANSIENT"

BASE_CSV_COLUMNS = (
    "S.No",
    "Title",
    "First Name",
    "Last Name",
    "Centre",
    "Suburb",
    "Category",
    "Seva Area",
    "Team",
    "Role",
    "In seva since",
    "Mobile number",
    "Email address",
)


class SevaReportCertificateCell(SQLModel):
    id_number: str | None = None
    expiry_date: date | None = None


class SevaReportRow(SQLModel):
    serial_no: int
    seva_id: str
    sevadar_id: str
    sangat_id: str
    centre_id: str
    centre_name: str
    title: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    suburb: str | None = None
    category_id: str | None = None
    category_name: str
    area_id: str | None = None
    area_name: str
    sub_area_id: str | None = None
    team_name: str
    role: str
    in_seva_since: str
    start_date: date | None = None
    mobile: str | None = None
    email: str | None = None
    certificates: dict[str, SevaReportCertificateCell]


class SevaReportSummary(SQLModel):
    row_count: int
    centre_id: str | None = None
    category_id: str | None = None
    area_id: str | None = None
    sub_area_id: str | None = None
    role: str | None = None
    event_id: str | None = None


class SevaReportResponse(SQLModel):
    rows: list[SevaReportRow]
    certificate_columns: list[str]
    summary: SevaReportSummary


@dataclass(frozen=True)
class SevaExportResult:
    body: bytes
    generation_id: str
    generated_at: datetime
    stream_expires_at: datetime
    checksum_sha256: str
    classification: str
    filter_scope: dict[str, Any]
    filename: str
    report: SevaReportResponse


def csv_neutralise(value: object) -> str:
    s = "" if value is None else str(value)
    if _FORMULA_PREFIX.match(s):
        return "'" + s
    return s


def _as_date(value: date | datetime | str | None) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _display_title(raw: str | None) -> str | None:
    if raw in (None, "", "None"):
        return None
    text_val = str(raw)
    for member in TitleEnum:
        if text_val in {member.name, member.value}:
            return member.value
    return text_val


def format_in_seva_since(start: date | datetime | str | None) -> str:
    start_date = _as_date(start)
    if start_date is None:
        return "NA"
    return f"{start_date.day} {start_date.strftime('%B %Y')}"


def format_cert_expiry(expiry: date | datetime | str | None) -> str:
    """v1-style day/month/year without leading zeros."""
    expiry_date = _as_date(expiry)
    if expiry_date is None:
        return ""
    return f"{expiry_date.day}/{expiry_date.month}/{expiry_date.year}"


def freeze_filter_scope(
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None,
    category_id: str | None,
    area_id: str | None,
    sub_area_id: str | None,
    role: str | None,
    event_id: str | None,
    limit: int,
) -> dict[str, Any]:
    centres = None if allowed_centres is None else sorted(allowed_centres)
    return {
        "centre_ids": centres,
        "centre_id": centre_id,
        "category_id": category_id,
        "area_id": area_id,
        "sub_area_id": sub_area_id,
        "role": role,
        "event_id": event_id,
        "limit": limit,
    }


def build_seva_report(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    category_id: str | None = None,
    area_id: str | None = None,
    sub_area_id: str | None = None,
    role: str | None = None,
    event_id: str | None = None,
    limit: int = 2000,
) -> SevaReportResponse:
    where = [
        "s.deleted_at IS NULL",
        "sv.deleted_at IS NULL",
        "CAST(s.status AS TEXT) = 'ACTIVE'",
    ]
    params: dict[str, Any] = {"lim": limit}

    if allowed_centres is not None:
        if not allowed_centres:
            return SevaReportResponse(
                rows=[],
                certificate_columns=[],
                summary=SevaReportSummary(
                    row_count=0,
                    centre_id=centre_id,
                    category_id=category_id,
                    area_id=area_id,
                    sub_area_id=sub_area_id,
                    role=role,
                    event_id=event_id,
                ),
            )
        placeholders = []
        for i, cid in enumerate(sorted(allowed_centres)):
            key = f"c{i}"
            placeholders.append(f":{key}")
            params[key] = cid
        where.append(f"m.centre_id IN ({', '.join(placeholders)})")

    if centre_id is not None:
        where.append("m.centre_id = :centre_id")
        params["centre_id"] = centre_id
    if event_id is not None:
        where.append("s.event_id = :event_id")
        params["event_id"] = event_id
    if role is not None:
        where.append("CAST(s.role AS TEXT) = :role")
        params["role"] = role
    if sub_area_id is not None:
        where.append("s.seva_area_id = :sub_area_id")
        params["sub_area_id"] = sub_area_id
    elif area_id is not None:
        where.append("(leaf.id = :area_id OR leaf.parent_id = :area_id)")
        params["area_id"] = area_id
    elif category_id is not None:
        where.append(
            "(leaf.id = :category_id OR leaf.parent_id = :category_id "
            "OR parent.parent_id = :category_id OR grand.id = :category_id)"
        )
        params["category_id"] = category_id

    wsql = " AND ".join(where)
    sql = f"""
        SELECT
            s.id AS seva_id,
            sv.id AS sevadar_id,
            m.id AS sangat_id,
            m.centre_id AS centre_id,
            c.name AS centre_name,
            CAST(m.title AS TEXT) AS title,
            m.first_name AS first_name,
            m.last_name AS last_name,
            addr.suburb AS suburb,
            leaf.id AS leaf_id,
            leaf.name AS leaf_name,
            leaf.depth AS leaf_depth,
            parent.id AS parent_id,
            parent.name AS parent_name,
            parent.depth AS parent_depth,
            grand.id AS grand_id,
            grand.name AS grand_name,
            grand.depth AS grand_depth,
            CAST(s.role AS TEXT) AS role,
            s.start_date AS start_date,
            m.mobile AS mobile,
            m.email AS email
        FROM seva s
        JOIN sevadar sv ON sv.id = s.sevadar_id
        JOIN sangat m ON m.id = sv.sangat_id
        JOIN centre c ON c.id = m.centre_id
        JOIN seva_area leaf ON leaf.id = s.seva_area_id
        LEFT JOIN seva_area parent ON parent.id = leaf.parent_id
        LEFT JOIN seva_area grand ON grand.id = parent.parent_id
        LEFT JOIN sangat_address addr
            ON addr.sangat_id = m.id AND addr.is_primary = 1
        WHERE {wsql}
        ORDER BY c.name, grand.name, parent.name, leaf.name, m.first_name, m.last_name
        LIMIT :lim
    """
    raw_rows = db.execute(text(sql), params).all()

    sevadar_ids = sorted({r.sevadar_id for r in raw_rows})
    cert_map, cert_columns = _certificates_for_report(db, sevadar_ids)

    rows: list[SevaReportRow] = []
    for idx, r in enumerate(raw_rows, start=1):
        category_name, area_name, team_name, cat_id, area_id_out, sub_id = _taxonomy_labels(r)
        title = _display_title(r.title)
        rows.append(
            SevaReportRow(
                serial_no=idx,
                seva_id=r.seva_id,
                sevadar_id=r.sevadar_id,
                sangat_id=r.sangat_id,
                centre_id=r.centre_id,
                centre_name=r.centre_name or "",
                title=title,
                first_name=r.first_name,
                last_name=r.last_name,
                suburb=r.suburb,
                category_id=cat_id,
                category_name=category_name,
                area_id=area_id_out,
                area_name=area_name,
                sub_area_id=sub_id,
                team_name=team_name,
                role=str(r.role) if r.role is not None else "",
                in_seva_since=format_in_seva_since(r.start_date),
                start_date=_as_date(r.start_date),
                mobile=r.mobile,
                email=r.email,
                certificates={
                    name: cert_map.get(r.sevadar_id, {}).get(name, SevaReportCertificateCell())
                    for name in cert_columns
                },
            )
        )

    return SevaReportResponse(
        rows=rows,
        certificate_columns=cert_columns,
        summary=SevaReportSummary(
            row_count=len(rows),
            centre_id=centre_id,
            category_id=category_id,
            area_id=area_id,
            sub_area_id=sub_area_id,
            role=role,
            event_id=event_id,
        ),
    )


def _taxonomy_labels(r: Any) -> tuple[str, str, str, str | None, str | None, str | None]:
    """Return category, area, team names and ids from leaf/parent/grand depths."""
    if r.leaf_depth == 2:
        return (
            (r.grand_name or "").upper(),
            (r.parent_name or "").upper(),
            r.leaf_name or "",
            r.grand_id,
            r.parent_id,
            r.leaf_id,
        )
    if r.leaf_depth == 1:
        return (
            (r.parent_name or "").upper(),
            (r.leaf_name or "").upper(),
            r.leaf_name or "",
            r.parent_id,
            r.leaf_id,
            None,
        )
    # depth 0 category leaf assignment (unusual)
    return (
        (r.leaf_name or "").upper(),
        (r.leaf_name or "").upper(),
        r.leaf_name or "",
        r.leaf_id,
        None,
        None,
    )


def _certificates_for_report(
    db: Session, sevadar_ids: list[str]
) -> tuple[dict[str, dict[str, SevaReportCertificateCell]], list[str]]:
    if not sevadar_ids:
        return {}, []
    placeholders = []
    params: dict[str, Any] = {}
    for i, sid in enumerate(sevadar_ids):
        key = f"s{i}"
        placeholders.append(f":{key}")
        params[key] = sid
    sql = f"""
        SELECT
            sc.sevadar_id AS sevadar_id,
            ct.name AS cert_name,
            sc.id_number AS id_number,
            sc.expiry_date AS expiry_date
        FROM sevadar_certificate sc
        JOIN certificate_type ct ON ct.id = sc.certificate_type_id
        WHERE sc.sevadar_id IN ({", ".join(placeholders)})
          AND ct.show_on_report = 1
          AND ct.is_active = 1
        ORDER BY ct.name, sc.expiry_date DESC
    """
    cert_map: dict[str, dict[str, SevaReportCertificateCell]] = {sid: {} for sid in sevadar_ids}
    columns: set[str] = set()
    for r in db.execute(text(sql), params).all():
        columns.add(r.cert_name)
        # Keep first (latest expiry) per sevadar + cert name
        if r.cert_name not in cert_map[r.sevadar_id]:
            cert_map[r.sevadar_id][r.cert_name] = SevaReportCertificateCell(
                id_number=r.id_number,
                expiry_date=_as_date(r.expiry_date),
            )
    return cert_map, sorted(columns)


def render_seva_report_csv(
    report: SevaReportResponse,
    *,
    generation_id: str,
    generated_at: datetime,
    filter_scope: dict[str, Any],
) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["# SIMS seva report"])
    writer.writerow(["# generation_id", generation_id])
    writer.writerow(["# generated_at", generated_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")])
    writer.writerow(["# classification", CLASSIFICATION])
    writer.writerow(["# filter_scope", json.dumps(filter_scope, sort_keys=True)])
    writer.writerow([])

    centres = sorted({row.centre_name for row in report.rows if row.centre_name})
    writer.writerow(["Centre", ", ".join(centres)])
    writer.writerow(["Date", generated_at.astimezone(UTC).strftime("%d-%m-%Y %H:%M")])
    writer.writerow([])

    header = list(BASE_CSV_COLUMNS)
    for cert in report.certificate_columns:
        header.append(cert)
        header.append(f"{cert} Expiry")
    writer.writerow(header)

    for row in report.rows:
        cells: list[Any] = [
            row.serial_no,
            csv_neutralise(row.title),
            csv_neutralise(row.first_name),
            csv_neutralise(row.last_name),
            csv_neutralise(row.centre_name),
            csv_neutralise(row.suburb),
            csv_neutralise(row.category_name),
            csv_neutralise(row.area_name),
            csv_neutralise(row.team_name),
            csv_neutralise(row.role),
            csv_neutralise(row.in_seva_since),
            csv_neutralise(row.mobile),
            csv_neutralise(row.email),
        ]
        for cert in report.certificate_columns:
            cell = row.certificates.get(cert) or SevaReportCertificateCell()
            cells.append(csv_neutralise(cell.id_number))
            cells.append(format_cert_expiry(cell.expiry_date))
        writer.writerow(cells)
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
        entity_type="seva_report_export",
        entity_id=new_uuid(),
        action="reports.seva.export.denied",
        actor_id=actor_id,
        centre_id=centre_id,
        field="export",
        old_value=filter_scope,
        new_value=reason,
    )
    db.commit()


def build_seva_export(
    db: Session,
    *,
    actor_id: str,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    category_id: str | None = None,
    area_id: str | None = None,
    sub_area_id: str | None = None,
    role: str | None = None,
    event_id: str | None = None,
    limit: int = 2000,
    centre_id_for_audit: str | None = None,
) -> SevaExportResult:
    filter_scope = freeze_filter_scope(
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        category_id=category_id,
        area_id=area_id,
        sub_area_id=sub_area_id,
        role=role,
        event_id=event_id,
        limit=limit,
    )
    report = build_seva_report(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        category_id=category_id,
        area_id=area_id,
        sub_area_id=sub_area_id,
        role=role,
        event_id=event_id,
        limit=limit,
    )
    generation_id = new_uuid()
    generated_at = datetime.now(UTC)
    body = render_seva_report_csv(
        report,
        generation_id=generation_id,
        generated_at=generated_at,
        filter_scope=filter_scope,
    )
    checksum = hashlib.sha256(body).hexdigest()
    filename = "seva_report.csv"

    audit_service.record_audit(
        db,
        entity_type="seva_report_export",
        entity_id=generation_id,
        action="reports.seva.export",
        actor_id=actor_id,
        centre_id=centre_id_for_audit,
        field="export",
        old_value=filter_scope,
        new_value={
            "rows": len(report.rows),
            "checksum_sha256": checksum,
            "classification": CLASSIFICATION,
            "certificate_columns": report.certificate_columns,
        },
    )
    db.commit()

    return SevaExportResult(
        body=body,
        generation_id=generation_id,
        generated_at=generated_at,
        stream_expires_at=generated_at + STREAM_TTL,
        checksum_sha256=checksum,
        classification=CLASSIFICATION,
        filter_scope=filter_scope,
        filename=filename,
        report=report,
    )
