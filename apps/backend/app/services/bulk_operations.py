"""Bounded, server-validated selection helpers for Plan 30 operations."""

from __future__ import annotations

import hashlib
import io
import json
import re
from dataclasses import dataclass
from zipfile import ZIP_DEFLATED, ZipFile

from sqlalchemy import text
from sqlmodel import Session

MAX_SELECTION = 500
MAX_PROFILE_ARCHIVE_BYTES = 25 * 1024 * 1024


@dataclass(frozen=True)
class SelectionExclusion:
    record_id: str
    reason: str


@dataclass(frozen=True)
class SelectionResolution:
    requested_ids: list[str]
    included_ids: list[str]
    exclusions: list[SelectionExclusion]
    selection_input_revision: str

    def manifest(self) -> dict[str, object]:
        return {
            "requested_count": len(self.requested_ids),
            "included_ids": self.included_ids,
            "excluded": [public_exclusion(item) for item in self.exclusions],
            "selection_input_revision": self.selection_input_revision,
        }


def public_exclusion(
    item: SelectionExclusion,
    *,
    reference: str | None = None,
    redact_id: bool = False,
) -> dict[str, str]:
    if reference:
        return {"reference": reference, "reason": item.reason}
    if redact_id or item.reason in {"not_accessible", "not_found"}:
        return {"id": "<redacted>", "reason": item.reason if redact_id else "not_available"}
    return {"id": item.record_id, "reason": item.reason}


def compact_selection_manifest(manifest: dict[str, object]) -> dict[str, object]:
    included = manifest.get("included_ids", [])
    excluded = manifest.get("excluded", [])
    return {
        "requested_count": manifest.get("requested_count", 0),
        "included_count": len(included) if isinstance(included, list) else 0,
        "excluded_count": len(excluded) if isinstance(excluded, list) else 0,
        "selection_input_revision": manifest.get("selection_input_revision"),
    }


def validate_selection_ids(ids: list[str]) -> list[str]:
    if not ids:
        raise ValueError("Select at least one record.")
    if len(ids) > MAX_SELECTION:
        raise ValueError(f"Selection limited to {MAX_SELECTION} records.")
    if any(not value.strip() or len(value) > 36 for value in ids):
        raise ValueError("Selection contains an invalid record ID.")
    if len(set(ids)) != len(ids):
        raise ValueError("Selection contains duplicate record IDs.")
    return ids


def _snapshot_rows(db: Session, sql: str, params: dict[str, str]) -> list[list[str]]:
    rows = db.execute(text(sql), params).all()
    return sorted([[str(value) for value in row] for row in rows])


