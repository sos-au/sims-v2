"""Induction Compliance Report read model (Spec 10).

Standalone report — one row per active sevadar with their induction status.
Deliberately independent of the Certificate Compliance Report: separate
service module, separate route, separate permissions, separate CSV export.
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
from app.services import audit_service
from app.services.code_labels import plain_code
from app.services.display_time import database_today, export_date_or_blank
from app.services.export_bounds import mark_limit_reached
from app.services.export_presentation import UNAVAILABLE, centre_name, centre_scope
from app.services.identifiers import current_human_references, display_reference

STREAM_TTL = timedelta(hours=1)
CLASSIFICATION = "OPERATIONAL"

InductionStatus = Literal["COMPLETE", "COMPLETE_NO_DATE", "INCOMPLETE"]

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
    "Induction completed",
    "Induction completed at",
)


class InductionReportRow(SQLModel):
    sevadar_id: str
    sangat_id: str
    centre_id: str
    first_name: str | None = None
    last_name: str | None = None
    phone: str | None = None
    simsv1_sevadar_id: int | None = None
    card_id: str | None = None
    induction_completed: bool
    induction_completed_at: date | None = None
    status: InductionStatus


class InductionReportSummary(SQLModel):
    row_count: int
    incomplete: int
    complete_no_date: int
    complete: int
    centre_id: str | None = None
    induction_status: str | None = None
    as_of: date


class InductionReportResponse(SQLModel):
    rows: list[InductionReportRow]
    summary: InductionReportSummary


@dataclass(frozen=True)
class InductionExportResult:
    body: bytes
    generation_id: str
    generated_at: datetime
    stream_expires_at: datetime
    checksum_sha256: str
    classification: str
    filter_scope: dict[str, Any]
    filename: str
    report: InductionReportResponse


def induction_status(*, completed: bool, completed_at: date | None) -> InductionStatus:
    if not completed:
        return "INCOMPLETE"
    if completed_at is None:
        return "COMPLETE_NO_DATE"
    return "COMPLETE"


def _resolve_centres(allowed_centres: set[str] | None, centre_id: str | None) -> set[str] | None:
    if centre_id is not None:
        if allowed_centres is not None and centre_id not in allowed_centres:
            return set()
        return {centre_id}
    return allowed_centres


def build_induction_report(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    induction_status_filter: InductionStatus | None = None,
    as_of: date | None = None,
    limit: int = 2000,
) -> InductionReportResponse:
    if limit < 1 or limit > 10000:
        raise ValueError("limit must be between 1 and 10000")
    today = as_of or (centre_today(db, centre_id) if centre_id else database_today(db))
    centre_ids = _resolve_centres(allowed_centres, centre_id)

    rows: list[InductionReportRow] = []
    if centre_ids is None or len(centre_ids) > 0:
        params: dict[str, object] = {"lim": limit}
        where = ["sd.status = 'Active'"]
        if centre_ids is not None:
            placeholders = ", ".join(f":c{i}" for i, _ in enumerate(centre_ids))
            where.append(f"m.centre_id IN ({placeholders})")
            for i, cid in enumerate(centre_ids):
                params[f"c{i}"] = cid
        if induction_status_filter == "INCOMPLETE":
            where.append("sd.induction_completed = 0")
        elif induction_status_filter == "COMPLETE_NO_DATE":
            where.extend(["sd.induction_completed = 1", "sd.induction_completed_at IS NULL"])
        elif induction_status_filter == "COMPLETE":
            where.extend(["sd.induction_completed = 1", "sd.induction_completed_at IS NOT NULL"])
        raw_rows = db.execute(
            text(
                "SELECT sd.id, sd.sangat_id, m.centre_id, m.first_name, m.last_name, "
                "m.mobile, "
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
        for row in raw_rows:
            completed = bool(row[8])
            completed_at = row[9]
            if isinstance(completed_at, str):
                completed_at = date.fromisoformat(completed_at[:10])
            rows.append(
                InductionReportRow(
                    sevadar_id=row[0],
                    sangat_id=row[1],
                    centre_id=row[2],
                    first_name=row[3],
                    last_name=row[4],
                    phone=row[5],
                    simsv1_sevadar_id=row[6],
                    card_id=row[7],
                    induction_completed=completed,
                    induction_completed_at=completed_at,
                    status=induction_status(completed=completed, completed_at=completed_at),
                )
            )

    incomplete = sum(1 for r in rows if r.status == "INCOMPLETE")
    complete_no_date = sum(1 for r in rows if r.status == "COMPLETE_NO_DATE")
    complete = sum(1 for r in rows if r.status == "COMPLETE")
    return InductionReportResponse(
        rows=rows,
        summary=InductionReportSummary(
            row_count=len(rows),
            incomplete=incomplete,
            complete_no_date=complete_no_date,
            complete=complete,
            centre_id=centre_id,
            induction_status=induction_status_filter,
            as_of=today,
        ),
    )


def freeze_filter_scope(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None,
    induction_status_filter: str | None,
    as_of: date | None = None,
    limit: int,
) -> dict[str, Any]:
    return {
        "centres": centre_scope(db, allowed_centres),
        "selected_centre": centre_name(db, centre_id),
        "induction_status": induction_status_filter,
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
        entity_type="induction_report_export",
        entity_id=new_uuid(),
        action="reports.induction.export.denied",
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


def render_induction_report_csv(
    report: InductionReportResponse,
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
                "Yes" if row.induction_completed else "No",
                export_date_or_blank(row.induction_completed_at),
            ]
        )
    return buf.getvalue().encode("utf-8")


def build_induction_export(
    db: Session,
    *,
    actor_id: str,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    induction_status_filter: InductionStatus | None = None,
    as_of: date | None = None,
    limit: int = 2000,
    centre_id_for_audit: str | None = None,
) -> InductionExportResult:
    generation_id = new_uuid()
    generated_at = datetime.now(UTC)
    stream_expires_at = generated_at + STREAM_TTL
    report = build_induction_report(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        induction_status_filter=induction_status_filter,
        as_of=as_of,
        limit=limit,
    )
    filter_scope = freeze_filter_scope(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        induction_status_filter=induction_status_filter,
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

    body = render_induction_report_csv(
        report,
        human_references=human_references,
        centre_names=_centre_names(db, {row.centre_id for row in report.rows}),
    )
    checksum = hashlib.sha256(body).hexdigest()
    filename = f"induction-compliance-report-{report.summary.as_of.isoformat()}.csv"

    audit_service.record_audit(
        db,
        entity_type="induction_report_export",
        entity_id=generation_id,
        action="reports.induction.export",
        actor_id=actor_id,
        centre_id=centre_id_for_audit,
        field="export",
        old_value=filter_scope,
        new_value={
            "rows": len(report.rows),
            "checksum_sha256": checksum,
            "classification": CLASSIFICATION,
        },
    )
    db.commit()

    return InductionExportResult(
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
