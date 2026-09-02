"""Spec 10 EXP-03 — Family (household) changelist CSV export.

List-aligned filters on ``GET /families``; provenance CSV + TOTP via
``family.export`` (never implied by ``sangat.read``).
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

from sqlalchemy import text
from sqlmodel import Session, select

from app.models.base import new_uuid
from app.models.centre import Centre
from app.services import audit_service
from app.services.export_bounds import mark_limit_reached
from app.services.family_household import family_search_where_parts
from app.services.identifiers import current_human_references, display_reference

CLASSIFICATION = "TRANSIENT"
STREAM_TTL = timedelta(minutes=15)
_FORMULA_PREFIX = re.compile(r"^[\s\u200b\u200c\u200d\ufeff]*[=+\-@]")

CSV_COLUMNS = [
    "Family ID",
    "Suburb",
    "State",
    "Postcode",
    "Centre",
    "Sangat Count",
    "Sevadar Count",
    "Members",
    "Comments",
]


def csv_neutralise(value: Any) -> str:
    if value is None:
        return ""
    text_value = str(value)
    if _FORMULA_PREFIX.match(text_value):
        return f"'{text_value}"
    return text_value


def format_family_export_comments(
    family_comments: str | None,
    member_comments: list[tuple[str, str | None]],
) -> str | None:
    """Merge household-level and per-member sangat comments for EXP-03."""
    parts: list[str] = []
    if (family_comments or "").strip():
        parts.append(family_comments.strip())
    for name, comment in member_comments:
        if (comment or "").strip():
            parts.append(f"{name}: {comment.strip()}")
    return "; ".join(parts) if parts else None


@dataclass(frozen=True)
class FamilyExportRow:
    family_id: str
    suburb: str | None
    state: str | None
    postcode: str | None
    centre_name: str
    sangat_count: int
    sevadar_count: int
    members: str
    comments: str | None


@dataclass(frozen=True)
class FamilyExportResult:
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
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None,
    search: str | None,
    limit: int,
) -> dict[str, Any]:
    return {
        "allowed_centres": None if allowed_centres is None else sorted(allowed_centres),
        "centre_id": centre_id,
        "search": search,
        "limit": limit,
    }


def build_family_export_rows(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    search: str | None = None,
    limit: int = 10000,
) -> list[FamilyExportRow]:
    if limit < 1 or limit > 10000:
        raise ValueError("limit must be between 1 and 10000")

    where_parts: list[str] = []
    params: dict[str, Any] = {}

    if allowed_centres is not None:
        if not allowed_centres:
            return []
        keys = [f"cid{i}" for i in range(len(allowed_centres))]
        where_parts.append("f.centre_id IN (" + ",".join(f":{k}" for k in keys) + ")")
        params.update(dict(zip(keys, sorted(allowed_centres), strict=True)))
    elif centre_id is not None:
        where_parts.append("f.centre_id = :centre_id")
        params["centre_id"] = centre_id

    search_term = (search or "").strip()
    if search_term:
        token_keys: list[str] = []
        for index, token in enumerate(search_term.split()):
            key = f"search{index}"
            token_keys.append(key)
            params[key] = f"%{token.lower()}%"
        suburb_match = " AND ".join(
            f"LOWER(TRIM(COALESCE(f.suburb, ''))) LIKE :{key}" for key in token_keys
        )
        member_match = " AND ".join(
            "("
            f"LOWER(TRIM(COALESCE(m_search.first_name, ''))) LIKE :{key} "
            f"OR LOWER(TRIM(COALESCE(m_search.last_name, ''))) LIKE :{key}"
            ")"
            for key in token_keys
        )
        where_parts.append(
            f"(({suburb_match}) OR EXISTS ("
            "SELECT 1 FROM family_sangat fm_search "
            "JOIN sangat m_search ON m_search.id = fm_search.sangat_id "
            "AND m_search.centre_id = f.centre_id "
            "AND m_search.status = 'ACTIVE' "
            "WHERE fm_search.family_id = f.id "
            f"AND {member_match}"
            "))"
        )

    where_sql = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""
    family_rows = db.execute(
        text(
            f"SELECT f.id, f.suburb, f.state, f.postcode, f.centre_id, f.comments "
            f"FROM family f "
            f"{where_sql} "
            f"ORDER BY f.suburb, f.id "
            f"LIMIT :limit"
        ),
        {**params, "limit": limit},
    ).all()
    if not family_rows:
        return []

    family_ids = [r[0] for r in family_rows]
    family_refs = current_human_references(db, entity_type="family", entity_uuids=family_ids)
    placeholders = ",".join(f":f{i}" for i in range(len(family_ids)))
    fid_params = {f"f{i}": fid for i, fid in enumerate(family_ids)}
    sangat_rows = db.execute(
        text(
            f"SELECT fm.family_id, m.first_name, m.last_name, m.comments, "
            f"(sv.id IS NOT NULL) AS is_sv "
            f"FROM family_sangat fm "
            f"JOIN family f ON f.id = fm.family_id "
            f"JOIN sangat m ON m.id = fm.sangat_id "
            f"AND m.centre_id = f.centre_id "
            f"AND m.status = 'ACTIVE' "
            f"LEFT JOIN sevadar sv ON sv.sangat_id = fm.sangat_id "
            f"WHERE fm.family_id IN ({placeholders}) "
            f"ORDER BY fm.family_id, m.last_name, m.first_name"
        ),
        fid_params,
    ).all()

    members_map: dict[str, list[str]] = {fid: [] for fid in family_ids}
    member_comments_map: dict[str, list[tuple[str, str | None]]] = {
        fid: [] for fid in family_ids
    }
    sevadar_counts: dict[str, int] = {fid: 0 for fid in family_ids}
    for mr in sangat_rows:
        fid, first_name, last_name, comments, is_sv = mr
        if fid not in members_map:
            continue
        name = " ".join(p for p in (first_name, last_name) if p).strip() or "(unnamed)"
        if is_sv:
            sevadar_counts[fid] += 1
            name = f"{name} (Sevadar)"
        members_map[fid].append(name)
        member_comments_map[fid].append((name, comments))

    centre_ids = {r[4] for r in family_rows if r[4]}
    centres = {
        c.id: c.name for c in db.exec(select(Centre).where(Centre.id.in_(list(centre_ids)))).all()
    }

    rows: list[FamilyExportRow] = []
    for frow in family_rows:
        fid, suburb, state_raw, postcode, f_centre_id, comments = frow
        members = members_map.get(fid, [])
        rows.append(
            FamilyExportRow(
                family_id=display_reference(family_refs.get(fid)),
                suburb=suburb,
                state=state_raw,
                postcode=postcode,
                centre_name=centres.get(f_centre_id, f_centre_id or ""),
                sangat_count=len(members),
                sevadar_count=sevadar_counts.get(fid, 0),
                members="; ".join(members),
                comments=format_family_export_comments(
                    comments,
                    member_comments_map.get(fid, []),
                ),
            )
        )
    return rows


def render_family_list_csv(
    rows: list[FamilyExportRow],
    *,
    generation_id: str,
    generated_at: datetime,
    filter_scope: dict[str, Any],
) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["# SIMS family list export"])
    writer.writerow(["# generation_id", generation_id])
    writer.writerow(["# generated_at", generated_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")])
    writer.writerow(["# classification", CLASSIFICATION])
    writer.writerow(["# filter_scope", json.dumps(filter_scope, sort_keys=True)])
    writer.writerow([])
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        writer.writerow(
            [
                csv_neutralise(row.family_id),
                csv_neutralise(row.suburb),
                csv_neutralise(row.state),
                csv_neutralise(row.postcode),
                csv_neutralise(row.centre_name),
                row.sangat_count,
                row.sevadar_count,
                csv_neutralise(row.members),
                csv_neutralise(row.comments),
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
        entity_type="family_list_export",
        entity_id=new_uuid(),
        action="family.export.denied",
        actor_id=actor_id,
        centre_id=centre_id,
        field="export",
        old_value=filter_scope,
        new_value=reason,
    )
    db.commit()


def build_family_list_export(
    db: Session,
    *,
    actor_id: str,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    search: str | None = None,
    limit: int = 10000,
    centre_id_for_audit: str | None = None,
) -> FamilyExportResult:
    filter_scope = freeze_filter_scope(
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        search=search,
        limit=limit,
    )
    rows = build_family_export_rows(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        search=search,
        limit=limit,
    )
    mark_limit_reached(filter_scope, row_count=len(rows), limit=limit)
    generation_id = new_uuid()
    generated_at = datetime.now(UTC)
    body = render_family_list_csv(
        rows,
        generation_id=generation_id,
        generated_at=generated_at,
        filter_scope=filter_scope,
    )
    checksum = hashlib.sha256(body).hexdigest()
    audit_service.record_audit(
        db,
        entity_type="family_list_export",
        entity_id=generation_id,
        action="family.export",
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
    return FamilyExportResult(
        body=body,
        generation_id=generation_id,
        generated_at=generated_at,
        stream_expires_at=generated_at + STREAM_TTL,
        checksum_sha256=checksum,
        classification=CLASSIFICATION,
        filter_scope=filter_scope,
        filename="family_list.csv",
        row_count=len(rows),
    )