def _selection_revision(db: Session, *, entity: str, ids: list[str]) -> str:
    if not ids:
        payload = {"entity": entity, "ids": [], "snapshots": {}}
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
    keys = [f"id{i}" for i in range(len(ids))]
    params = dict(zip(keys, ids, strict=True))
    id_filter = ",".join(f":{key}" for key in keys)
    centre_filter = (
        f"SELECT centre_id FROM sangat WHERE id IN ({id_filter})"
        if entity == "sangat"
        else (
            "SELECT m.centre_id FROM sangat m JOIN sevadar sd ON sd.sangat_id = m.id "
            f"WHERE sd.id IN ({id_filter})"
        )
    )
    sevadar_filter = (
        f"SELECT id FROM sevadar WHERE id IN ({id_filter})"
        if entity == "sevadar"
        else f"SELECT id FROM sevadar WHERE sangat_id IN ({id_filter})"
    )
    sangat_filter = (
        id_filter
        if entity == "sangat"
        else f"SELECT sangat_id FROM sevadar WHERE id IN ({id_filter})"
    )
    seva_area_tree = (
        "WITH RECURSIVE selected_seva_area(id) AS ("
        f"SELECT seva_area_id FROM seva WHERE sevadar_id IN ({sevadar_filter}) "
        "UNION "
        "SELECT area.parent_id FROM seva_area area "
        "JOIN selected_seva_area selected ON area.id = selected.id "
        "WHERE area.parent_id IS NOT NULL"
        ") "
    )
    if entity == "sangat":
        queries = {
            "sangat": f"SELECT * FROM sangat WHERE id IN ({id_filter})",
            "centre": f"SELECT * FROM centre WHERE id IN ({centre_filter})",
            "family_sangat": f"SELECT * FROM family_sangat WHERE sangat_id IN ({id_filter})",
            "family": (
                "SELECT f.* FROM family f JOIN family_sangat fs ON fs.family_id = f.id "
                f"WHERE fs.sangat_id IN ({id_filter})"
            ),
            "sevadar": f"SELECT * FROM sevadar WHERE sangat_id IN ({id_filter})",
            "seva": f"SELECT * FROM seva WHERE sevadar_id IN ({sevadar_filter})",
            "waitlist_entry": f"SELECT * FROM waitlist_entry WHERE sangat_id IN ({id_filter})",
            "external_identifier_alias": (
                "SELECT * FROM external_identifier_alias WHERE "
                f"(entity_type = 'sangat' AND entity_uuid IN ({sangat_filter})) OR "
                f"(entity_type = 'sevadar' AND entity_uuid IN ({sevadar_filter}))"
            ),
        }
    elif entity == "sevadar":
        queries = {
            "sevadar": f"SELECT * FROM sevadar WHERE id IN ({id_filter})",
            "sangat": (
                "SELECT m.* FROM sangat m JOIN sevadar sd ON sd.sangat_id = m.id "
                f"WHERE sd.id IN ({id_filter})"
            ),
            "centre": f"SELECT * FROM centre WHERE id IN ({centre_filter})",
            "family_sangat": (
                "SELECT fs.* FROM family_sangat fs JOIN sevadar sd ON sd.sangat_id = fs.sangat_id "
                f"WHERE sd.id IN ({id_filter})"
            ),
            "family": (
                "SELECT f.* FROM family f JOIN family_sangat fs ON fs.family_id = f.id "
                "JOIN sevadar sd ON sd.sangat_id = fs.sangat_id "
                f"WHERE sd.id IN ({id_filter})"
            ),
            "seva": f"SELECT * FROM seva WHERE sevadar_id IN ({sevadar_filter})",
            "sevadar_language": (
                f"SELECT * FROM sevadar_language WHERE sevadar_id IN ({id_filter})"
            ),
            "emergency_contact": (
                f"SELECT * FROM emergency_contact WHERE sevadar_id IN ({id_filter})"
            ),
            "sevadar_certificate": (
                f"SELECT * FROM sevadar_certificate WHERE sevadar_id IN ({id_filter})"
            ),
            "certificate_type": (
                "SELECT * FROM certificate_type WHERE id IN "
                "(SELECT certificate_type_id FROM sevadar_certificate "
                f"WHERE sevadar_id IN ({id_filter}))"
            ),
            "language": (
                "SELECT * FROM language WHERE id IN "
                f"(SELECT language_id FROM sevadar_language WHERE sevadar_id IN ({id_filter}))"
            ),
            "sevadar_document": f"SELECT * FROM sevadar_document WHERE sevadar_id IN ({id_filter})",
            "sevadar_document_type": (
                "SELECT * FROM sevadar_document_type WHERE id IN "
                f"(SELECT document_type_id FROM sevadar_document WHERE sevadar_id IN ({id_filter}))"
            ),
            "operational_placement": (
                f"SELECT * FROM sevadar_operational_placement WHERE sevadar_id IN ({id_filter})"
            ),
            "qr_credential": f"SELECT * FROM qr_credential WHERE sevadar_id IN ({id_filter})",
            "id_card": f"SELECT * FROM id_card WHERE active_key IN ({id_filter})",
            "id_card_batch_item": (
                "SELECT * FROM id_card_batch_item WHERE card_id IN "
                f"(SELECT id FROM id_card WHERE active_key IN ({id_filter}))"
            ),
            "file": (
                "SELECT * FROM file WHERE id IN "
                f"(SELECT photo_file_id FROM sevadar WHERE id IN ({id_filter})) "
                "OR source_file_id IN "
                f"(SELECT photo_file_id FROM sevadar WHERE id IN ({id_filter})) "
                "OR id IN (SELECT file_id FROM sevadar_document "
                f"WHERE sevadar_id IN ({id_filter}))"
            ),
            "external_identifier_alias": (
                "SELECT * FROM external_identifier_alias WHERE "
                f"(entity_type = 'sangat' AND entity_uuid IN ({sangat_filter})) OR "
                f"(entity_type = 'sevadar' AND entity_uuid IN ({sevadar_filter}))"
            ),
        }
    else:
        raise ValueError(f"Unsupported selection entity: {entity}")
    queries["seva_area"] = (
        seva_area_tree + "SELECT * FROM seva_area WHERE id IN (SELECT id FROM selected_seva_area)"
    )
    queries["event_type"] = (
        seva_area_tree + "SELECT * FROM event_type WHERE id IN ("
        "SELECT event_type_id FROM seva_area WHERE id IN (SELECT id FROM selected_seva_area)"
        ")"
    )
    snapshots = {name: _snapshot_rows(db, sql, params) for name, sql in queries.items()}
    payload = {"entity": entity, "ids": ids, "snapshots": snapshots}
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def resolve_sangat_selection(
    db: Session,
    *,
    centre_id: str,
    ids: list[str],
) -> SelectionResolution:
    validate_selection_ids(ids)
    keys = [f"id{i}" for i in range(len(ids))]
    rows = db.execute(
        text(
            "SELECT id, centre_id, updated_at FROM sangat "
            "WHERE id IN (" + ",".join(f":{key}" for key in keys) + ")"
        ),
        dict(zip(keys, ids, strict=True)),
    ).all()
    by_id = {row[0]: row for row in rows}
    included: list[str] = []
    exclusions: list[SelectionExclusion] = []
    for record_id in ids:
        row = by_id.get(record_id)
        if row is None:
            exclusions.append(SelectionExclusion(record_id, "not_found"))
        elif row[1] != centre_id:
            exclusions.append(SelectionExclusion(record_id, "not_accessible"))
        else:
            included.append(record_id)
    return SelectionResolution(
        ids,
        included,
        exclusions,
        _selection_revision(db, entity="sangat", ids=included),
    )


