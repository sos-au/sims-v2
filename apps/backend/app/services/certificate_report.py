"""Certificate Compliance Report read model (Spec 10).

Standalone report — one row per active sevadar's most-recent certificate for
a chosen centre certificate type. Certificate type selection uses its canonical
UUID, not an operator-supplied code.
"""

from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import text
from sqlmodel import Session, SQLModel, select

from app.core.time import centre_today
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.sevadar import CertificateType
from app.services import audit_service
from app.services.code_labels import plain_code
from app.services.display_time import database_today, export_date_or_blank
from app.services.export_bounds import mark_limit_reached
from app.services.export_presentation import (
    UNAVAILABLE,
    centre_name,
    centre_scope,
    certificate_type_name,
)
from app.services.identifiers import current_human_references, display_reference

DEFAULT_LEAD_DAYS = 30
STREAM_TTL = timedelta(hours=1)
CLASSIFICATION = "OPERATIONAL"

CertExpiryStatus = Literal["VALID", "EXPIRING", "EXPIRED", "MISSING", "NONE"]

CSV_COLUMNS = (
    "Sevadar",
    "Phone",
    "Sangat",
    "Centre",
    "First name",
    "Last name",
    "SIMS v1 Sevadar ID",
    "Card ID",
    "Status",
    "Certificate type name",
    "ID number",
    "Expiry date",
    "Days until expiry",
)


class CertificateReportRow(SQLModel):
    sevadar_id: str
    sangat_id: str
    centre_id: str
    first_name: str | None = None
    last_name: str | None = None
    phone: str | None = None
    simsv1_sevadar_id: int | None = None
    card_id: str | None = None
    certificate_type_id: str | None = None
    certificate_type_name: str | None = None
    id_number: str | None = None
    expiry_date: date | None = None
    status: CertExpiryStatus
    days_until_expiry: int | None = None


class CertificateReportSummary(SQLModel):
    row_count: int
    expired: int
    expiring: int
    valid: int
    missing: int
    none: int
    lead_days: int
    certificate_type_id: str
    centre_id: str | None = None
    certificate_status: str | None = None
    as_of: date


class CertificateReportResponse(SQLModel):
    rows: list[CertificateReportRow]
    summary: CertificateReportSummary


@dataclass(frozen=True)
class CertificateExportResult:
    body: bytes
    generation_id: str
    generated_at: datetime
    stream_expires_at: datetime
    checksum_sha256: str
    classification: str
    filter_scope: dict[str, Any]
    filename: str
    report: CertificateReportResponse


def cert_expiry_status(
    expiry_date: date | None, *, today: date, lead_days: int
) -> tuple[CertExpiryStatus, int | None]:
    if expiry_date is None:
        return "NONE", None
    days = (expiry_date - today).days
    if days < 0:
        return "EXPIRED", days
    if days <= lead_days:
        return "EXPIRING", days
    return "VALID", days


def _resolve_centres(allowed_centres: set[str] | None, centre_id: str | None) -> set[str] | None:
    if centre_id is not None:
        if allowed_centres is not None and centre_id not in allowed_centres:
            return set()
        return {centre_id}
    return allowed_centres


def _add_status_filter(
    where: list[str],
    params: dict,
    status_filter: CertExpiryStatus | None,
    today: date,
    lead_days: int,
) -> None:
    if status_filter == "MISSING":
        where.append("(ct.id IS NULL OR sc.id IS NULL)")
    elif status_filter == "NONE":
        where.extend(["ct.id IS NOT NULL", "sc.id IS NOT NULL", "sc.expiry_date IS NULL"])
    elif status_filter == "EXPIRED":
        where.extend(["sc.id IS NOT NULL", "sc.expiry_date < :status_today"])
        params["status_today"] = today.isoformat()
    elif status_filter == "EXPIRING":
        where.extend(
            [
                "sc.id IS NOT NULL",
                "sc.expiry_date >= :status_today",
                "sc.expiry_date <= :status_until",
            ]
        )
        params["status_today"] = today.isoformat()
        params["status_until"] = (today + timedelta(days=lead_days)).isoformat()
    elif status_filter == "VALID":
        where.extend(["sc.id IS NOT NULL", "sc.expiry_date > :status_until"])
        params["status_until"] = (today + timedelta(days=lead_days)).isoformat()


