"""CSV export of a custom report's results (``reports.custom_report.export``).

The caller runs the saved query; this module renders the rows, neutralises
spreadsheet formulas, and writes the audit trail (success, denial, failure).
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlmodel import Session

from app.models.base import new_uuid
from app.services import audit_service

ENTITY_TYPE = "custom_report_export"
CLASSIFICATION = "TRANSIENT"
STREAM_TTL = timedelta(hours=1)
_FORMULA_PREFIX = re.compile(r"^[\s​‌‍﻿]*[=+\-@]")


@dataclass(frozen=True)
class CustomReportExportResult:
    body: bytes
    generation_id: str
    generated_at: datetime
    stream_expires_at: datetime
    checksum_sha256: str
    classification: str
    filter_scope: dict[str, Any]
    filename: str


def csv_neutralise(value: object) -> str:
    s = "" if value is None else str(value)
    return "'" + s if _FORMULA_PREFIX.match(s) else s


def _filename(name: str, generated_at: datetime) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "report"
    return f"custom-report-{slug}-{generated_at:%Y%m%d}.csv"


def record_export_denied(db: Session, *, actor_id: str, query_id: str, reason: str) -> None:
    audit_service.record_audit(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=new_uuid(),
        action="reports.custom_report.export.denied",
        actor_id=actor_id,
        centre_id=None,
        field="export",
        old_value={"saved_query_id": query_id},
        new_value=reason,
    )
    db.commit()


def record_export_failed(db: Session, *, actor_id: str, query_id: str) -> None:
    audit_service.record_audit(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=new_uuid(),
        action="reports.custom_report.export.failed",
        actor_id=actor_id,
        centre_id=None,
        field="generation",
        old_value={"saved_query_id": query_id},
        new_value="failed",
    )
    db.commit()


def build_custom_report_export(
    db: Session,
    *,
    actor_id: str,
    query_id: str,
    name: str,
    columns: Sequence[str],
    rows: Sequence[Sequence[object]],
    truncated: bool,
) -> CustomReportExportResult:
    generation_id = new_uuid()
    generated_at = datetime.now(UTC)
    stream_expires_at = generated_at + STREAM_TTL
    filter_scope: dict[str, Any] = {
        "saved_query_id": query_id,
        "report_name": name,
        "generated_at": generated_at.isoformat(),
        "stream_expires_at": stream_expires_at.isoformat(),
        "truncated": truncated,
    }
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([csv_neutralise(column) for column in columns])
    for row in rows:
        writer.writerow([csv_neutralise(cell) for cell in row])
    body = buf.getvalue().encode("utf-8")
    checksum = hashlib.sha256(body).hexdigest()

    audit_service.record_audit(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=generation_id,
        action="reports.custom_report.export",
        actor_id=actor_id,
        centre_id=None,
        field="export",
        old_value=filter_scope,
        new_value={
            "rows": len(rows),
            "truncated": truncated,
            "checksum_sha256": checksum,
            "classification": CLASSIFICATION,
        },
    )
    db.commit()
    return CustomReportExportResult(
        body=body,
        generation_id=generation_id,
        generated_at=generated_at,
        stream_expires_at=stream_expires_at,
        checksum_sha256=checksum,
        classification=CLASSIFICATION,
        filter_scope=filter_scope,
        filename=_filename(name, generated_at),
    )