def resolve_sevadar_selection(
    db: Session,
    *,
    centre_id: str,
    ids: list[str],
    require_active: bool = False,
) -> SelectionResolution:
    validate_selection_ids(ids)
    keys = [f"id{i}" for i in range(len(ids))]
    rows = db.execute(
        text(
            "SELECT sd.id, sd.status, sd.updated_at, "
            "m.centre_id FROM sevadar sd "
            "JOIN sangat m ON m.id = sd.sangat_id WHERE sd.id IN ("
            + ",".join(f":{key}" for key in keys)
            + ")"
        ),
        dict(zip(keys, ids, strict=True)),
    ).all()
    by_id = {row[0]: row for row in rows}
    included: list[str] = []
    exclusions: list[SelectionExclusion] = []
    for record_id in ids:
        row = by_id.get(record_id)
        if row is None:
            exclusions.append(SelectionExclusion(record_id, "not_found"))
        elif row[3] != centre_id:
            exclusions.append(SelectionExclusion(record_id, "not_accessible"))
        elif require_active and str(getattr(row[1], "value", row[1])).lower() != "active":
            exclusions.append(SelectionExclusion(record_id, "not_active"))
        else:
            included.append(record_id)
    return SelectionResolution(
        ids,
        included,
        exclusions,
        _selection_revision(db, entity="sevadar", ids=included),
    )


def build_profile_archive(
    entries: list[tuple[str, bytes]],
    *,
    manifest: dict[str, object],
) -> bytes:
    output = io.BytesIO()
    names = {"manifest.json"}
    for filename, _ in entries:
        if filename in names:
            raise ValueError(f"Duplicate profile archive member name: {filename}")
        names.add(filename)
    with ZipFile(output, mode="w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(
            "manifest.json",
            json.dumps(manifest, ensure_ascii=True, sort_keys=True, indent=2),
        )
        for filename, body in entries:
            archive.writestr(filename, body)
            if output.tell() > MAX_PROFILE_ARCHIVE_BYTES:
                raise ValueError("Profile archive exceeds the 25 MB limit.")
    result = output.getvalue()
    if len(result) > MAX_PROFILE_ARCHIVE_BYTES:
        raise ValueError("Profile archive exceeds the 25 MB limit.")
    return result


def archive_entry_name(profile_name: str) -> str:
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", profile_name)
    return safe_name if safe_name.endswith(".pdf") else f"{safe_name or 'profile'}.pdf"
