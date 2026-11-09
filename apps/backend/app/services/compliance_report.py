"""Induction + certificate compliance report read model.

Certificate type selection uses its canonical UUID, not an operator-supplied
code.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from sqlalchemy import text
from sqlmodel import Session, SQLModel, select

from app.core.time import centre_today
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.sevadar import CertificateType
from app.services import audit_service
from app.services.code_labels import plain_code
from app.services.display_time import database_today, export_date, export_date_or_blank
from app.services.export_presentation import (
    UNAVAILABLE,
    centre_name,
    centre_scope,
    certificate_type_name,
)
from app.services.filter_description import filter_text
from app.services.identifiers import current_human_references, display_reference

DEFAULT_LEAD_DAYS = 30

CertExpiryStatus = Literal["VALID", "EXPIRING", "EXPIRED", "MISSING", "NONE"]
InductionStatus = Literal["COMPLETE", "COMPLETE_NO_DATE", "INCOMPLETE"]


class ComplianceInductionRow(SQLModel):
    sevadar_id: str
    sangat_id: str
    centre_id: str
    first_name: str | None = None
    last_name: str | None = None
    simsv1_sevadar_id: int | None = None
    card_id: str | None = None
    induction_completed: bool
    induction_completed_at: date | None = None
    status: InductionStatus


class ComplianceCertificateRow(SQLModel):
    sevadar_id: str
    sangat_id: str
    centre_id: str
    first_name: str | None = None
    last_name: str | None = None
    simsv1_sevadar_id: int | None = None
    card_id: str | None = None
    certificate_type_id: str | None = None
    certificate_type_name: str | None = None
    id_number: str | None = None
    expiry_date: date | None = None
    status: CertExpiryStatus
    days_until_expiry: int | None = None


class ComplianceReportSummary(SQLModel):
    induction_incomplete: int
    induction_complete_no_date: int
    induction_complete: int
    certificate_expired: int
    certificate_expiring: int
    certificate_valid: int
    certificate_missing: int
    certificate_none: int
    lead_days: int
    certificate_type_id: str | None = None
    as_of: date


class ComplianceReportResponse(SQLModel):
    induction_rows: list[ComplianceInductionRow]
    certificate_rows: list[ComplianceCertificateRow]
    summary: ComplianceReportSummary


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


def induction_status(*, completed: bool, completed_at: date | None) -> InductionStatus:
    if not completed:
        return "INCOMPLETE"
    if completed_at is None:
        return "COMPLETE_NO_DATE"
    return "COMPLETE"


def build_compliance_report(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    certificate_type_id: str | None = None,
    lead_days: int = DEFAULT_LEAD_DAYS,
    induction_status_filter: InductionStatus | None = None,
    certificate_status_filter: CertExpiryStatus | None = None,
    as_of: date | None = None,
    limit: int = 2000,
) -> ComplianceReportResponse:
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
    induction_rows = _induction_rows(
        db,
        centre_ids=centre_ids,
        status_filter=induction_status_filter,
        limit=limit,
    )
    certificate_rows = _certificate_rows(
        db,
        centre_ids=centre_ids,
        certificate_type_id=certificate_type_id,
        lead_days=lead_days,
        today=today,
        status_filter=certificate_status_filter,
        limit=limit,
    )
    counts = _summary_counts(
        db,
        centre_ids=centre_ids,
        certificate_type_id=certificate_type_id,
        lead_days=lead_days,
        today=today,
    )
    summary = ComplianceReportSummary(
        induction_incomplete=counts["induction_incomplete"],
        induction_complete_no_date=counts["induction_complete_no_date"],
        induction_complete=counts["induction_complete"],
        certificate_expired=counts["certificate_expired"],
        certificate_expiring=counts["certificate_expiring"],
        certificate_valid=counts["certificate_valid"],
        certificate_missing=counts["certificate_missing"],
        certificate_none=counts["certificate_none"],
        lead_days=lead_days,
        certificate_type_id=certificate_type_id,
        as_of=today,
    )
    return ComplianceReportResponse(
        induction_rows=induction_rows,
        certificate_rows=certificate_rows,
        summary=summary,
    )


def _resolve_centres(allowed_centres: set[str] | None, centre_id: str | None) -> set[str] | None:
    if centre_id is not None:
        if allowed_centres is not None and centre_id not in allowed_centres:
            return set()
        return {centre_id}
    return allowed_centres


def _induction_rows(
    db: Session,
    *,
    centre_ids: set[str] | None,
    status_filter: InductionStatus | None,
    limit: int,
) -> list[ComplianceInductionRow]:
    if centre_ids is not None and len(centre_ids) == 0:
        return []
    params: dict = {"lim": limit}
    where = ["sd.status = 'Active'"]
    if centre_ids is not None:
        placeholders = ", ".join(f":c{i}" for i, _ in enumerate(centre_ids))
        where.append(f"m.centre_id IN ({placeholders})")
        for i, cid in enumerate(centre_ids):
            params[f"c{i}"] = cid
    if status_filter == "INCOMPLETE":
        where.append("sd.induction_completed = 0")
    elif status_filter == "COMPLETE_NO_DATE":
        where.extend(["sd.induction_completed = 1", "sd.induction_completed_at IS NULL"])
    elif status_filter == "COMPLETE":
        where.extend(["sd.induction_completed = 1", "sd.induction_completed_at IS NOT NULL"])
    rows = db.execute(
        text(
            "SELECT sd.id, sd.sangat_id, m.centre_id, m.first_name, m.last_name, "
            "sd.simsv1_sevadar_id, sd.card_id, "
            "sd.induction_completed, sd.induction_completed_at "
            "FROM sevadar sd "
            "JOIN sangat m ON m.id = sd.sangat_id "
            f"WHERE {' AND '.join(where)} "
            "ORDER BY m.last_name, m.first_name, sd.id "
            "LIMIT :lim"
        ),
        params,
    ).all()
    out: list[ComplianceInductionRow] = []
    for row in rows:
        completed = bool(row[7])
        completed_at = row[8]
        if isinstance(completed_at, str):
            completed_at = date.fromisoformat(completed_at[:10])
        status = induction_status(completed=completed, completed_at=completed_at)
        out.append(
            ComplianceInductionRow(
                sevadar_id=row[0],
                sangat_id=row[1],
                centre_id=row[2],
                first_name=row[3],
                last_name=row[4],
                simsv1_sevadar_id=row[5],
                card_id=row[6],
                induction_completed=completed,
                induction_completed_at=completed_at,
                status=status,
            )
        )
    return out


def _certificate_rows(
    db: Session,
    *,
    centre_ids: set[str] | None,
    certificate_type_id: str | None,
    lead_days: int,
    today: date,
    status_filter: CertExpiryStatus | None,
    limit: int,
) -> list[ComplianceCertificateRow]:
    if centre_ids is not None and len(centre_ids) == 0:
        return []
    if certificate_type_id is None:
        return []
    params: dict = {"lim": limit, "certificate_type_id": certificate_type_id}
    where = ["sd.status = 'Active'"]
    if centre_ids is not None:
        placeholders = ", ".join(f":c{i}" for i, _ in enumerate(centre_ids))
        where.append(f"m.centre_id IN ({placeholders})")
        for i, cid in enumerate(centre_ids):
            params[f"c{i}"] = cid
    _add_certificate_status_filter(where, params, status_filter, today, lead_days)

    rows = db.execute(
        text(
            "SELECT sd.id, sd.sangat_id, m.centre_id, m.first_name, m.last_name, "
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

    out: list[ComplianceCertificateRow] = []
    for row in rows:
        ct_id = row[7]
        sc_id = row[9]
        expiry = row[11]
        if isinstance(expiry, str):
            expiry = date.fromisoformat(expiry[:10])
        if ct_id is None or sc_id is None:
            status = "MISSING"
            days = None
        else:
            status, days = cert_expiry_status(expiry, today=today, lead_days=lead_days)
        out.append(
            ComplianceCertificateRow(
                sevadar_id=row[0],
                sangat_id=row[1],
                centre_id=row[2],
                first_name=row[3],
                last_name=row[4],
                simsv1_sevadar_id=row[5],
                card_id=row[6],
                certificate_type_id=ct_id,
                certificate_type_name=row[8],
                id_number=row[10],
                expiry_date=expiry,
                status=status,
                days_until_expiry=days,
            )
        )
    return out


def _add_certificate_status_filter(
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


def _summary_counts(
    db: Session,
    *,
    centre_ids: set[str] | None,
    certificate_type_id: str | None,
    lead_days: int,
    today: date,
) -> dict[str, int]:
    if centre_ids is not None and not centre_ids:
        return {
            "induction_incomplete": 0,
            "induction_complete_no_date": 0,
            "induction_complete": 0,
            "certificate_expired": 0,
            "certificate_expiring": 0,
            "certificate_valid": 0,
            "certificate_missing": 0,
            "certificate_none": 0,
        }

    centre_where = ""
    params: dict[str, object] = {"certificate_type_id": certificate_type_id}
    if centre_ids is not None:
        placeholders = ", ".join(f":summary_c{i}" for i, _ in enumerate(centre_ids))
        centre_where = f" AND m.centre_id IN ({placeholders})"
        params.update({f"summary_c{i}": cid for i, cid in enumerate(centre_ids)})

    induction = db.execute(
        text(
            "SELECT "
            "SUM(CASE WHEN sd.induction_completed = 0 THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN sd.induction_completed = 1 "
            "AND sd.induction_completed_at IS NULL THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN sd.induction_completed = 1 "
            "AND sd.induction_completed_at IS NOT NULL THEN 1 ELSE 0 END) "
            "FROM sevadar sd JOIN sangat m ON m.id = sd.sangat_id "
            "WHERE sd.status = 'Active'"
            f"{centre_where}"
        ),
        params,
    ).first()
    if induction is None:
        raise RuntimeError("Compliance induction summary query returned no row")
    if certificate_type_id is None:
        return {
            "induction_incomplete": int(induction[0] or 0),
            "induction_complete_no_date": int(induction[1] or 0),
            "induction_complete": int(induction[2] or 0),
            "certificate_missing": 0,
            "certificate_none": 0,
            "certificate_expired": 0,
            "certificate_expiring": 0,
            "certificate_valid": 0,
        }

    cert_params = dict(params)
    cert_params.update(
        {
            "summary_today": today.isoformat(),
            "summary_until": (today + timedelta(days=lead_days)).isoformat(),
        }
    )
    certificates = db.execute(
        text(
            "WITH selected AS ("
            "SELECT ct.id AS ct_id, sc.id AS sc_id, sc.expiry_date "
            "FROM sevadar sd JOIN sangat m ON m.id = sd.sangat_id "
            "LEFT JOIN certificate_type ct ON ct.id = :certificate_type_id "
            "AND ct.centre_id = m.centre_id AND ct.is_active = 1 "
            "LEFT JOIN sevadar_certificate sc ON sc.id = ("
            "SELECT sc2.id FROM sevadar_certificate sc2 "
            "WHERE sc2.sevadar_id = sd.id AND sc2.certificate_type_id = ct.id "
            "ORDER BY (sc2.expiry_date IS NULL), sc2.expiry_date DESC, sc2.created_at DESC "
            "LIMIT 1) "
            "WHERE sd.status = 'Active'"
            f"{centre_where}) "
            "SELECT "
            "SUM(CASE WHEN ct_id IS NULL OR sc_id IS NULL THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN ct_id IS NOT NULL AND sc_id IS NOT NULL "
            "AND expiry_date IS NULL THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN sc_id IS NOT NULL AND expiry_date < :summary_today THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN sc_id IS NOT NULL AND expiry_date >= :summary_today "
            "AND expiry_date <= :summary_until THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN sc_id IS NOT NULL AND expiry_date > :summary_until THEN 1 ELSE 0 END) "
            "FROM selected"
        ),
        cert_params,
    ).first()
    if induction is None or certificates is None:
        raise RuntimeError("Compliance summary query returned no row")

    return {
        "induction_incomplete": int(induction[0] or 0),
        "induction_complete_no_date": int(induction[1] or 0),
        "induction_complete": int(induction[2] or 0),
        "certificate_missing": int(certificates[0] or 0),
        "certificate_none": int(certificates[1] or 0),
        "certificate_expired": int(certificates[2] or 0),
        "certificate_expiring": int(certificates[3] or 0),
        "certificate_valid": int(certificates[4] or 0),
    }


class ComplianceExportResult(SQLModel):
    body: bytes
    filename: str
    checksum_sha256: str
    generation_id: str
    generated_at: datetime
    stream_expires_at: datetime
    classification: str = "OPERATIONAL"
    filter_scope: dict


def freeze_filter_scope(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None,
    certificate_type_id: str | None,
    lead_days: int,
    induction_status: str | None,
    certificate_status: str | None,
    as_of: date | None,
    limit: int,
) -> dict[str, object]:
    return {
        "centres": centre_scope(db, allowed_centres),
        "selected_centre": centre_name(db, centre_id),
        "certificate_type": certificate_type_name(db, certificate_type_id),
        "lead_days": lead_days,
        "induction_status": induction_status,
        "certificate_status": certificate_status,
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
    filter_scope: dict[str, object],
    reason: str,
) -> None:
    audit_service.record_audit(
        db,
        action="reports.compliance.export.denied",
        entity_type="report_export",
        entity_id=new_uuid(),
        actor_id=actor_id,
        centre_id=centre_id,
        field="export",
        old_value=filter_scope,
        new_value=reason,
    )
    db.commit()


def build_compliance_csv(
    report: ComplianceReportResponse,
    *,
    filter_text: str,
    certificate_type_name: str,
    human_references: dict[tuple[str, str], str] | None = None,
    centre_names: dict[str, str] | None = None,
) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)

    def write_row(values: list[object]) -> None:
        writer.writerow([_safe_csv_value(value) for value in values])

    write_row(
        [
            "Section",
            "Sevadar",
            "Sangat",
            "Centre",
            "First name",
            "Last name",
            "SIMS v1 Sevadar ID",
            "Card ID",
            "Status",
            "Induction completed",
            "Induction completed at",
            "Certificate type name",
            "ID number",
            "Expiry date",
            "Days until expiry",
        ]
    )
    for row in report.induction_rows:
        write_row(
            [
                "Induction",
                display_reference(
                    human_references.get(("sevadar", row.sevadar_id)) if human_references else None,
                    row.simsv1_sevadar_id,
                ),
                display_reference(
                    human_references.get(("sangat", row.sangat_id)) if human_references else None
                ),
                (centre_names or {}).get(row.centre_id, UNAVAILABLE),
                row.first_name or "",
                row.last_name or "",
                row.simsv1_sevadar_id if row.simsv1_sevadar_id is not None else "",
                row.card_id or "",
                plain_code("status", row.status),
                "Yes" if row.induction_completed else "No",
                export_date_or_blank(row.induction_completed_at),
                "",
                "",
                "",
                "",
            ]
        )
    for cert_row in report.certificate_rows:
        write_row(
            [
                "Certificate",
                display_reference(
                    human_references.get(("sevadar", cert_row.sevadar_id))
                    if human_references
                    else None,
                    cert_row.simsv1_sevadar_id,
                ),
                display_reference(
                    human_references.get(("sangat", cert_row.sangat_id))
                    if human_references
                    else None
                ),
                (centre_names or {}).get(cert_row.centre_id, UNAVAILABLE),
                cert_row.first_name or "",
                cert_row.last_name or "",
                cert_row.simsv1_sevadar_id if cert_row.simsv1_sevadar_id is not None else "",
                cert_row.card_id or "",
                plain_code("status", cert_row.status),
                "",
                "",
                cert_row.certificate_type_name or "",
                cert_row.id_number or "",
                export_date_or_blank(cert_row.expiry_date),
                cert_row.days_until_expiry if cert_row.days_until_expiry is not None else "",
            ]
        )
    write_row([])
    write_row(["Filters", filter_text])
    write_row([])
    write_row(["Summary item", "Value"])
    s = report.summary
    for key, value in (
        ("As of", export_date(s.as_of)),
        ("Certificate type", certificate_type_name),
        ("Lead days", s.lead_days),
        ("Induction incomplete", s.induction_incomplete),
        ("Induction complete, no date", s.induction_complete_no_date),
        ("Induction complete", s.induction_complete),
        ("Certificates expired", s.certificate_expired),
        ("Certificates expiring", s.certificate_expiring),
        ("Certificates valid", s.certificate_valid),
        ("Certificates missing", s.certificate_missing),
        ("Certificates with no expiry date", s.certificate_none),
    ):
        write_row([key, value])
    return buf.getvalue().encode("utf-8")


def _safe_csv_value(value: object) -> object:
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return f"'{value}"
    return value


def build_compliance_export(
    db: Session,
    *,
    actor_id: str,
    allowed_centres: set[str] | None,
    centre_id: str | None,
    certificate_type_id: str | None,
    lead_days: int,
    induction_status_filter: InductionStatus | None,
    certificate_status_filter: CertExpiryStatus | None,
    as_of: date | None = None,
    limit: int = 2000,
) -> ComplianceExportResult:
    report = build_compliance_report(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        certificate_type_id=certificate_type_id,
        lead_days=lead_days,
        induction_status_filter=induction_status_filter,
        certificate_status_filter=certificate_status_filter,
        as_of=as_of,
        limit=limit,
    )
    effective_scope_centres = allowed_centres
    effective_centre_id = centre_id
    selected_centre_id = None
    if certificate_type_id:
        certificate_type = db.get(CertificateType, certificate_type_id)
        selected_centre_id = certificate_type.centre_id if certificate_type else None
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
        induction_status=induction_status_filter,
        certificate_status=certificate_status_filter,
        as_of=report.summary.as_of,
        limit=limit,
    )
    filter_scope.update(
        {
            "induction_row_count": len(report.induction_rows),
            "induction_limit_reached": len(report.induction_rows) >= limit,
            "certificate_row_count": len(report.certificate_rows),
            "certificate_limit_reached": len(report.certificate_rows) >= limit,
        }
    )
    human_references: dict[tuple[str, str], str] = {}
    for entity_type, entity_ids in (
        (
            "sevadar",
            [row.sevadar_id for row in report.induction_rows]
            + [row.sevadar_id for row in report.certificate_rows],
        ),
        (
            "sangat",
            [row.sangat_id for row in report.induction_rows]
            + [row.sangat_id for row in report.certificate_rows],
        ),
    ):
        human_references.update(
            {
                (entity_type, entity_id): reference
                for entity_id, reference in current_human_references(
                    db, entity_type=entity_type, entity_uuids=entity_ids
                ).items()
            }
        )
    body = build_compliance_csv(
        report,
        filter_text=filter_text(db, filter_scope),
        certificate_type_name=str(filter_scope.get("certificate_type") or ""),
        human_references=human_references,
        centre_names=_centre_names(
            db,
            {row.centre_id for row in report.induction_rows + report.certificate_rows},
        ),
    )
    generation_id = new_uuid()
    generated_at = datetime.now(UTC)
    checksum = hashlib.sha256(body).hexdigest()
    audit_service.record_registered(
        db,
        action="reports.compliance.export",
        entity_type="report_export",
        entity_id=generation_id,
        actor_id=actor_id,
        centre_id=effective_centre_id,
        field="filter_scope",
        old_value=None,
        new_value=json.dumps(filter_scope, sort_keys=True),
    )
    db.commit()
    return ComplianceExportResult(
        body=body,
        filename=f"compliance-report-{report.summary.as_of.isoformat()}.csv",
        checksum_sha256=checksum,
        generation_id=generation_id,
        generated_at=generated_at,
        stream_expires_at=generated_at + timedelta(hours=1),
        filter_scope=filter_scope,
    )