def build_certificate_report(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    certificate_type_id: str | None = None,
    lead_days: int = DEFAULT_LEAD_DAYS,
    certificate_status_filter: CertExpiryStatus | None = None,
    as_of: date | None = None,
    limit: int = 2000,
) -> CertificateReportResponse:
    if not certificate_type_id:
        raise ValueError("certificate_type_id is required")
    if lead_days < 0:
        raise ValueError("lead_days must be >= 0")
    if limit < 1 or limit > 10000:
        raise ValueError("limit must be between 1 and 10000")
    selected_centre_id = centre_id
    if certificate_type_id:
        certificate_type = db.get(CertificateType, certificate_type_id)
        if certificate_type is None or not certificate_type.is_active:
            raise ValueError("certificate_type_id must reference an active certificate type")
        if centre_id is not None and certificate_type.centre_id != centre_id:
            raise ValueError("certificate_type_id does not belong to centre_id")
        selected_centre_id = certificate_type.centre_id
        centre_ids = (
            set()
            if allowed_centres is not None and selected_centre_id not in allowed_centres
            else {selected_centre_id}
        )
    else:
        centre_ids = _resolve_centres(allowed_centres, centre_id)

    today = as_of or (
        centre_today(db, selected_centre_id) if selected_centre_id else database_today(db)
    )
    rows: list[CertificateReportRow] = []
    if centre_ids is None or len(centre_ids) > 0:
        params: dict[str, object] = {"lim": limit, "certificate_type_id": certificate_type_id}
        where = ["sd.status = 'Active'"]
        if centre_ids is not None:
            placeholders = ", ".join(f":c{i}" for i, _ in enumerate(centre_ids))
            where.append(f"m.centre_id IN ({placeholders})")
            for i, cid in enumerate(centre_ids):
                params[f"c{i}"] = cid
        _add_status_filter(where, params, certificate_status_filter, today, lead_days)

        raw_rows = db.execute(
            text(
                "SELECT sd.id, sd.sangat_id, m.centre_id, m.first_name, m.last_name, "
                "m.mobile, "
                "sd.simsv1_sevadar_id, sd.card_id, "
                "ct.id AS ct_id, ct.name, "
                "sc.id AS sc_id, sc.id_number, sc.expiry_date "
                "FROM sevadar sd "
                "JOIN sangat m ON m.id = sd.sangat_id "
                "LEFT JOIN certificate_type ct "
                "  ON ct.id = :certificate_type_id "
                " AND ct.centre_id = m.centre_id AND ct.is_active = 1 "
                "LEFT JOIN sevadar_certificate sc "
                "  ON sc.id = ("
                "    SELECT sc2.id FROM sevadar_certificate sc2 "
                "    WHERE sc2.sevadar_id = sd.id AND sc2.certificate_type_id = ct.id "
                "    ORDER BY (sc2.expiry_date IS NULL), sc2.expiry_date DESC, sc2.created_at DESC "
                "    LIMIT 1"
                "  ) "
                f"WHERE {' AND '.join(where)} "
                "ORDER BY m.last_name, m.first_name, sd.id "
                "LIMIT :lim"
            ),
            params,
        ).all()

        for row in raw_rows:
            ct_id = row[8]
            sc_id = row[10]
            expiry = row[12]
            if isinstance(expiry, str):
                expiry = date.fromisoformat(expiry[:10])
            if ct_id is None or sc_id is None:
                status: CertExpiryStatus = "MISSING"
                days = None
            else:
                status, days = cert_expiry_status(expiry, today=today, lead_days=lead_days)
            rows.append(
                CertificateReportRow(
                    sevadar_id=row[0],
                    sangat_id=row[1],
                    centre_id=row[2],
                    first_name=row[3],
                    last_name=row[4],
                    phone=row[5],
                    simsv1_sevadar_id=row[6],
                    card_id=row[7],
                    certificate_type_id=ct_id,
                    certificate_type_name=row[9],
                    id_number=row[11],
                    expiry_date=expiry,
                    status=status,
                    days_until_expiry=days,
                )
            )

    return CertificateReportResponse(
        rows=rows,
        summary=CertificateReportSummary(
            row_count=len(rows),
            expired=sum(1 for r in rows if r.status == "EXPIRED"),
            expiring=sum(1 for r in rows if r.status == "EXPIRING"),
            valid=sum(1 for r in rows if r.status == "VALID"),
            missing=sum(1 for r in rows if r.status == "MISSING"),
            none=sum(1 for r in rows if r.status == "NONE"),
            lead_days=lead_days,
            certificate_type_id=certificate_type_id,
            centre_id=selected_centre_id,
            certificate_status=certificate_status_filter,
            as_of=today,
        ),
    )


def freeze_filter_scope(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None,
    certificate_type_id: str | None,
    lead_days: int,
    certificate_status_filter: str | None,
    as_of: date | None = None,
    limit: int,
) -> dict[str, Any]:
    return {
        "centres": centre_scope(db, allowed_centres),
        "selected_centre": centre_name(db, centre_id),
        "certificate_type": certificate_type_name(db, certificate_type_id),
        "lead_days": lead_days,
        "certificate_status": certificate_status_filter,
        "as_of": as_of.isoformat() if as_of else None,
        "limit": limit,
    }


