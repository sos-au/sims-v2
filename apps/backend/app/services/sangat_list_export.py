"""Spec 10 EXP-02 — Person (Sangat) changelist CSV export.

List-aligned filters on ``/sangat``; provenance CSV + TOTP via
``sangat.export`` (never implied by ``sangat.read``).
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Optional

from sqlalchemy import text
from sqlmodel import Session, select

from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE
from app.services import audit_service
from app.services.bulk_operations import compact_selection_manifest
from app.services.code_labels import classification_text, plain_code
from app.services.display_time import database_today, export_generated
from app.services.export_bounds import mark_limit_reached
from app.services.export_presentation import (
    UNAVAILABLE,
    centre_name,
    centre_scope,
)
from app.services.family_household import suburb_contains_param, suburb_contains_sql
from app.services.filter_description import filter_text
from app.services.identifiers import current_human_references, display_reference
from app.services.people_search import build_search_clauses
from app.services.pipeline import counts_as_sevadar, effective_sevadar_status_sql

CLASSIFICATION = "TRANSIENT"
STREAM_TTL = timedelta(minutes=15)
_FORMULA_PREFIX = re.compile(r"^[\s\u200b\u200c\u200d\ufeff]*[=+\-@]")
_EXCLUDED_AREA_NAMES = {"Attendance Register"}

CSV_COLUMNS = [
    "Sangat ID",
    "First Name",
    "Last Name",
    "Gender",
    "Age",
    "Mobile",
    "Email",
    "Status",
    "Centre",
    "Suburb",
    "Family ID",
    "Is Sevadar",
    "Seva Area",
    "Sevadar ID",
    "On waitlist",
]


def csv_neutralise(value: Any) -> str:
    if value is None:
        return ""
    text_value = str(value)
    if _FORMULA_PREFIX.match(text_value):
        return f"'{text_value}"
    return text_value


@dataclass(frozen=True)
class SangatExportRow:
    sangat_id: str
    first_name: str | None
    last_name: str | None
    gender: str | None
    age: int | None
    mobile: str | None
    email: str | None
    status: str
    centre_name: str
    suburb: str | None
    family_id: str | None
    is_sevadar: bool
    seva_area: str | None
    sevadar_id: str | None
    on_waitlist: bool


@dataclass(frozen=True)
class SangatExportResult:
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
    search: str | None,
    filter: str | None,
    gender: str | None,
    status: str | None,
    suburb: str | None,
    on_waitlist: bool | None,
    limit: int,
    selection: dict[str, Any] | None = None,
) -> dict[str, Any]:
    scope = {
        "centres": centre_scope(db, allowed_centres),
        "selected_centre": centre_name(db, centre_id),
        "search": search,
        "filter": filter or "all",
        "gender": gender,
        "status": status,
        "suburb": suburb,
        "on_waitlist": on_waitlist,
        "limit": limit,
    }
    if selection is not None:
        scope["selection"] = compact_selection_manifest(selection)
    return scope


def _get_exclude_et_ids(db: Session) -> set[str]:
    rows = db.execute(
        text("SELECT id FROM event_type WHERE code = :code"),
        {"code": MASTER_TOUR_EVENT_TYPE_CODE},
    ).all()
    return {r[0] for r in rows}


def _resolve_seva_area_label(
    db: Session, sevadar_id: str, exclude_et_ids: set[str]
) -> Optional[str]:
    rows = db.execute(
        text(
            "SELECT sv.seva_area_id "
            "FROM seva sv "
            "WHERE sv.sevadar_id = :sid AND sv.status = 'ACTIVE' "
            "ORDER BY sv.start_date DESC"
        ),
        {"sid": sevadar_id},
    ).all()
    for row in rows:
        area_id = row[0]
        if area_id is None:
            continue
        area_row = db.execute(
            text("SELECT name, parent_id, depth, event_type_id FROM seva_area WHERE id = :aid"),
            {"aid": area_id},
        ).first()
        if area_row is None:
            continue
        area_name, parent_id, depth, event_type_id = area_row
        if area_name in _EXCLUDED_AREA_NAMES:
            continue
        if event_type_id in exclude_et_ids:
            continue
        if depth == 2:
            parent = db.execute(
                text("SELECT name, parent_id FROM seva_area WHERE id = :pid"),
                {"pid": parent_id},
            ).first()
            if parent:
                grandparent = db.execute(
                    text("SELECT name FROM seva_area WHERE id = :gid"),
                    {"gid": parent[1]},
                ).first()
                category = grandparent[0] if grandparent else None
                return f"{category} · {parent[0]}" if category else parent[0]
        elif depth == 1:
            parent = db.execute(
                text("SELECT name FROM seva_area WHERE id = :pid"),
                {"pid": parent_id},
            ).first()
            category = parent[0] if parent else None
            return f"{category} · {area_name}" if category else area_name
        return area_name
    return None


def build_sangat_export_rows(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    search: str | None = None,
    filter: str | None = "all",
    gender: str | None = None,
    status: str | None = None,
    suburb: str | None = None,
    on_waitlist: bool | None = None,
    limit: int = 10000,
    selected_ids: list[str] | None = None,
) -> list[SangatExportRow]:
    if limit < 1 or limit > 10000:
        raise ValueError("limit must be between 1 and 10000")
    if selected_ids is not None:
        if not selected_ids or len(selected_ids) > 500:
            raise ValueError("selected_ids must contain between 1 and 500 IDs")

    exclude_et_ids = _get_exclude_et_ids(db)
    current_year = database_today(db).year

    where_parts: list[str] = []
    params: dict[str, Any] = {}

    if selected_ids is not None:
        keys = [f"selected{i}" for i in range(len(selected_ids))]
        where_parts.append("m.id IN (" + ",".join(f":{key}" for key in keys) + ")")
        params.update(dict(zip(keys, selected_ids, strict=True)))
        limit = min(limit, len(selected_ids))

    if allowed_centres is not None:
        if not allowed_centres:
            return []
        keys = [f"cid{i}" for i in range(len(allowed_centres))]
        where_parts.append("m.centre_id IN (" + ",".join(f":{k}" for k in keys) + ")")
        params.update(dict(zip(keys, sorted(allowed_centres), strict=True)))
    elif centre_id is not None:
        where_parts.append("m.centre_id = :centre_id")
        params["centre_id"] = centre_id

    if search:
        frags, sparams = build_search_clauses(search, alias="m", phone_cols=["mobile", "alt_phone"])
        where_parts.extend(frags)
        params.update(sparams)

    if gender is not None:
        where_parts.append("m.gender = :gender")
        params["gender"] = gender
    if status is not None:
        where_parts.append("m.status = :status")
        params["status"] = status
    suburb_term = suburb_contains_param(suburb)
    if suburb_term is not None:
        where_parts.append(
            "EXISTS (SELECT 1 FROM family_sangat fm "
            "JOIN family f ON f.id = fm.family_id "
            f"WHERE fm.sangat_id = m.id AND {suburb_contains_sql()})"
        )
        params["suburb"] = suburb_term
    if on_waitlist is not None:
        exists_sql = (
            "EXISTS (SELECT 1 FROM waitlist_entry we "
            "WHERE we.sangat_id = m.id AND we.deleted_at IS NULL "
            "AND we.status <> 'REMOVED')"
        )
        where_parts.append(exists_sql if on_waitlist else f"NOT {exists_sql}")

    effective_sv = effective_sevadar_status_sql("sv")
    filter_val = (filter or "all").lower()
    if filter_val == "sevadars":
        join_clause = f"JOIN sevadar sv ON sv.sangat_id = m.id AND {effective_sv}"
    elif filter_val == "non_sevadars":
        join_clause = f"LEFT JOIN sevadar sv ON sv.sangat_id = m.id AND {effective_sv}"
        where_parts.append("sv.id IS NULL")
    else:
        join_clause = "LEFT JOIN sevadar sv ON sv.sangat_id = m.id"

    where_sql = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""
    main_sql = f"""
        SELECT
            m.id,
            m.first_name,
            m.last_name,
            m.gender,
            m.mobile,
            sv.email,
            m.status,
            m.centre_id,
            sv.birth_year,
            sv.id AS sevadar_id,
            sv.simsv1_sevadar_id,
            sv.status AS sevadar_status
        FROM sangat m
        {join_clause}
        {where_sql}
        ORDER BY m.first_name, m.last_name
        LIMIT :limit
    """
    params["limit"] = limit
    sangat_rows = db.execute(text(main_sql), params).all()
    if not sangat_rows:
        return []

    sangat_ids = [r[0] for r in sangat_rows]
    placeholders = ",".join(f":s{i}" for i in range(len(sangat_ids)))
    sid_params = {f"s{i}": sid for i, sid in enumerate(sangat_ids)}

    fam_rows = db.execute(
        text(
            f"SELECT fm.sangat_id, fm.family_id, f.suburb AS f_suburb "
            f"FROM family_sangat fm "
            f"JOIN family f ON f.id = fm.family_id "
            f"WHERE fm.sangat_id IN ({placeholders})"
        ),
        sid_params,
    ).all()
    sangat_family = {r[0]: (r[1], r[2]) for r in fam_rows}
    sangat_refs = current_human_references(db, entity_type="sangat", entity_uuids=sangat_ids)
    family_refs = current_human_references(
        db,
        entity_type="family",
        entity_uuids=[family_id for family_id, _ in sangat_family.values()],
    )
    sevadar_refs = current_human_references(
        db,
        entity_type="sevadar",
        entity_uuids=[r[9] for r in sangat_rows if r[9] is not None],
    )

    wl_rows = db.execute(
        text(
            f"SELECT DISTINCT sangat_id FROM waitlist_entry "
            f"WHERE deleted_at IS NULL AND status <> 'REMOVED' "
            f"AND sangat_id IN ({placeholders})"
        ),
        sid_params,
    ).all()
    on_waitlist_ids = {r[0] for r in wl_rows}

    centre_ids = {r[7] for r in sangat_rows if r[7]}
    centres = {
        c.id: c.name for c in db.exec(select(Centre).where(Centre.id.in_(list(centre_ids)))).all()
    }

    rows: list[SangatExportRow] = []
    for row in sangat_rows:
        (
            sid,
            first_name,
            last_name,
            gender_raw,
            mobile,
            email,
            sangat_status,
            centre_id_row,
            birth_year,
            sevadar_id,
            simsv1_sevadar_id,
            sevadar_status,
        ) = row
        fam = sangat_family.get(sid)
        is_sevadar = counts_as_sevadar(sevadar_status)
        seva_area = _resolve_seva_area_label(db, sevadar_id, exclude_et_ids) if is_sevadar else None
        rows.append(
            SangatExportRow(
                sangat_id=display_reference(sangat_refs.get(sid)),
                first_name=first_name,
                last_name=last_name,
                gender=gender_raw,
                age=(current_year - birth_year) if birth_year else None,
                mobile=mobile,
                email=email,
                status=sangat_status,
                centre_name=centres.get(centre_id_row, UNAVAILABLE),
                suburb=fam[1] if fam else None,
                family_id=display_reference(family_refs.get(fam[0])) if fam else None,
                is_sevadar=is_sevadar,
                seva_area=seva_area,
                sevadar_id=(
                    display_reference(sevadar_refs.get(sevadar_id), simsv1_sevadar_id)
                    if sevadar_id
                    else None
                ),
                on_waitlist=sid in on_waitlist_ids,
            )
        )
    return rows


def render_sangat_list_csv(
    rows: list[SangatExportRow],
    *,
    generation_id: str,
    generated_label: str,
    filter_text: str,
) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["# SIMS sangat list export"])
    writer.writerow(["# Generated", generated_label])
    writer.writerow(["# Classification", classification_text(CLASSIFICATION)])
    writer.writerow(["# Filters", filter_text])
    writer.writerow([])
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        writer.writerow(
            [
                csv_neutralise(row.sangat_id),
                csv_neutralise(row.first_name),
                csv_neutralise(row.last_name),
                csv_neutralise(plain_code("gender", row.gender)),
                csv_neutralise(row.age if row.age is not None else ""),
                csv_neutralise(row.mobile),
                csv_neutralise(row.email),
                csv_neutralise(plain_code("status", row.status)),
                csv_neutralise(row.centre_name),
                csv_neutralise(row.suburb),
                csv_neutralise(row.family_id),
                "Yes" if row.is_sevadar else "No",
                csv_neutralise(row.seva_area),
                csv_neutralise(row.sevadar_id),
                "Yes" if row.on_waitlist else "No",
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
        entity_type="sangat_list_export",
        entity_id=new_uuid(),
        action="sangat.export.denied",
        actor_id=actor_id,
        centre_id=centre_id,
        field="export",
        old_value=filter_scope,
        new_value=reason,
    )
    db.commit()


def build_sangat_list_export(
    db: Session,
    *,
    actor_id: str,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    search: str | None = None,
    filter: str | None = "all",
    gender: str | None = None,
    status: str | None = None,
    suburb: str | None = None,
    on_waitlist: bool | None = None,
    limit: int = 10000,
    centre_id_for_audit: str | None = None,
    selected_ids: list[str] | None = None,
    selection_manifest: dict[str, Any] | None = None,
    commit: bool = True,
) -> SangatExportResult:
    filter_scope = freeze_filter_scope(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        search=search,
        filter=filter,
        gender=gender,
        status=status,
        suburb=suburb,
        on_waitlist=on_waitlist,
        limit=limit,
        selection=selection_manifest,
    )
    rows = build_sangat_export_rows(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        search=search,
        filter=filter,
        gender=gender,
        status=status,
        suburb=suburb,
        on_waitlist=on_waitlist,
        limit=limit,
        selected_ids=selected_ids,
    )
    mark_limit_reached(filter_scope, row_count=len(rows), limit=limit)
    generation_id = new_uuid()
    generated_at = datetime.now(UTC)
    body = render_sangat_list_csv(
        rows,
        generation_id=generation_id,
        generated_label=export_generated(db, generated_at),
        filter_text=filter_text(db, filter_scope),
    )
    checksum = hashlib.sha256(body).hexdigest()
    audit_service.record_audit(
        db,
        entity_type="sangat_list_export",
        entity_id=generation_id,
        action="sangat.export",
        actor_id=actor_id,
        centre_id=centre_id_for_audit,
        field="export",
        old_value={
            **filter_scope,
            "selection": (
                compact_selection_manifest(selection_manifest)
                if selection_manifest is not None
                else None
            ),
        },
        new_value={
            "rows": len(rows),
            "checksum_sha256": checksum,
            "classification": CLASSIFICATION,
        },
    )
    if commit:
        db.commit()
    return SangatExportResult(
        body=body,
        generation_id=generation_id,
        generated_at=generated_at,
        stream_expires_at=generated_at + STREAM_TTL,
        checksum_sha256=checksum,
        classification=CLASSIFICATION,
        filter_scope=filter_scope,
        filename="sangat_list.csv",
        row_count=len(rows),
    )
