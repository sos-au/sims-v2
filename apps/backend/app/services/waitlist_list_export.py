"""Spec 10 EXP-04 — Waitlist changelist CSV export.

List-aligned filters on ``/waitlist``; provenance CSV + TOTP via
``waitlist.export`` (never implied by ``waitlist.read``).
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from bisect import bisect_right
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import extract, text
from sqlmodel import Session, select

from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.rotation import RotationCycle, RotationProposal
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar
from app.models.waitlist import WaitlistEntry, WaitlistStatus
from app.services import audit_service
from app.services.code_labels import classification_text, plain_code
from app.services.display_time import export_date, export_generated
from app.services.export_bounds import mark_limit_reached
from app.services.export_presentation import (
    UNAVAILABLE,
    centre_name,
    centre_scope,
    user_name,
    waitlist_type_name,
)
from app.services.filter_description import filter_text
from app.services.identifiers import current_human_references, display_reference
from app.services.people_search import apply_search

CLASSIFICATION = "TRANSIENT"
STREAM_TTL = timedelta(minutes=15)
_FORMULA_PREFIX = re.compile(r"^[\s\u200b\u200c\u200d\ufeff]*[=+\-@]")

CSV_COLUMNS = [
    "Queue #",
    "Sangat ID",
    "First Name",
    "Last Name",
    "Gender",
    "Birth Year",
    "Suburb",
    "Centre",
    "Status",
    "Wednesday Available",
    "Available Now",
    "Transport",
    "Caller",
    "Contact Tries",
    "Added",
    "Rotation Cycle",
    "Notes",
]


def csv_neutralise(value: Any) -> str:
    if value is None:
        return ""
    text_value = str(value)
    if _FORMULA_PREFIX.match(text_value):
        return f"'{text_value}"
    return text_value


def _yes_no(value: bool | None) -> str:
    if value is None:
        return ""
    return "Yes" if value else "No"


@dataclass(frozen=True)
class WaitlistExportRow:
    queue_no: int
    sangat_id: str
    first_name: str | None
    last_name: str | None
    gender: str | None
    birth_year: int | None
    suburb: str | None
    centre_name: str
    status: str
    wednesday_available: bool | None
    is_available: bool | None
    transport: str | None
    caller: str | None
    contact_tries: int
    added: str
    rotation_cycle: str | None
    notes: str | None


@dataclass(frozen=True)
class WaitlistExportResult:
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
    waitlist_type_id: str | None,
    status: str | None,
    wednesday_available: bool | None,
    is_available: bool | None,
    transport_mode: str | None,
    assigned_caller_id: str | None,
    search: str | None,
    year: int | None,
    birth_year: int | None,
    limit: int,
) -> dict[str, Any]:
    return {
        "centres": centre_scope(db, allowed_centres),
        "selected_centre": centre_name(db, centre_id),
        "waitlist_type": waitlist_type_name(db, waitlist_type_id),
        "status": status,
        "wednesday_available": wednesday_available,
        "is_available": is_available,
        "transport_mode": transport_mode,
        "assigned_caller": user_name(db, assigned_caller_id),
        "search": search,
        "year": year,
        "birth_year": birth_year,
        "limit": limit,
    }


def _allocation_lookup(db: Session, entry_ids: list[str]) -> dict[str, str]:
    if not entry_ids:
        return {}
    rows = db.exec(
        select(RotationProposal, RotationCycle)
        .join(RotationCycle, RotationCycle.id == RotationProposal.rotation_cycle_id)
        .where(RotationProposal.waitlist_entry_id.in_(entry_ids))
        .order_by(RotationProposal.created_at.desc())
    ).all()
    lookup: dict[str, str] = {}
    for proposal, cycle in rows:
        wid = proposal.waitlist_entry_id
        if wid is None or wid in lookup:
            continue
        lookup[wid] = cycle.name
    return lookup


def build_waitlist_export_rows(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    waitlist_type_id: str | None = None,
    status: str | None = None,
    wednesday_available: bool | None = None,
    is_available: bool | None = None,
    transport_mode: str | None = None,
    assigned_caller_id: str | None = None,
    search: str | None = None,
    year: int | None = None,
    birth_year: int | None = None,
    limit: int = 10000,
) -> list[WaitlistExportRow]:
    if limit < 1 or limit > 10000:
        raise ValueError("limit must be between 1 and 10000")

    stmt = (
        select(WaitlistEntry)
        .join(Sangat, Sangat.id == WaitlistEntry.sangat_id)
        .where(
            WaitlistEntry.deleted_at.is_(None),
            Sangat.centre_id == WaitlistEntry.centre_id,
        )
    )
    if allowed_centres is not None:
        if not allowed_centres:
            return []
        stmt = stmt.where(WaitlistEntry.centre_id.in_(list(allowed_centres)))
    elif centre_id is not None:
        stmt = stmt.where(WaitlistEntry.centre_id == centre_id)

    if waitlist_type_id is not None:
        stmt = stmt.where(WaitlistEntry.waitlist_type_id == waitlist_type_id)
    if status is not None:
        stmt = stmt.where(WaitlistEntry.status == status)
    else:
        stmt = stmt.where(WaitlistEntry.status != WaitlistStatus.REMOVED)
    if wednesday_available is not None:
        stmt = stmt.where(WaitlistEntry.wednesday_available == wednesday_available)
    if is_available is not None:
        stmt = stmt.where(WaitlistEntry.is_available == is_available)
    if transport_mode is not None:
        stmt = stmt.where(WaitlistEntry.transport_mode == transport_mode)
    if assigned_caller_id is not None:
        stmt = stmt.where(WaitlistEntry.assigned_caller_id == assigned_caller_id)
    if year is not None:
        stmt = stmt.where(extract("year", WaitlistEntry.original_waitlisted_at) == year)
    if birth_year is not None:
        stmt = stmt.where(
            WaitlistEntry.sangat_id.in_(
                select(Sevadar.sangat_id).where(Sevadar.birth_year == birth_year)
            )
        )
    if search:
        stmt = apply_search(stmt, search, phone_cols=["mobile", "alt_phone"])

    stmt = stmt.order_by(WaitlistEntry.position).limit(limit)
    entries = list(db.exec(stmt).all())
    if not entries:
        return []

    entry_sangat_ids = [e.sangat_id for e in entries]
    sangat_refs = current_human_references(db, entity_type="sangat", entity_uuids=entry_sangat_ids)
    placeholders = ",".join(f":s{i}" for i in range(len(entry_sangat_ids)))
    sid_params = {f"s{i}": sid for i, sid in enumerate(entry_sangat_ids)}
    mrows = db.execute(
        text(
            f"SELECT s.id, s.first_name, s.last_name, s.gender, sv.birth_year "
            f"FROM sangat s LEFT JOIN sevadar sv ON sv.sangat_id = s.id "
            f"WHERE s.id IN ({placeholders})"
        ),
        sid_params,
    ).all()
    sangat_lookup = {r[0]: (r[1], r[2], r[3], r[4]) for r in mrows}
    srows = db.execute(
        text(
            f"SELECT fm.sangat_id, f.suburb FROM family_sangat fm "
            f"JOIN family f ON f.id = fm.family_id "
            f"WHERE fm.sangat_id IN ({placeholders})"
        ),
        sid_params,
    ).all()
    suburb_lookup = {r[0]: r[1] for r in srows}

    entry_ids = [e.id for e in entries]
    allocation_lookup = _allocation_lookup(db, entry_ids)
    contact_counts: dict[str, int] = {}
    eph = ",".join(f":e{i}" for i in range(len(entry_ids)))
    eid_params = {f"e{i}": eid for i, eid in enumerate(entry_ids)}
    crows = db.execute(
        text(
            f"SELECT waitlist_entry_id, COUNT(*) FROM waitlist_contact_attempt "
            f"WHERE waitlist_entry_id IN ({eph}) GROUP BY waitlist_entry_id"
        ),
        eid_params,
    ).all()
    for crow in crows:
        contact_counts[crow[0]] = crow[1]

    caller_lookup: dict[str, str] = {}
    caller_ids = {e.assigned_caller_id for e in entries if e.assigned_caller_id}
    if caller_ids:
        keys = [f"c{i}" for i in range(len(caller_ids))]
        params = dict(zip(keys, sorted(caller_ids), strict=True))
        urows = db.execute(
            text(
                "SELECT id, first_name, last_name, username FROM user WHERE id IN ("
                + ",".join(f":{k}" for k in keys)
                + ")"
            ),
            params,
        ).all()
        for urow in urows:
            name = " ".join(p for p in (urow[1], urow[2]) if p).strip() or urow[3]
            caller_lookup[urow[0]] = name

    rank_stmt = select(WaitlistEntry.centre_id, WaitlistEntry.position).where(
        WaitlistEntry.deleted_at.is_(None),
        WaitlistEntry.status != WaitlistStatus.REMOVED,
    )
    if allowed_centres is not None:
        rank_stmt = rank_stmt.where(WaitlistEntry.centre_id.in_(list(allowed_centres)))
    active_positions: dict[str, list[int]] = {}
    for cid, pos in db.exec(rank_stmt).all():
        active_positions.setdefault(cid, []).append(pos)
    for arr in active_positions.values():
        arr.sort()

    centre_ids = {e.centre_id for e in entries}
    centres = {
        c.id: c.name for c in db.exec(select(Centre).where(Centre.id.in_(list(centre_ids)))).all()
    }

    rows: list[WaitlistExportRow] = []
    for entry in entries:
        first_name, last_name, gender_raw, birth_year_val = sangat_lookup.get(
            entry.sangat_id, (None, None, None, None)
        )
        try:
            gender = GenderEnum(gender_raw).value if gender_raw else None
        except ValueError:
            gender = str(gender_raw) if gender_raw else None
        queue_no = bisect_right(active_positions.get(entry.centre_id, []), entry.position)
        transport = entry.transport_mode.value if entry.transport_mode is not None else None
        rows.append(
            WaitlistExportRow(
                queue_no=queue_no,
                sangat_id=display_reference(sangat_refs.get(entry.sangat_id)),
                first_name=first_name,
                last_name=last_name,
                gender=gender,
                birth_year=birth_year_val,
                suburb=suburb_lookup.get(entry.sangat_id),
                centre_name=centres.get(entry.centre_id, UNAVAILABLE),
                status=entry.status.value,
                wednesday_available=entry.wednesday_available,
                is_available=entry.is_available,
                transport=transport,
                caller=caller_lookup.get(entry.assigned_caller_id)
                if entry.assigned_caller_id
                else None,
                contact_tries=contact_counts.get(entry.id, 0),
                added=export_date(entry.original_waitlisted_at),
                rotation_cycle=allocation_lookup.get(entry.id),
                notes=entry.notes,
            )
        )
    return rows


def render_waitlist_list_csv(
    rows: list[WaitlistExportRow],
    *,
    generation_id: str,
    generated_label: str,
    filter_text: str,
) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["# SIMS waitlist list export"])
    writer.writerow(["# Generated", generated_label])
    writer.writerow(["# Classification", classification_text(CLASSIFICATION)])
    writer.writerow(["# Filters", filter_text])
    writer.writerow([])
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        writer.writerow(
            [
                row.queue_no,
                csv_neutralise(row.sangat_id),
                csv_neutralise(row.first_name),
                csv_neutralise(row.last_name),
                csv_neutralise(plain_code("gender", row.gender)),
                csv_neutralise(row.birth_year if row.birth_year is not None else ""),
                csv_neutralise(row.suburb),
                csv_neutralise(row.centre_name),
                csv_neutralise(plain_code("status", row.status)),
                _yes_no(row.wednesday_available),
                _yes_no(row.is_available),
                csv_neutralise(plain_code("transport_mode", row.transport)),
                csv_neutralise(row.caller),
                row.contact_tries,
                csv_neutralise(row.added),
                csv_neutralise(row.rotation_cycle),
                csv_neutralise(row.notes),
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
        entity_type="waitlist_list_export",
        entity_id=new_uuid(),
        action="waitlist.export.denied",
        actor_id=actor_id,
        centre_id=centre_id,
        field="export",
        old_value=filter_scope,
        new_value=reason,
    )
    db.commit()


def build_waitlist_list_export(
    db: Session,
    *,
    actor_id: str,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    waitlist_type_id: str | None = None,
    status: str | None = None,
    wednesday_available: bool | None = None,
    is_available: bool | None = None,
    transport_mode: str | None = None,
    assigned_caller_id: str | None = None,
    search: str | None = None,
    year: int | None = None,
    birth_year: int | None = None,
    limit: int = 10000,
    centre_id_for_audit: str | None = None,
) -> WaitlistExportResult:
    filter_scope = freeze_filter_scope(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        waitlist_type_id=waitlist_type_id,
        status=status,
        wednesday_available=wednesday_available,
        is_available=is_available,
        transport_mode=transport_mode,
        assigned_caller_id=assigned_caller_id,
        search=search,
        year=year,
        birth_year=birth_year,
        limit=limit,
    )
    rows = build_waitlist_export_rows(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        waitlist_type_id=waitlist_type_id,
        status=status,
        wednesday_available=wednesday_available,
        is_available=is_available,
        transport_mode=transport_mode,
        assigned_caller_id=assigned_caller_id,
        search=search,
        year=year,
        birth_year=birth_year,
        limit=limit,
    )
    mark_limit_reached(filter_scope, row_count=len(rows), limit=limit)
    generation_id = new_uuid()
    generated_at = datetime.now(UTC)
    body = render_waitlist_list_csv(
        rows,
        generation_id=generation_id,
        generated_label=export_generated(db, generated_at),
        filter_text=filter_text(db, filter_scope),
    )
    checksum = hashlib.sha256(body).hexdigest()
    audit_service.record_audit(
        db,
        entity_type="waitlist_list_export",
        entity_id=generation_id,
        action="waitlist.export",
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
    return WaitlistExportResult(
        body=body,
        generation_id=generation_id,
        generated_at=generated_at,
        stream_expires_at=generated_at + STREAM_TTL,
        checksum_sha256=checksum,
        classification=CLASSIFICATION,
        filter_scope=filter_scope,
        filename="waitlist_list.csv",
        row_count=len(rows),
    )