def _centre_names(db: Session, centre_ids: set[str]) -> dict[str, str]:
    if not centre_ids:
        return {}
    return {
        centre_id: str(name) if name else UNAVAILABLE
        for centre_id, name in db.exec(
            select(Centre.id, Centre.name).where(Centre.id.in_(centre_ids))
        ).all()
    }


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
        entity_type="certificate_report_export",
        entity_id=new_uuid(),
        action="reports.certificate.export.denied",
        actor_id=actor_id,
        centre_id=centre_id,
        field="export",
        old_value=filter_scope,
        new_value=reason,
    )
    db.commit()


def _safe_csv_value(value: object) -> object:
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return f"'{value}"
    return value


def render_certificate_report_csv(
    report: CertificateReportResponse,
    *,
    human_references=None,
    centre_names: dict[str, str] | None = None,
) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)

    def write_row(values: list[object]) -> None:
        writer.writerow([_safe_csv_value(value) for value in values])

    write_row(list(CSV_COLUMNS))
    for row in report.rows:
        sevadar_ref = display_reference(
            human_references.get(("sevadar", row.sevadar_id)) if human_references else None,
            row.simsv1_sevadar_id,
        )
        sangat_ref = display_reference(
            human_references.get(("sangat", row.sangat_id)) if human_references else None
        )
        write_row(
            [
                sevadar_ref,
                row.phone or "",
                sangat_ref,
                (centre_names or {}).get(row.centre_id, UNAVAILABLE),
                row.first_name or "",
                row.last_name or "",
                row.simsv1_sevadar_id if row.simsv1_sevadar_id is not None else "",
                row.card_id or "",
                plain_code("status", row.status),
                row.certificate_type_name or "",
                row.id_number or "",
                export_date_or_blank(row.expiry_date),
                row.days_until_expiry if row.days_until_expiry is not None else "",
            ]
        )
    return buf.getvalue().encode("utf-8")


def build_certificate_export(
    db: Session,
    *,
    actor_id: str,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    certificate_type_id: str | None = None,
    lead_days: int = DEFAULT_LEAD_DAYS,
    certificate_status_filter: CertExpiryStatus | None = None,
    as_of: date | None = None,
    limit: int = 2000,
    centre_id_for_audit: str | None = None,
) -> CertificateExportResult:
    generation_id = new_uuid()
    generated_at = datetime.now(UTC)
    stream_expires_at = generated_at + STREAM_TTL
    report = build_certificate_report(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        certificate_type_id=certificate_type_id,
        lead_days=lead_days,
        certificate_status_filter=certificate_status_filter,
        as_of=as_of,
        limit=limit,
    )
    effective_scope_centres = allowed_centres
    effective_centre_id = centre_id_for_audit or centre_id
    selected_centre_id = report.summary.centre_id
    if (
        certificate_type_id
        and selected_centre_id
        and (allowed_centres is None or selected_centre_id in allowed_centres)
    ):
        effective_scope_centres = {selected_centre_id}
        effective_centre_id = selected_centre_id
    filter_scope = freeze_filter_scope(
        db,
        allowed_centres=effective_scope_centres,
        centre_id=effective_centre_id,
        certificate_type_id=report.summary.certificate_type_id,
        lead_days=lead_days,
        certificate_status_filter=certificate_status_filter,
        as_of=report.summary.as_of,
        limit=limit,
    )
    mark_limit_reached(filter_scope, row_count=len(report.rows), limit=limit)

    sevadar_ids = [row.sevadar_id for row in report.rows]
    sangat_ids = [row.sangat_id for row in report.rows]
    human_references: dict[tuple[str, str], str] = {}
    for entity_type, entity_ids in (("sevadar", sevadar_ids), ("sangat", sangat_ids)):
        human_references.update(
            {
                (entity_type, entity_id): reference
                for entity_id, reference in current_human_references(
                    db, entity_type=entity_type, entity_uuids=entity_ids
                ).items()
            }
        )

    body = render_certificate_report_csv(
        report,
        human_references=human_references,
        centre_names=_centre_names(db, {row.centre_id for row in report.rows}),
    )
    checksum = hashlib.sha256(body).hexdigest()
    filename = f"certificate-compliance-report-{report.summary.as_of.isoformat()}.csv"

    audit_service.record_audit(
        db,
        entity_type="certificate_report_export",
        entity_id=generation_id,
        action="reports.certificate.export",
        actor_id=actor_id,
        centre_id=effective_centre_id,
        field="export",
        old_value=filter_scope,
        new_value={
            "rows": len(report.rows),
            "checksum_sha256": checksum,
            "classification": CLASSIFICATION,
        },
    )
    db.commit()

    return CertificateExportResult(
        body=body,
        generation_id=generation_id,
        generated_at=generated_at,
        stream_expires_at=stream_expires_at,
        checksum_sha256=checksum,
        classification=CLASSIFICATION,
        filter_scope=filter_scope,
        filename=filename,
        report=report,
    )
