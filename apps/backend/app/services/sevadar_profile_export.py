"""Spec 10 RPT-07 — Sevadar profile PDF export with provenance headers."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from PIL import Image
from sqlmodel import Session, col, select

from app.core.config import settings
from app.models.base import new_uuid
from app.models.file import File
from app.services import audit_service
from app.services.id_card_placeholders import PLACEHOLDER_NEUTRAL, load_placeholder
from app.services.sevadar_profile_pdf import (
    SevadarProfilePdfInput,
    profile_pdf_filename,
    render_sevadar_profile_pdf,
)
from app.storage import get_storage

CLASSIFICATION = "TRANSIENT"
STREAM_TTL = timedelta(minutes=15)
_MAX_PHOTO_PIXELS = 25_000_000


@dataclass(frozen=True)
class SevadarProfileExportResult:
    body: bytes
    generation_id: str
    generated_at: datetime
    stream_expires_at: datetime
    checksum_sha256: str
    classification: str
    filter_scope: dict[str, Any]
    filename: str


def load_profile_photo_bytes(db: Session, photo_file_id: str | None) -> tuple[bytes | None, str]:
    """Load profile/card_print/master bytes for the PDF photo column.

    Falls back to the neutral ID-card placeholder when no usable photo exists
    (mirrors v1 ``missing_sevadar.jpg`` behaviour).
    """
    if photo_file_id:
        master = db.get(File, photo_file_id)
        if master is not None and master.deleted_at is None:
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
            max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
            storage = get_storage()
            try:
                with storage.open_bounded(target.storage_key, max_bytes) as stream:
                    data = stream.read(max_bytes + 1)
            except Exception:
                data = b""
            if data and len(data) <= max_bytes:
                try:
                    with Image.open(io.BytesIO(data)) as image:
                        if image.width * image.height <= _MAX_PHOTO_PIXELS:
                            image.verify()
                            suffix = ".jpg"
                            name = (target.original_filename or target.storage_key or "").lower()
                            for ext in (".png", ".webp", ".jpeg", ".jpg"):
                                if name.endswith(ext):
                                    suffix = ".jpg" if ext == ".jpeg" else ext
                                    break
                            return data, suffix
                except Exception:
                    pass
    return load_placeholder(PLACEHOLDER_NEUTRAL)


def freeze_filter_scope(*, sevadar_id: str) -> dict[str, Any]:
    return {"sevadar_id": sevadar_id}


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
        entity_type="sevadar_profile_export",
        entity_id=new_uuid(),
        action="sevadar.profile.export.denied",
        actor_id=actor_id,
        centre_id=centre_id,
        field="export",
        old_value=filter_scope,
        new_value=reason,
    )
    db.commit()


def build_sevadar_profile_export(
    db: Session,
    *,
    actor_id: str,
    profile: SevadarProfilePdfInput,
    centre_id_for_audit: str | None,
    display_timezone: ZoneInfo,
) -> SevadarProfileExportResult:
    filter_scope = freeze_filter_scope(sevadar_id=profile.sevadar_id)
    generation_id = new_uuid()
    generated_at = datetime.now(UTC)
    body = render_sevadar_profile_pdf(
        profile,
        generated_at=generated_at,
        display_timezone=display_timezone,
    )
    checksum = hashlib.sha256(body).hexdigest()
    audit_service.record_audit(
        db,
        entity_type="sevadar_profile_export",
        entity_id=generation_id,
        action="sevadar.profile.export",
        actor_id=actor_id,
        centre_id=centre_id_for_audit,
        field="export",
        old_value=filter_scope,
        new_value={
            "checksum_sha256": checksum,
            "classification": CLASSIFICATION,
            "bytes": len(body),
        },
    )
    db.commit()
    return SevadarProfileExportResult(
        body=body,
        generation_id=generation_id,
        generated_at=generated_at,
        stream_expires_at=generated_at + STREAM_TTL,
        checksum_sha256=checksum,
        classification=CLASSIFICATION,
        filter_scope=filter_scope,
        filename=profile_pdf_filename(profile),
    )
