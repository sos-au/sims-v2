"""Hosted guest profile export/import for separate centre deployments."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
from datetime import date, datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlmodel import Session, select

from app.core.config import settings
from app.core.time import utc_now
from app.models.centre import Centre
from app.models.hosted_guest import (
    GuestHandoffCertificate,
    GuestHandoffExportResponse,
    GuestHandoffPacket,
    HostedGuestImportRequest,
    HostedGuestListResponse,
    HostedGuestProfile,
    HostedGuestRecord,
    HostedGuestStatus,
)
from app.models.identifier_alias import ExternalIdentifierAlias, IdentifierType
from app.models.operational_placement import SevadarOperationalPlacement
from app.models.sangat import GenderEnum, Sangat, SangatStatus, TitleEnum
from app.models.sevadar import (
    CertificateType,
    Sevadar,
    SevadarCertificate,
    SevadarProfileKind,
    SevadarStatus,
)
from app.services import audit_service, seva_service
from app.services.files import set_sevadar_photo
from app.services.identifiers import IdentifierAliasConflict, create_external_alias
from app.services.presentation_filenames import (
    build_guest_handoff_filename,
    resolve_sevadar_presentation_number,
)
from app.services.qr_credentials import issue_qr_credential
from app.services.sevadar_centre import sevadar_home_centre_id

logger = logging.getLogger(__name__)

HOME_SEVADAR_SOURCE = "sims"
# Headshots are already normalised; keep handoff JSON bounded.
_MAX_HANDOFF_PHOTO_BYTES = min(2 * 1024 * 1024, settings.MAX_UPLOAD_MB * 1024 * 1024)


def _normalize_for_hash(value: Any) -> Any:
    """Stable JSON-hash form across export/import datetime round-trips.

    Export may hash naive UTC datetimes while the downloaded JSON uses ``…Z``.
    Re-parsing that JSON yields aware datetimes; without normalisation the
    payload hash fails even when the packet is unchanged.
    """
    if isinstance(value, dict):
        return {key: _normalize_for_hash(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_normalize_for_hash(item) for item in value]
    if isinstance(value, datetime):
        dt = value
        if dt.tzinfo is not None:
            from datetime import UTC

            dt = dt.astimezone(UTC).replace(tzinfo=None)
        # Match historical ``default=str`` for naive datetimes (space separator).
        return str(dt)
    if isinstance(value, date):
        return value.isoformat()
    if hasattr(value, "value") and not isinstance(value, (str, bytes, bool, int, float)):
        return getattr(value, "value")
    return value


def _canonical_payload(data: dict[str, Any]) -> str:
    return json.dumps(_normalize_for_hash(data), sort_keys=True, separators=(",", ":"))


def compute_payload_hash(packet: GuestHandoffPacket) -> str:
    body = packet.model_dump(exclude={"payload_hash"})
    return _payload_hash(body)


def _payload_hash(body: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical_payload(body).encode("utf-8")).hexdigest()


def verify_packet_hash(packet: GuestHandoffPacket) -> None:
    expected = compute_payload_hash(packet)
    if packet.payload_hash != expected:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Guest handoff payload hash does not match packet contents",
        )
    if packet.photo_base64:
        if not packet.photo_sha256 or not packet.photo_content_type:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Photo handoff requires photo_sha256 and photo_content_type",
            )
        try:
            raw = base64.b64decode(packet.photo_base64, validate=True)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="photo_base64 is not valid base64",
            ) from exc
        if len(raw) > _MAX_HANDOFF_PHOTO_BYTES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Embedded photo exceeds handoff size limit",
            )
        if hashlib.sha256(raw).hexdigest() != packet.photo_sha256:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Embedded photo does not match photo_sha256",
            )


def _parse_title(value: str | None) -> TitleEnum | None:
    if not value:
        return None
    try:
        return TitleEnum(value)
    except ValueError:
        for item in TitleEnum:
            if item.value.lower() == value.lower():
                return item
        return None


def _parse_gender(value: str | None) -> GenderEnum | None:
    if not value:
        return None
    try:
        return GenderEnum(value.upper())
    except ValueError:
        return None


def _certificate_summaries(db: Session, sevadar_id: str) -> list[GuestHandoffCertificate]:
    rows = db.execute(
        text(
            "SELECT ct.code, ct.name, sc.expiry_date "
            "FROM sevadar_certificate sc "
            "JOIN certificate_type ct ON ct.id = sc.certificate_type_id "
            "WHERE sc.sevadar_id = :sid AND ct.code IS NOT NULL AND TRIM(ct.code) != '' "
            "ORDER BY ct.code"
        ),
        {"sid": sevadar_id},
    ).all()
    best: dict[str, GuestHandoffCertificate] = {}
    for code, name, expiry_raw in rows:
        expiry: date | None = None
        if expiry_raw:
            try:
                expiry = date.fromisoformat(str(expiry_raw)[:10])
            except ValueError:
                expiry = None
        key = str(code).strip().upper()
        candidate = GuestHandoffCertificate(code=key, name=str(name), expiry_date=expiry)
        existing = best.get(key)
        if existing is None:
            best[key] = candidate
        elif expiry is not None and (existing.expiry_date is None or expiry > existing.expiry_date):
            best[key] = candidate
    return [best[k] for k in sorted(best)]


def _photo_payload(db: Session, photo_file_id: str | None) -> dict[str, str | None]:
    """Embed real profile photo bytes only — never the ID-card placeholder."""
    empty: dict[str, str | None] = {
        "photo_content_type": None,
        "photo_filename": None,
        "photo_sha256": None,
        "photo_base64": None,
    }
    if not photo_file_id:
        return empty

    from sqlmodel import col

    from app.models.file import File
    from app.storage import get_storage

    master = db.get(File, photo_file_id)
    if master is None or master.deleted_at is not None:
        return empty
    derivative = db.exec(
        select(File).where(
            File.source_file_id == photo_file_id,
            File.variant == "profile",
            col(File.deleted_at).is_(None),
        )
    ).first()
    if derivative is None:
        derivative = db.exec(
            select(File).where(
                File.source_file_id == photo_file_id,
                File.variant == "card_print",
                col(File.deleted_at).is_(None),
            )
        ).first()
    target = derivative or master
    try:
        with get_storage().open_bounded(target.storage_key, _MAX_HANDOFF_PHOTO_BYTES) as stream:
            raw = stream.read(_MAX_HANDOFF_PHOTO_BYTES + 1)
    except Exception:
        return empty
    if not raw or len(raw) > _MAX_HANDOFF_PHOTO_BYTES:
        return empty

    name = (target.original_filename or target.storage_key or "").lower()
    suffix = ".jpg"
    for ext in (".png", ".webp", ".jpeg", ".jpg"):
        if name.endswith(ext):
            suffix = ".jpg" if ext == ".jpeg" else ext
            break
    content_type = target.content_type or ("image/png" if suffix == ".png" else "image/jpeg")
    return {
        "photo_content_type": content_type,
        "photo_filename": f"profile{suffix}",
        "photo_sha256": hashlib.sha256(raw).hexdigest(),
        "photo_base64": base64.b64encode(raw).decode("ascii"),
    }


def build_handoff_packet(
    db: Session,
    *,
    sevadar_id: str,
    placement: SevadarOperationalPlacement,
    handoff_id: str | None = None,
) -> GuestHandoffPacket:
    from app.models.base import new_uuid

    home_centre_id = sevadar_home_centre_id(db, sevadar_id)
    if home_centre_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    home_centre = db.get(Centre, home_centre_id)
    ops_centre = db.get(Centre, placement.centre_id)
    if home_centre is None or ops_centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")

    row = db.execute(
        text(
            "SELECT s.first_name, s.last_name, s.preferred_name, s.title, s.gender, "
            "s.mobile, sd.email, sd.birth_year, sd.photo_file_id, "
            "sd.is_initiated "
            "FROM sevadar sd JOIN sangat s ON s.id = sd.sangat_id WHERE sd.id = :sid"
        ),
        {"sid": sevadar_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")

    title_raw = row[3]
    gender_raw = row[4]
    title = title_raw.value if hasattr(title_raw, "value") else title_raw
    gender = gender_raw.value if hasattr(gender_raw, "value") else gender_raw
    if isinstance(gender, str):
        gender = gender.upper()

    photo = _photo_payload(db, row[8])
    certificates = _certificate_summaries(db, sevadar_id)

    packet_body: dict[str, Any] = {
        "version": 1,
        "handoff_id": handoff_id or new_uuid(),
        "home_sevadar_id": sevadar_id,
        "home_centre_id": home_centre_id,
        "home_centre_code": home_centre.code,
        "home_centre_name": home_centre.name,
        "ops_centre_code": ops_centre.code,
        "first_name": row[0],
        "last_name": row[1],
        "preferred_name": row[2],
        "title": title,
        "gender": gender,
        "mobile": row[5],
        "email": row[6],
        "birth_year": row[7],
        "is_initiated": bool(row[9]),
        "certificates": [c.model_dump() for c in certificates],
        "photo_content_type": photo["photo_content_type"],
        "photo_filename": photo["photo_filename"],
        "photo_sha256": photo["photo_sha256"],
        "photo_base64": photo["photo_base64"],
        "home_placement_id": placement.id,
        "valid_from": placement.valid_from,
        "valid_to": placement.valid_to,
        "reason": placement.reason,
    }
    # Hash from the parsed packet model so export/import use the same path.
    draft = GuestHandoffPacket(**packet_body, payload_hash="0" * 64)
    return GuestHandoffPacket(**{**draft.model_dump(), "payload_hash": compute_payload_hash(draft)})


def export_placement_handoff(
    db: Session,
    *,
    sevadar_id: str,
    placement_id: str,
) -> GuestHandoffExportResponse:
    sevadar = db.get(Sevadar, sevadar_id)
    if sevadar is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    if sevadar.profile_kind == SevadarProfileKind.HOSTED_GUEST.value:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Hosted guest profiles cannot export placements; "
                "export handoff from the home-centre profile only"
            ),
        )
    placement = db.get(SevadarOperationalPlacement, placement_id)
    if placement is None or placement.sevadar_id != sevadar_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Placement not found")
    packet = build_handoff_packet(db, sevadar_id=sevadar_id, placement=placement)
    number = resolve_sevadar_presentation_number(db, sevadar_id) or "0000"
    return GuestHandoffExportResponse(
        packet=packet,
        filename=build_guest_handoff_filename(
            sevadar_number=number,
            ops_centre_code=packet.ops_centre_code,
        ),
    )


def _display_name(first: str | None, last: str | None, preferred: str | None) -> str | None:
    if preferred:
        return preferred
    parts = [p for p in (first, last) if p]
    return " ".join(parts) if parts else None


def _to_record(db: Session, row: HostedGuestProfile) -> HostedGuestRecord:
    centre = db.get(Centre, row.ops_centre_id)
    sangat_row = db.execute(
        text(
            "SELECT s.first_name, s.last_name, s.preferred_name FROM sevadar sd "
            "JOIN sangat s ON s.id = sd.sangat_id WHERE sd.id = :sid"
        ),
        {"sid": row.local_sevadar_id},
    ).first()
    display = None
    if sangat_row:
        display = _display_name(sangat_row[0], sangat_row[1], sangat_row[2])
    return HostedGuestRecord(
        id=row.id,
        local_sevadar_id=row.local_sevadar_id,
        ops_centre_id=row.ops_centre_id,
        ops_centre_name=centre.name if centre else None,
        home_sevadar_id=row.home_sevadar_id,
        home_centre_code=row.home_centre_code,
        home_centre_name=row.home_centre_name,
        status=HostedGuestStatus(row.status),
        valid_from=row.valid_from,
        valid_to=row.valid_to,
        reason=row.reason,
        handoff_id=row.handoff_id,
        display_name=display,
    )


def list_hosted_guests(db: Session, *, centre_id: str) -> HostedGuestListResponse:
    rows = db.exec(
        select(HostedGuestProfile)
        .where(HostedGuestProfile.ops_centre_id == centre_id)
        .order_by(HostedGuestProfile.valid_from.desc())
    ).all()
    return HostedGuestListResponse(items=[_to_record(db, row) for row in rows])


def _attach_matched_certificates(
    db: Session,
    *,
    sevadar_id: str,
    ops_centre_id: str,
    certificates: list[GuestHandoffCertificate],
    actor_id: str,
) -> None:
    if not certificates:
        return
    for item in certificates:
        code = item.code.strip().upper()
        cert_type = db.exec(
            select(CertificateType).where(
                CertificateType.centre_id == ops_centre_id,
                CertificateType.code == code,
                CertificateType.is_active == True,  # noqa: E712
            )
        ).first()
        if cert_type is None:
            continue
        existing = db.exec(
            select(SevadarCertificate).where(
                SevadarCertificate.sevadar_id == sevadar_id,
                SevadarCertificate.certificate_type_id == cert_type.id,
            )
        ).first()
        if existing is not None:
            continue
        db.add(
            SevadarCertificate(
                sevadar_id=sevadar_id,
                certificate_type_id=cert_type.id,
                expiry_date=item.expiry_date,
                created_by=actor_id,
                updated_by=actor_id,
            )
        )


def import_hosted_guest(
    db: Session,
    *,
    body: HostedGuestImportRequest,
    actor_id: str,
) -> HostedGuestRecord:
    packet = body.packet
    verify_packet_hash(packet)

    ops_centre = None
    if body.ops_centre_id:
        ops_centre = db.get(Centre, body.ops_centre_id)
    if ops_centre is None:
        ops_centre = db.exec(
            select(Centre).where(Centre.code == packet.ops_centre_code, Centre.is_active == True)  # noqa: E712
        ).first()
    if ops_centre is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Ops centre code {packet.ops_centre_code!r} not found in this deployment",
        )
    if ops_centre.code != packet.ops_centre_code:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Selected ops centre does not match handoff ops_centre_code",
        )

    existing = db.exec(
        select(HostedGuestProfile).where(HostedGuestProfile.handoff_id == packet.handoff_id)
    ).first()
    if existing is not None:
        if existing.ops_centre_id != ops_centre.id:
            existing_centre = db.get(Centre, existing.ops_centre_id)
            centre_label = existing_centre.name if existing_centre else existing.ops_centre_id
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"This handoff was already imported at {centre_label}. "
                    "Switch to that centre to view the guest."
                ),
            )
        return _to_record(db, existing)

    duplicate = db.exec(
        select(HostedGuestProfile).where(
            HostedGuestProfile.home_sevadar_id == packet.home_sevadar_id,
            HostedGuestProfile.home_centre_code == packet.home_centre_code,
            HostedGuestProfile.ops_centre_id == ops_centre.id,
            HostedGuestProfile.status == HostedGuestStatus.ACTIVE.value,
        )
    ).first()
    if duplicate is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An active hosted guest profile already exists for this home sevadar",
        )

    sangat = Sangat(
        centre_id=ops_centre.id,
        first_name=packet.first_name,
        last_name=packet.last_name,
        preferred_name=packet.preferred_name,
        title=_parse_title(packet.title),
        gender=_parse_gender(packet.gender),
        mobile=packet.mobile,
        status=SangatStatus.ACTIVE,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(sangat)
    db.flush()

    sevadar = Sevadar(
        sangat_id=sangat.id,
        email=packet.email,
        status=SevadarStatus.ACTIVE,
        profile_kind=SevadarProfileKind.HOSTED_GUEST.value,
        is_initiated=packet.is_initiated,
        birth_year=packet.birth_year,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(sevadar)
    db.flush()

    _attach_matched_certificates(
        db,
        sevadar_id=sevadar.id,
        ops_centre_id=ops_centre.id,
        certificates=packet.certificates,
        actor_id=actor_id,
    )

    profile = HostedGuestProfile(
        local_sevadar_id=sevadar.id,
        ops_centre_id=ops_centre.id,
        home_sevadar_id=packet.home_sevadar_id,
        home_centre_id=packet.home_centre_id,
        home_centre_code=packet.home_centre_code,
        home_centre_name=packet.home_centre_name,
        handoff_id=packet.handoff_id,
        home_placement_id=packet.home_placement_id,
        status=HostedGuestStatus.ACTIVE.value,
        valid_from=packet.valid_from,
        valid_to=packet.valid_to,
        reason=packet.reason,
        payload_hash=packet.payload_hash,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(profile)
    db.flush()

    # Recover from prior visits that ended without closing the home alias.
    _close_home_sevadar_aliases(
        db,
        home_sevadar_id=packet.home_sevadar_id,
        home_centre_code=packet.home_centre_code,
        ops_centre_id=ops_centre.id,
        local_sevadar_id=None,
        ended_at=utc_now().replace(tzinfo=None),
        actor_id=actor_id,
        only_ended_guests=True,
    )
    try:
        create_external_alias(
            db,
            source_system=HOME_SEVADAR_SOURCE,
            namespace=packet.home_centre_code,
            identifier_type=IdentifierType.HOME_SEVADAR,
            entity_type="sevadar",
            external_id=packet.home_sevadar_id,
            site_scope=ops_centre.id,
            entity_uuid=sevadar.id,
            provenance={
                "handoff_id": packet.handoff_id,
                "home_centre_name": packet.home_centre_name,
            },
            created_by=actor_id,
        )
    except IdentifierAliasConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    issue_qr_credential(
        db,
        sevadar_id=sevadar.id,
        centre_id=ops_centre.id,
        actor_id=actor_id,
    )
    audit_service.record_registered(
        db,
        action="hosted.guest.import",
        entity_type="hosted_guest_profile",
        entity_id=profile.id,
        actor_id=actor_id,
        centre_id=ops_centre.id,
        field="home_sevadar_id",
        old_value=None,
        new_value=packet.home_sevadar_id,
        reason=packet.reason,
    )
    db.commit()
    db.refresh(profile)

    # Photo uses its own storage commit path; attach after guest rows are durable.
    if packet.photo_base64:
        try:
            raw = base64.b64decode(packet.photo_base64, validate=True)
            set_sevadar_photo(
                db,
                sevadar.id,
                raw,
                packet.photo_filename or "profile.jpg",
                actor_id,
            )
        except Exception:
            logger.exception(
                "Hosted guest imported without photo",
                extra={"handoff_id": packet.handoff_id, "sangat_id": sangat.id},
            )

    return _to_record(db, profile)


def _close_home_sevadar_aliases(
    db: Session,
    *,
    home_sevadar_id: str,
    home_centre_code: str,
    ops_centre_id: str,
    local_sevadar_id: str | None,
    ended_at: datetime,
    actor_id: str,
    only_ended_guests: bool = False,
) -> None:
    """Close open HOME_SEVADAR aliases so a later re-import can bind a new local sevadar."""
    filters = [
        ExternalIdentifierAlias.source_system == HOME_SEVADAR_SOURCE,
        ExternalIdentifierAlias.namespace == home_centre_code,
        ExternalIdentifierAlias.identifier_type == IdentifierType.HOME_SEVADAR,
        ExternalIdentifierAlias.entity_type == "sevadar",
        ExternalIdentifierAlias.external_id == home_sevadar_id,
        ExternalIdentifierAlias.site_scope == ops_centre_id,
        ExternalIdentifierAlias.valid_to.is_(None),
    ]
    if local_sevadar_id is not None:
        filters.append(ExternalIdentifierAlias.entity_uuid == local_sevadar_id)
    for alias in db.exec(select(ExternalIdentifierAlias).where(*filters)).all():
        if only_ended_guests:
            prior = db.exec(
                select(HostedGuestProfile).where(
                    HostedGuestProfile.local_sevadar_id == alias.entity_uuid,
                    HostedGuestProfile.status == HostedGuestStatus.ENDED.value,
                )
            ).first()
            if prior is None:
                continue
        alias.valid_to = ended_at
        alias.active_key = None
        alias.updated_by = actor_id
        db.add(alias)


def end_hosted_guest(
    db: Session,
    *,
    profile_id: str,
    actor_id: str,
    ended_at: datetime | None = None,
) -> HostedGuestRecord:
    row = db.get(HostedGuestProfile, profile_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hosted guest not found")
    if row.status != HostedGuestStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Hosted guest is not active",
        )

    sevadar = db.get(Sevadar, row.local_sevadar_id)
    if sevadar is not None:
        # Keep this guard at the route-level operator handoff boundary: bulk
        # imports and fixture loads must write historical status and attendance rows.
        seva_service.assert_no_open_attendance_before_status_change(
            db, sevadar.id, SevadarStatus.CLOSED
        )
        seva_service.assert_no_active_seva_before_status_change(
            db, sevadar.id, SevadarStatus.CLOSED
        )

    now = ended_at or utc_now()
    if now.tzinfo is not None:
        now = now.replace(tzinfo=None)
    row.status = HostedGuestStatus.ENDED.value
    row.valid_to = now
    row.updated_by = actor_id
    db.add(row)

    if sevadar is not None:
        sevadar.status = SevadarStatus.CLOSED
        sevadar.updated_by = actor_id
        db.add(sevadar)

    _close_home_sevadar_aliases(
        db,
        home_sevadar_id=row.home_sevadar_id,
        home_centre_code=row.home_centre_code,
        ops_centre_id=row.ops_centre_id,
        local_sevadar_id=row.local_sevadar_id,
        ended_at=now,
        actor_id=actor_id,
    )

    audit_service.record_registered(
        db,
        action="hosted.guest.end",
        entity_type="hosted_guest_profile",
        entity_id=row.id,
        actor_id=actor_id,
        centre_id=row.ops_centre_id,
        field="status",
        old_value=HostedGuestStatus.ACTIVE.value,
        new_value=HostedGuestStatus.ENDED.value,
    )
    db.commit()
    db.refresh(row)
    return _to_record(db, row)
