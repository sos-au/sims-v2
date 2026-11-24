"""Spec 10 EXP-01 — Sevadar changelist CSV export.

List-aligned filters on ``/sevadars``; provenance CSV + TOTP via
``sevadar.export`` (never implied by ``sevadar.read``).
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlmodel import Session, select

from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.sangat import GenderEnum, Sangat
from app.models.seva import Seva, SevaStatus
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE, EventType, SevaArea
from app.models.sevadar import Sevadar
from app.services import audit_service
from app.services.bulk_operations import compact_selection_manifest
from app.services.code_labels import classification_text, plain_code
from app.services.display_time import database_today, export_date, export_generated
from app.services.export_bounds import mark_limit_reached
from app.services.export_presentation import UNAVAILABLE, centre_name, centre_scope, seva_area_path
from app.services.filter_description import filter_text
from app.services.identifiers import current_human_references, display_reference
from app.services.people_search import apply_search

CLASSIFICATION = "TRANSIENT"
STREAM_TTL = timedelta(minutes=15)
_FORMULA_PREFIX = re.compile(r"^[\s\u200b\u200c\u200d\ufeff]*[=+\-@]")

EXCLUDED_AREA_NAMES = {"Attendance Register"}
EXCLUDED_EVENT_TYPE_CODES = {MASTER_TOUR_EVENT_TYPE_CODE}

CSV_COLUMNS = [
    "SIMS v1 Sevadar ID",
    "Card ID",
    "First Name",
    "Last Name",
    "Gender",
    "Mobile",
    "Email",
    "Status",
    "Role",
    "Centre",
    "Category",
    "Seva Area",
    "Sub-area",
    "In seva since",
    "Initiated",
    "Sevadar ID",
]


def csv_neutralise(value: Any) -> str:
    if value is None:
        return ""
    text_value = str(value)
    if _FORMULA_PREFIX.match(text_value):
        return f"'{text_value}"
    return text_value


@dataclass(frozen=True)
class SevadarExportRow:
    simsv1_sevadar_id: int | None
    card_id: str | None
    first_name: str | None
    last_name: str | None
    gender: str | None
    mobile: str | None
    email: str | None
    status: str
    role: str | None
    centre_name: str
    category: str | None
    area: str | None
    sub_area: str | None
    in_seva_since: str | None
    initiated: bool
    sevadar_id: str


@dataclass(frozen=True)
class SevadarExportResult:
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
    gender: str | None,
    initiated: bool | None,
    seva_area_id: str | None,
    search: str | None,
    limit: int,
    min_age: int | None = None,
    max_age: int | None = None,
    selection: dict[str, Any] | None = None,
) -> dict[str, Any]:
    scope = {
        "centres": centre_scope(db, allowed_centres),
        "selected_centre": centre_name(db, centre_id),
        "category": category,
        "status": status,
        "gender": gender,
        "initiated": initiated,
        "seva_area": seva_area_path(db, seva_area_id),
        "min_age": min_age,
        "max_age": max_age,
        "search": search,
        "limit": limit,
    }
    if selection is not None:
        scope["selection"] = compact_selection_manifest(selection)
    return scope


def _resolve_area_names(
    db: Session, area_id: str | None
) -> tuple[str | None, str | None, str | None]:
    if area_id is None:
        return None, None, None
    leaf = db.get(SevaArea, area_id)
    if leaf is None:
        return None, None, None
    if leaf.depth == 2:
        area_node = db.get(SevaArea, leaf.parent_id)
        category_node = db.get(SevaArea, area_node.parent_id) if area_node else None
        return (
            category_node.name if category_node else None,
            area_node.name if area_node else None,
            leaf.name,
        )
    if leaf.depth == 1:
        parent = db.get(SevaArea, leaf.parent_id)
        return (parent.name if parent else None, leaf.name, None)
    return leaf.name, None, None


def _get_active_seva_for_sevadar(
    db: Session,
    sevadar_id: str,
    category_root_ids: set[str] | None,
    exclude_event_type_ids: set[str],
) -> tuple[str | None, str | None]:
    """Return (seva_area_id, role) for the most recent operational active seva."""
    stmt = (
        select(Seva)
        .where(Seva.sevadar_id == sevadar_id, Seva.status == SevaStatus.ACTIVE)
        .order_by(Seva.start_date.desc())
    )
    for seva in db.exec(stmt).all():
        node = db.get(SevaArea, seva.seva_area_id)
        if node is None:
            continue
        if node.name in EXCLUDED_AREA_NAMES:
            continue
        if node.event_type_id in exclude_event_type_ids:
            continue
        current = node
        while current.parent_id is not None:
            parent = db.get(SevaArea, current.parent_id)
            if parent is None:
                break
            current = parent
        root_id = current.id
        if category_root_ids is None or root_id in category_root_ids:
            role = seva.role.value if seva.role is not None else None
            return seva.seva_area_id, role
    return None, None


def build_sevadar_export_rows(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    category: str | None = None,
    status: str | None = None,
    gender: str | None = None,
    initiated: bool | None = None,
    seva_area_id: str | None = None,
    search: str | None = None,
    min_age: int | None = None,
    max_age: int | None = None,
    limit: int = 10000,
    selected_ids: list[str] | None = None,
) -> list[SevadarExportRow]:
    if limit < 1 or limit > 10000:
        raise ValueError("limit must be between 1 and 10000")
    if selected_ids is not None:
        if not selected_ids or len(selected_ids) > 500:
            raise ValueError("selected_ids must contain between 1 and 500 IDs")
    if min_age is not None and max_age is not None and min_age > max_age:
        raise ValueError("min_age must be <= max_age")
    as_of_year = database_today(db).year

    exclude_event_type_ids = {
        et.id
        for et in db.exec(
            select(EventType).where(EventType.code.in_(list(EXCLUDED_EVENT_TYPE_CODES)))
        ).all()
    }

    category_root_ids: set[str] | None = None
    category_leaf_ids: set[str] | None = None
    if category is not None:
        roots = db.exec(
            select(SevaArea.id).where(SevaArea.name == category, SevaArea.depth == 0)
        ).all()
        if not roots:
            return []
        category_root_ids = set(roots)
        area_ids = db.exec(
            select(SevaArea.id).where(SevaArea.parent_id.in_(list(category_root_ids)))
        ).all()
        leaf_ids_list = (
            db.exec(select(SevaArea.id).where(SevaArea.parent_id.in_(list(area_ids)))).all()
            if area_ids
            else []
        )
        category_leaf_ids = set(leaf_ids_list) | set(area_ids)

    stmt = select(Sevadar).join(Sangat, Sangat.id == Sevadar.sangat_id)

    if selected_ids is not None:
        stmt = stmt.where(Sevadar.id.in_(selected_ids))
        limit = min(limit, len(selected_ids))

    if allowed_centres is not None:
        if not allowed_centres:
            return []
        stmt = stmt.where(Sangat.centre_id.in_(list(allowed_centres)))
    elif centre_id is not None:
        stmt = stmt.where(Sangat.centre_id == centre_id)

    if status is not None:
        stmt = stmt.where(Sevadar.status == status)
    if gender is not None:
        stmt = stmt.where(Sangat.gender == gender)
    if initiated is not None:
        stmt = stmt.where(Sevadar.is_initiated == initiated)

    if min_age is not None or max_age is not None:
        stmt = stmt.where(Sevadar.birth_year.is_not(None))
        if min_age is not None:
            stmt = stmt.where(Sevadar.birth_year <= as_of_year - min_age)
        if max_age is not None:
            stmt = stmt.where(Sevadar.birth_year >= as_of_year - max_age)

    stmt = apply_search(
        stmt,
        search,
        phone_cols=["mobile", "alt_phone"],
        numeric_id_cols=["sevadar.simsv1_sevadar_id", "sevadar.card_id"],
    )

    if category_leaf_ids is not None:
        stmt = stmt.where(
            select(Seva.id)
            .where(Seva.sevadar_id == Sevadar.id)
            .where(Seva.status == SevaStatus.ACTIVE)
            .where(Seva.seva_area_id.in_(list(category_leaf_ids)))
            .exists()
        )
    if seva_area_id:
        stmt = stmt.where(
            select(Seva.id)
            .where(Seva.sevadar_id == Sevadar.id)
            .where(Seva.status == SevaStatus.ACTIVE)
            .where(Seva.seva_area_id == seva_area_id)
            .exists()
        )

    stmt = stmt.order_by(Sangat.first_name, Sangat.last_name).limit(limit)
    sevadars = list(db.exec(stmt).all())
    if not sevadars:
        return []
    sevadar_refs = current_human_references(
        db, entity_type="sevadar", entity_uuids=[sd.id for sd in sevadars]
    )

    sangat_ids = [sd.sangat_id for sd in sevadars]
    sevadar_emails = {sd.sangat_id: sd.email for sd in sevadars}
    placeholders = ",".join(f":s{i}" for i in range(len(sangat_ids)))
    params = {f"s{i}": sid for i, sid in enumerate(sangat_ids)}
    sangat_rows = db.execute(
        text(
            f"SELECT id, first_name, last_name, gender, centre_id, mobile "
            f"FROM sangat WHERE id IN ({placeholders})"
        ),
        params,
    ).all()
    sangat_info = {
        row[0]: {
            "first_name": row[1],
            "last_name": row[2],
            "gender": row[3],
            "centre_id": row[4],
            "mobile": row[5],
            "email": sevadar_emails.get(row[0]),
        }
        for row in sangat_rows
    }

    centre_ids = {info["centre_id"] for info in sangat_info.values() if info["centre_id"]}
    centres = {
        c.id: c.name for c in db.exec(select(Centre).where(Centre.id.in_(list(centre_ids)))).all()
    }

    rows: list[SevadarExportRow] = []
    for sd in sevadars:
        info = sangat_info.get(sd.sangat_id)
        if info is None:
            continue
        try:
            gender_val = GenderEnum(info["gender"]).value if info["gender"] else None
        except ValueError:
            gender_val = str(info["gender"]) if info["gender"] else None
        area_id, role = _get_active_seva_for_sevadar(
            db, sd.id, category_root_ids, exclude_event_type_ids
        )
        category_name, area_name, sub_area = _resolve_area_names(db, area_id)
        rows.append(
            SevadarExportRow(
                simsv1_sevadar_id=sd.simsv1_sevadar_id,
                card_id=sd.card_id,
                first_name=info["first_name"],
                last_name=info["last_name"],
                gender=gender_val,
                mobile=info["mobile"],
                email=sd.email,
                status=sd.status.value,
                role=role,
                centre_name=centres.get(info["centre_id"], UNAVAILABLE),
                category=category_name,
                area=area_name,
                sub_area=sub_area,
                in_seva_since=(
                    export_date(sd.seva_continuous_start_date)
                    if sd.seva_continuous_start_date
                    else None
                ),
                initiated=bool(sd.is_initiated),
                sevadar_id=display_reference(sevadar_refs.get(sd.id), sd.simsv1_sevadar_id),
            )
        )
    return rows


def render_sevadar_list_csv(
    rows: list[SevadarExportRow],
    *,
    generation_id: str,
    generated_label: str,
    filter_text: str,
) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["# SIMS sevadar list export"])
    writer.writerow(["# Generated", generated_label])
    writer.writerow(["# Classification", classification_text(CLASSIFICATION)])
    writer.writerow(["# Filters", filter_text])
    writer.writerow([])
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        writer.writerow(
            [
                csv_neutralise(row.simsv1_sevadar_id if row.simsv1_sevadar_id is not None else ""),
                csv_neutralise(row.card_id),
                csv_neutralise(row.first_name),
                csv_neutralise(row.last_name),
                csv_neutralise(plain_code("gender", row.gender)),
                csv_neutralise(row.mobile),
                csv_neutralise(row.email),
                csv_neutralise(plain_code("status", row.status)),
                csv_neutralise(plain_code("role", row.role)),
                csv_neutralise(row.centre_name),
                csv_neutralise(row.category),
                csv_neutralise(row.area),
                csv_neutralise(row.sub_area),
                csv_neutralise(row.in_seva_since),
                "Yes" if row.initiated else "No",
                csv_neutralise(row.sevadar_id),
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
        entity_type="sevadar_list_export",
        entity_id=new_uuid(),
        action="sevadar.export.denied",
        actor_id=actor_id,
        centre_id=centre_id,
        field="export",
        old_value=filter_scope,
        new_value=reason,
    )
    db.commit()


def build_sevadar_list_export(
    db: Session,
    *,
    actor_id: str,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    category: str | None = None,
    status: str | None = None,
    gender: str | None = None,
    initiated: bool | None = None,
    seva_area_id: str | None = None,
    search: str | None = None,
    min_age: int | None = None,
    max_age: int | None = None,
    limit: int = 10000,
    centre_id_for_audit: str | None = None,
    selected_ids: list[str] | None = None,
    selection_manifest: dict[str, Any] | None = None,
    commit: bool = True,
) -> SevadarExportResult:
    filter_scope = freeze_filter_scope(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        category=category,
        status=status,
        gender=gender,
        initiated=initiated,
        seva_area_id=seva_area_id,
        search=search,
        min_age=min_age,
        max_age=max_age,
        limit=limit,
        selection=selection_manifest,
    )
    rows = build_sevadar_export_rows(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        category=category,
        status=status,
        gender=gender,
        initiated=initiated,
        seva_area_id=seva_area_id,
        search=search,
        min_age=min_age,
        max_age=max_age,
        limit=limit,
        selected_ids=selected_ids,
    )
    mark_limit_reached(filter_scope, row_count=len(rows), limit=limit)
    generation_id = new_uuid()
    generated_at = datetime.now(UTC)
    body = render_sevadar_list_csv(
        rows,
        generation_id=generation_id,
        generated_label=export_generated(db, generated_at),
        filter_text=filter_text(db, filter_scope),
    )
    checksum = hashlib.sha256(body).hexdigest()
    audit_service.record_audit(
        db,
        entity_type="sevadar_list_export",
        entity_id=generation_id,
        action="sevadar.export",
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
    return SevadarExportResult(
        body=body,
        generation_id=generation_id,
        generated_at=generated_at,
        stream_expires_at=generated_at + STREAM_TTL,
        checksum_sha256=checksum,
        classification=CLASSIFICATION,
        filter_scope=filter_scope,
        filename="sevadar_list.csv",
        row_count=len(rows),
    )
