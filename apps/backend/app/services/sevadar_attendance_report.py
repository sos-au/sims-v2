"""Sevadar Attendance Report read model (Spec 10 RPT-01 / v1 Attendance Report).

One row per sevadar with distinct business-day attendance counts in scope.
CSV columns match v1 ``sevadar_attendance_report.csv``.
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
from sqlmodel import Session, SQLModel

from app.core.sql import concat_expr, iso_weekday_expr, quarter_expr
from app.core.time import centre_today
from app.models.base import new_uuid
from app.services import audit_service
from app.services.attendance_filters import (
    EVENT_TYPE_CLAUSE,
    SEVA_AREA_CLAUSE,
    category_clause,
)
from app.services.code_labels import classification_text, plain_code
from app.services.display_time import database_today, export_generated
from app.services.export_bounds import mark_limit_reached
from app.services.export_presentation import centre_name, centre_scope, seva_area_path
from app.services.filter_description import filter_text
from app.services.people_search import build_search_clauses

_FORMULA_PREFIX = re.compile(r"^[\s\u200b\u200c\u200d\ufeff]*[=+\-@]")
STREAM_TTL = timedelta(hours=1)
CLASSIFICATION = "TRANSIENT"

CSV_COLUMNS = (
    "Sevadar name",
    "Phone",
    "Email",
    "Emergency contact",
    "Suburb",
    "Post code",
    "Age",
    "Gender",
    "Attendance count",
    "Status",
    "SIMS v1 Sevadar ID",
    "Card ID",
    "Seva areas",
    "Seva sub areas",
)


class SevadarAttendanceReportRow(SQLModel):
    sevadar_id: str
    sangat_id: str
    centre_id: str
    sevadar_name: str
    phone: str | None = None
    email: str | None = None
    emergency_contact: str | None = None
    suburb: str | None = None
    postcode: str | None = None
    age: int | None = None
    gender: str | None = None
    attendance_count: int
    last_attended: date | None = None
    status: str
    simsv1_sevadar_id: int | None = None
    card_id: str | None = None
    seva_areas: str
    seva_sub_areas: str


class SevadarAttendanceReportSummary(SQLModel):
    sevadar_count: int
    total_attendance_days: int
    limit_reached: bool = False
    date_from: date | None = None
    date_to: date | None = None
    year: int | None = None
    quarter: list[int] | None = None
    weekday: list[int] | None = None
    weekend: bool | None = None
    event_type_id: str | None = None
    category: str | None = None
    seva_area_id: str | None = None


class SevadarAttendanceReportResponse(SQLModel):
    rows: list[SevadarAttendanceReportRow]
    summary: SevadarAttendanceReportSummary


@dataclass(frozen=True)
class SevadarAttendanceExportResult:
    body: bytes
    generation_id: str
    generated_at: datetime
    stream_expires_at: datetime
    checksum_sha256: str
    classification: str
    filter_scope: dict[str, Any]
    filename: str
    report: SevadarAttendanceReportResponse


def csv_neutralise(value: object) -> str:
    s = "" if value is None else str(value)
    if _FORMULA_PREFIX.match(s):
        return "'" + s
    return s


def resolve_date_bounds(
    *,
    date_from: date | None,
    date_to: date | None,
    year: int | None,
) -> tuple[date | None, date | None]:
    """Intersect explicit dates with an optional year window.

    Quarters are not a window: several may be chosen, with or without a year,
    so they filter by the quarter of each business day instead.
    """
    window_from: date | None = None
    window_to: date | None = None
    if year is not None:
        window_from = date(year, 1, 1)
        window_to = date(year, 12, 31)

    start = date_from
    end = date_to
    if window_from is not None:
        start = window_from if start is None else max(start, window_from)
    if window_to is not None:
        end = window_to if end is None else min(end, window_to)
    if start is not None and end is not None and start > end:
        raise ValueError("date_from must be on or before date_to")
    return start, end


def freeze_filter_scope(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    date_from: date | None,
    date_to: date | None,
    year: int | None,
    quarter: list[int] | None,
    weekday: list[int] | None,
    weekend: bool | None,
    seva_area_id: str | None,
    event_type_id: str | None = None,
    category: str | None = None,
    search: str | None = None,
    limit: int,
    centre_id: str | None = None,
) -> dict[str, Any]:
    return {
        "centres": centre_scope(db, allowed_centres),
        "selected_centre": centre_name(db, centre_id),
        "search": search,
        "date_from": date_from.isoformat() if date_from else None,
        "date_to": date_to.isoformat() if date_to else None,
        "year": year,
        "quarter": quarter or None,
        "weekday": weekday or None,
        "weekend": weekend,
        "event_type_id": event_type_id,
        "category": category,
        "seva_area": seva_area_path(db, seva_area_id),
        "limit": limit,
    }


def build_sevadar_attendance_report(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    search: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    year: int | None = None,
    quarter: list[int] | None = None,
    weekday: list[int] | None = None,
    weekend: bool | None = None,
    event_type_id: str | None = None,
    category: str | None = None,
    seva_area_id: str | None = None,
    limit: int = 2000,
) -> SevadarAttendanceReportResponse:
    quarters = sorted(set(quarter or []))
    weekdays = sorted(set(weekday or []))
    if any(q < 1 or q > 4 for q in quarters):
        raise ValueError("quarter must be 1–4")
    if any(d < 1 or d > 7 for d in weekdays):
        raise ValueError("weekday must be ISO 1 (Monday) through 7 (Sunday)")
    if weekend is True and weekdays:
        raise ValueError("weekday and weekend filters are mutually exclusive")

    start, end = resolve_date_bounds(date_from=date_from, date_to=date_to, year=year)
    summary_filters = {
        "date_from": start,
        "date_to": end,
        "year": year,
        "quarter": quarters or None,
        "weekday": weekdays or None,
        "weekend": weekend,
        "event_type_id": event_type_id,
        "category": category,
        "seva_area_id": seva_area_id,
    }

    where = [
        "att.deleted_at IS NULL",
        "att.business_day IS NOT NULL",
    ]
    params: dict[str, Any] = {"lim": limit}
    search_clauses, search_params = build_search_clauses(
        search,
        alias="m",
        phone_cols=["mobile", "alt_phone"],
        prefix="att_search",
    )
    where.extend(search_clauses)
    params.update(search_params)

    if allowed_centres is not None:
        if not allowed_centres:
            return SevadarAttendanceReportResponse(
                rows=[],
                summary=SevadarAttendanceReportSummary(
                    sevadar_count=0,
                    total_attendance_days=0,
                    limit_reached=False,
                    **summary_filters,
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

    if start is not None:
        where.append("att.business_day >= :date_from")
        params["date_from"] = start.isoformat()
    if end is not None:
        where.append("att.business_day <= :date_to")
        params["date_to"] = end.isoformat()

    if seva_area_id is not None:
        where.append(SEVA_AREA_CLAUSE)
        params["area"] = seva_area_id
    if event_type_id is not None:
        where.append(EVENT_TYPE_CLAUSE)
        params["event_type_id"] = event_type_id
    if category is not None:
        where.append(category_clause(with_event_type=event_type_id is not None))
        params["cat"] = category

    # Values are validated integers, so they are inlined rather than bound.
    if quarters:
        quarter_sql = quarter_expr("att.business_day", db)
        where.append(f"{quarter_sql} IN ({', '.join(str(q) for q in quarters)})")
    iso_wd = iso_weekday_expr("att.business_day", db)
    if weekdays:
        where.append(f"{iso_wd} IN ({', '.join(str(d) for d in weekdays)})")
    if weekend is True:
        where.append(f"{iso_wd} IN (6, 7)")

    wsql = " AND ".join(where)
    full_name_sql = concat_expr(
        ("COALESCE(m.first_name, '')", "' '", "COALESCE(m.last_name, '')"), db
    )
    emergency_name_sql = concat_expr(("ec.name", "': '", "ec.phone"), db)
    # Distinct business days per sevadar, then enrich profile fields.
    sql = f"""
        WITH day_counts AS (
            SELECT
                att.sevadar_id AS sid,
                COUNT(DISTINCT att.business_day) AS attendance_count,
                MAX(att.business_day) AS last_attended
            FROM sevadar_attendance att
            JOIN sevadar sv ON sv.id = att.sevadar_id
            JOIN sangat m ON m.id = sv.sangat_id
            WHERE {wsql}
            GROUP BY att.sevadar_id
        )
        SELECT
            dc.sid AS sevadar_id,
            m.id AS sangat_id,
            m.centre_id AS centre_id,
            {full_name_sql} AS sevadar_name,
            m.mobile AS phone,
            sv.email AS email,
            CASE
                WHEN ec.name IS NOT NULL AND ec.phone IS NOT NULL
                    THEN {emergency_name_sql}
                WHEN ec.name IS NOT NULL THEN ec.name
                ELSE NULL
            END AS emergency_contact,
            addr.suburb AS suburb,
            addr.postcode AS postcode,
            CASE
                WHEN sv.birth_year IS NOT NULL
                    THEN :as_of_year - sv.birth_year
                ELSE NULL
            END AS age,
            m.gender AS gender,
            dc.attendance_count AS attendance_count,
            dc.last_attended AS last_attended,
            sv.status AS status,
            sv.simsv1_sevadar_id AS simsv1_sevadar_id,
            sv.card_id AS card_id
        FROM day_counts dc
        JOIN sevadar sv ON sv.id = dc.sid
        JOIN sangat m ON m.id = sv.sangat_id
        LEFT JOIN emergency_contact ec
            ON ec.sevadar_id = sv.id AND ec.is_primary = 1
        LEFT JOIN sangat_address addr
            ON addr.sangat_id = m.id AND addr.is_primary = 1
        ORDER BY sevadar_name
        LIMIT :lim
    """
    params["as_of_year"] = (
        centre_today(db, centre_id).year if centre_id else database_today(db).year
    )
    rows_raw = db.execute(text(sql), params).all()

    sevadar_ids = [r.sevadar_id for r in rows_raw]
    areas_by_sev = _active_seva_area_labels(db, sevadar_ids)

    rows: list[SevadarAttendanceReportRow] = []
    total_days = 0
    for r in rows_raw:
        area_labels, sub_labels = areas_by_sev.get(r.sevadar_id, ([], []))
        count = int(r.attendance_count)
        total_days += count
        rows.append(
            SevadarAttendanceReportRow(
                sevadar_id=r.sevadar_id,
                sangat_id=r.sangat_id,
                centre_id=r.centre_id,
                sevadar_name=(r.sevadar_name or "").strip() or "—",
                phone=r.phone,
                email=r.email,
                emergency_contact=r.emergency_contact,
                suburb=r.suburb,
                postcode=r.postcode,
                age=int(r.age) if r.age is not None else None,
                gender=str(r.gender) if r.gender is not None else None,
                attendance_count=count,
                last_attended=r.last_attended,
                status=str(r.status) if r.status is not None else "",
                simsv1_sevadar_id=r.simsv1_sevadar_id,
                card_id=r.card_id,
                seva_areas="; ".join(area_labels),
                seva_sub_areas="; ".join(sub_labels),
            )
        )

    return SevadarAttendanceReportResponse(
        rows=rows,
        summary=SevadarAttendanceReportSummary(
            sevadar_count=len(rows),
            total_attendance_days=total_days,
            limit_reached=len(rows) >= limit,
            **summary_filters,
        ),
    )


def _active_seva_area_labels(
    db: Session, sevadar_ids: list[str]
) -> dict[str, tuple[list[str], list[str]]]:
    if not sevadar_ids:
        return {}
    placeholders = []
    params: dict[str, Any] = {}
    for i, sid in enumerate(sevadar_ids):
        key = f"s{i}"
        placeholders.append(f":{key}")
        params[key] = sid
    sql = f"""
        SELECT
            s.sevadar_id AS sevadar_id,
            leaf.name AS leaf_name,
            leaf.depth AS leaf_depth,
            parent.name AS parent_name,
            parent.depth AS parent_depth,
            grand.name AS grand_name,
            grand.depth AS grand_depth,
            s.status AS seva_status
        FROM seva s
        JOIN seva_area leaf ON leaf.id = s.seva_area_id
        LEFT JOIN seva_area parent ON parent.id = leaf.parent_id
        LEFT JOIN seva_area grand ON grand.id = parent.parent_id
        WHERE s.deleted_at IS NULL
          AND s.sevadar_id IN ({", ".join(placeholders)})
        ORDER BY leaf.name
    """
    out: dict[str, tuple[list[str], list[str]]] = {sid: ([], []) for sid in sevadar_ids}
    for r in db.execute(text(sql), params).all():
        areas, subs = out[r.sevadar_id]
        inactive = str(r.seva_status) != "ACTIVE"
        # Resolve area (depth 1) and sub-area (depth 2)
        area_name = None
        sub_name = None
        if r.leaf_depth == 2:
            sub_name = r.leaf_name
            area_name = r.parent_name
        elif r.leaf_depth == 1:
            area_name = r.leaf_name
        elif r.leaf_depth == 0:
            area_name = r.leaf_name
        if area_name:
            label = f"NOT-ACTIVE:({area_name})" if inactive else area_name
            if label not in areas:
                areas.append(label)
        if sub_name:
            label = f"NOT-ACTIVE:({sub_name})" if inactive else sub_name
            if label not in subs:
                subs.append(label)
    return out


def render_attendance_report_csv(
    report: SevadarAttendanceReportResponse,
    *,
    generation_id: str,
    generated_label: str,
    filter_text: str,
) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["# SIMS sevadar attendance report"])
    writer.writerow(["# Generated", generated_label])
    writer.writerow(["# Classification", classification_text(CLASSIFICATION)])
    writer.writerow(["# Filters", filter_text])
    writer.writerow([])
    writer.writerow(list(CSV_COLUMNS))
    for row in report.rows:
        writer.writerow(
            [
                csv_neutralise(row.sevadar_name),
                csv_neutralise(row.phone),
                csv_neutralise(row.email),
                csv_neutralise(row.emergency_contact),
                csv_neutralise(row.suburb),
                csv_neutralise(row.postcode),
                row.age if row.age is not None else "",
                csv_neutralise(plain_code("gender", row.gender)),
                row.attendance_count,
                csv_neutralise(plain_code("status", row.status)),
                csv_neutralise(row.simsv1_sevadar_id),
                csv_neutralise(row.card_id),
                csv_neutralise(row.seva_areas),
                csv_neutralise(row.seva_sub_areas),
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
        entity_type="sevadar_attendance_report_export",
        entity_id=new_uuid(),
        action="reports.attendance.export.denied",
        actor_id=actor_id,
        centre_id=centre_id,
        field="export",
        old_value=filter_scope,
        new_value=reason,
    )
    db.commit()


def build_sevadar_attendance_export(
    db: Session,
    *,
    actor_id: str,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    search: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    year: int | None = None,
    quarter: list[int] | None = None,
    weekday: list[int] | None = None,
    weekend: bool | None = None,
    event_type_id: str | None = None,
    category: str | None = None,
    seva_area_id: str | None = None,
    limit: int = 2000,
    centre_id_for_audit: str | None = None,
) -> SevadarAttendanceExportResult:
    start, end = resolve_date_bounds(date_from=date_from, date_to=date_to, year=year)
    filter_scope = freeze_filter_scope(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        date_from=start,
        date_to=end,
        year=year,
        quarter=quarter,
        weekday=weekday,
        weekend=weekend,
        event_type_id=event_type_id,
        category=category,
        search=search,
        seva_area_id=seva_area_id,
        limit=limit,
    )
    report = build_sevadar_attendance_report(
        db,
        allowed_centres=allowed_centres,
        search=search,
        centre_id=centre_id,
        date_from=date_from,
        date_to=date_to,
        year=year,
        quarter=quarter,
        weekday=weekday,
        weekend=weekend,
        event_type_id=event_type_id,
        category=category,
        seva_area_id=seva_area_id,
        limit=limit,
    )
    mark_limit_reached(filter_scope, row_count=len(report.rows), limit=limit)
    generation_id = new_uuid()
    generated_at = datetime.now(UTC)
    body = render_attendance_report_csv(
        report,
        generation_id=generation_id,
        generated_label=export_generated(db, generated_at),
        filter_text=filter_text(db, filter_scope),
    )
    checksum = hashlib.sha256(body).hexdigest()
    stream_expires_at = generated_at + STREAM_TTL
    fname_from = start.isoformat() if start else "all"
    fname_to = end.isoformat() if end else "all"
    filename = f"sevadar_attendance_report_{fname_from}_{fname_to}.csv"

    audit_service.record_audit(
        db,
        entity_type="sevadar_attendance_report_export",
        entity_id=generation_id,
        action="reports.attendance.export",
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

    return SevadarAttendanceExportResult(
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
