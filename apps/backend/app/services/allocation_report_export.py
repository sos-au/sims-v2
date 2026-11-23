"""Allocation-gap CSV export with Decision 013 provenance (Plan 25 Package 3).

TRANSIENT streamed artefact: formula-neutralised CSV, frozen filter scope,
SHA-256 over exact rendered bytes, generation audit. Never mutates demand or seva.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlmodel import Session

from app.models.base import new_uuid
from app.models.user import User
from app.services import audit_service
from app.services.allocation_report import (
    AllocationReportResponse,
    build_allocation_report,
)
from app.services.auth import get_effective_access
from app.services.code_labels import classification_text
from app.services.display_time import export_generated, file_stamp
from app.services.export_presentation import centre_name, centre_scope, event_name, seva_area_path
from app.services.filter_description import filter_text

_FORMULA_PREFIX = re.compile(r"^[\s\u200b\u200c\u200d\ufeff]*[=+\-@]")
STREAM_TTL = timedelta(hours=1)
CLASSIFICATION = "TRANSIENT"

CSV_COLUMNS = (
    "Event",
    "Centre",
    "Category",
    "Area",
    "Sub-area",
    "Required",
    "Allocated",
    "Variance",
    "Status",
    "Allocation source",
)


@dataclass(frozen=True)
class AllocationExportResult:
    body: bytes
    generation_id: str
    generated_at: datetime
    stream_expires_at: datetime
    checksum_sha256: str
    classification: str
    filter_scope: dict[str, Any]
    filename: str
    report: AllocationReportResponse


def csv_neutralise(value: object) -> str:
    """Prefix formula-like cells so spreadsheet apps treat them as text."""
    s = "" if value is None else str(value)
    if _FORMULA_PREFIX.match(s):
        return "'" + s
    return s


def freeze_filter_scope(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    event_id: str | None,
    category_id: str | None,
    area_id: str | None,
    sub_area_id: str | None,
    limit: int = 1000,
) -> dict[str, Any]:
    return {
        "centres": centre_scope(db, allowed_centres),
        "event": event_name(db, event_id),
        "category": seva_area_path(db, category_id),
        "area": seva_area_path(db, area_id),
        "sub_area": seva_area_path(db, sub_area_id),
        "limit": limit,
    }


def render_allocation_csv(
    report: AllocationReportResponse,
    *,
    centre_names: dict[str, str],
    generation_id: str,
    generated_label: str,
    filter_text: str,
) -> bytes:
    """Render exact CSV artefact bytes (UTF-8). Checksum is over these bytes."""
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["# SIMS allocation-gap report"])
    writer.writerow(["# Generated", generated_label])
    writer.writerow(["# Classification", classification_text(CLASSIFICATION)])
    writer.writerow(["# Filters", filter_text])
    writer.writerow([])
    writer.writerow(list(CSV_COLUMNS))
    for row in report.rows:
        writer.writerow(
            [
                csv_neutralise(row.event_name),
                csv_neutralise(centre_names.get(row.centre_id, "")),
                csv_neutralise(row.category_name),
                csv_neutralise(row.area_name),
                csv_neutralise(row.sub_area_name),
                row.required_count,
                row.allocated,
                row.variance,
                csv_neutralise(row.status),
                "Tour planner" if row.allocation_source == "tour_planner" else "Operational seva",
            ]
        )
    summary = report.summary
    writer.writerow(
        [
            "",
            "Total",
            "",
            "",
            "",
            summary.required_count,
            summary.allocated,
            summary.variance,
            csv_neutralise(summary.status),
            "",
        ]
    )
    return buf.getvalue().encode("utf-8")


def build_allocation_export(
    db: Session,
    *,
    actor_id: str,
    allowed_centres: set[str] | None,
    event_id: str | None = None,
    category_id: str | None = None,
    area_id: str | None = None,
    sub_area_id: str | None = None,
    limit: int = 1000,
    centre_id_for_audit: str | None = None,
) -> AllocationExportResult:
    """Build report, freeze filters, render CSV, checksum, audit success."""
    generation_id = new_uuid()
    generated_at = datetime.now(UTC)
    stream_expires_at = generated_at + STREAM_TTL
    filter_scope = freeze_filter_scope(
        db,
        allowed_centres=allowed_centres,
        event_id=event_id,
        category_id=category_id,
        area_id=area_id,
        sub_area_id=sub_area_id,
        limit=limit,
    )
    try:
        # Re-resolve the actor when generating the artifact: request scope is
        # not proof that a worker may disclose national draft counts.
        actor = db.get(User, actor_id)
        report = build_allocation_report(
            db,
            allowed_centres=allowed_centres,
            access=get_effective_access(db, actor_id) if actor and actor.is_active else None,
            report_permission="reports.allocation.export",
            event_id=event_id,
            category_id=category_id,
            area_id=area_id,
            sub_area_id=sub_area_id,
            limit=limit,
        )
        centre_names = {
            centre_id: centre_name(db, centre_id) or ""
            for centre_id in {row.centre_id for row in report.rows}
        }
        body = render_allocation_csv(
            report,
            centre_names=centre_names,
            generation_id=generation_id,
            generated_label=export_generated(db, generated_at),
            filter_text=filter_text(db, filter_scope),
        )
        checksum = hashlib.sha256(body).hexdigest()
    except Exception:
        db.rollback()
        record_export_failed(
            db,
            actor_id=actor_id,
            centre_id=centre_id_for_audit,
            filter_scope=filter_scope,
        )
        raise

    audit_centre = centre_id_for_audit
    if audit_centre is None and report.rows:
        audit_centre = report.rows[0].centre_id

    audit_service.record_registered(
        db,
        action="reports.allocation.export",
        entity_type="allocation_report_export",
        entity_id=generation_id,
        actor_id=actor_id,
        centre_id=audit_centre,
        field="checksum",
        old_value=json.dumps(filter_scope, sort_keys=True),
        new_value=checksum,
    )
    db.commit()

    stamp = file_stamp(db, generated_at)
    return AllocationExportResult(
        body=body,
        generation_id=generation_id,
        generated_at=generated_at,
        stream_expires_at=stream_expires_at,
        checksum_sha256=checksum,
        classification=CLASSIFICATION,
        filter_scope=filter_scope,
        filename=f"allocation_report_{stamp}.csv",
        report=report,
    )


def record_export_denied(
    db: Session,
    *,
    actor_id: str,
    centre_id: str | None,
    filter_scope: dict[str, Any],
    reason: str = "reports.allocation.export",
) -> str:
    """Audit denied export; leave no artefact. Returns generation_id."""
    generation_id = new_uuid()
    audit_service.record_registered(
        db,
        action="reports.allocation.export.denied",
        entity_type="allocation_report_export",
        entity_id=generation_id,
        actor_id=actor_id,
        centre_id=centre_id,
        field="permission",
        old_value=json.dumps(filter_scope, sort_keys=True),
        new_value=reason,
    )
    db.commit()
    return generation_id


def record_export_failed(
    db: Session,
    *,
    actor_id: str,
    centre_id: str | None,
    filter_scope: dict[str, Any],
) -> str:
    """Persist failed generation evidence without retaining an artefact."""
    generation_id = new_uuid()
    audit_service.record_audit(
        db,
        entity_type="allocation_report_export",
        entity_id=generation_id,
        action="reports.allocation.export.failed",
        actor_id=actor_id,
        centre_id=centre_id,
        field="generation",
        old_value=json.dumps(filter_scope, sort_keys=True),
        new_value="failed",
    )
    db.commit()
    return generation_id
