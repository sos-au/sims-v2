"""Public labels and headers shared by export endpoints."""

import json
from datetime import UTC

from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.seva_area import Event, SevaArea
from app.models.sevadar import CertificateType, Sevadar
from app.models.user import User
from app.models.waitlist import WaitlistType
from app.services.identifiers import current_human_references

UNAVAILABLE = "Unavailable"


def centre_name(db: Session, centre_id: str | None) -> str | None:
    if centre_id is None:
        return None
    value = db.exec(select(Centre.name).where(Centre.id == centre_id)).first()
    return str(value) if value else UNAVAILABLE


def centre_scope(db: Session, centre_ids: set[str] | None) -> str | list[str]:
    if centre_ids is None:
        return "All centres"
    if not centre_ids:
        return []
    rows = db.exec(select(Centre.id, Centre.name).where(Centre.id.in_(centre_ids))).all()
    names = {row[0]: row[1] for row in rows}
    return sorted(str(names.get(centre_id) or UNAVAILABLE) for centre_id in centre_ids)


def event_name(db: Session, event_id: str | None) -> str | None:
    if event_id is None:
        return None
    value = db.exec(select(Event.name).where(Event.id == event_id)).first()
    return str(value) if value else UNAVAILABLE


def seva_area_path(db: Session, seva_area_id: str | None) -> str | None:
    if seva_area_id is None:
        return None

    names: list[str] = []
    current_id: str | None = seva_area_id
    for _ in range(3):
        if current_id is None:
            break
        row = db.exec(
            select(SevaArea.name, SevaArea.parent_id).where(SevaArea.id == current_id)
        ).first()
        if row is None:
            return UNAVAILABLE
        names.append(str(row[0]) if row[0] else UNAVAILABLE)
        current_id = row[1]
    return " / ".join(reversed(names)) if names else UNAVAILABLE


def certificate_type_name(db: Session, certificate_type_id: str | None) -> str | None:
    if certificate_type_id is None:
        return None
    value = db.exec(
        select(CertificateType.name).where(CertificateType.id == certificate_type_id)
    ).first()
    return str(value) if value else UNAVAILABLE


def waitlist_type_name(db: Session, waitlist_type_id: str | None) -> str | None:
    if waitlist_type_id is None:
        return None
    value = db.exec(select(WaitlistType.name).where(WaitlistType.id == waitlist_type_id)).first()
    return str(value) if value else UNAVAILABLE


def user_name(db: Session, user_id: str | None) -> str | None:
    if user_id is None:
        return None
    row = db.exec(
        select(User.first_name, User.last_name, User.username).where(User.id == user_id)
    ).first()
    if row is None:
        return UNAVAILABLE
    name = " ".join(part.strip() for part in row[:2] if part and part.strip()).strip()
    return name or str(row[2]).strip() or UNAVAILABLE


def sevadar_reference(db: Session, sevadar_id: str | None) -> str | None:
    if sevadar_id is None:
        return None
    sevadar = db.get(Sevadar, sevadar_id)
    if sevadar is None:
        return UNAVAILABLE
    human_reference = current_human_references(
        db,
        entity_type="sevadar",
        entity_uuids=[sevadar_id],
    ).get(sevadar_id)
    if human_reference:
        return human_reference
    simsv1_id = getattr(sevadar, "simsv1_sevadar_id", None)
    if simsv1_id is not None:
        return f"#{simsv1_id}"
    return UNAVAILABLE


def public_export_headers(result: object, *, include_filter_scope: bool = True) -> dict[str, str]:
    headers: dict[str, str] = {
        "Content-Disposition": f'attachment; filename="{result.filename}"',
        "X-Checksum-SHA256": result.checksum_sha256,
        "X-Generated-At": result.generated_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "X-Classification": result.classification,
        "X-Stream-Expires-At": result.stream_expires_at.astimezone(UTC).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
    }
    if include_filter_scope:
        headers["X-Filter-Scope"] = json.dumps(result.filter_scope, sort_keys=True)
    return headers
