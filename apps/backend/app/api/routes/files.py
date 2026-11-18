"""File serving.

GET /files/{id} streams a stored blob through the app (works identically for
every storage backend). Profile photos require the authenticated user's centre
scope and Sevadar read permission; same-origin ``<img src>`` requests carry the
local session cookie. Today Sevadar profile photos, household phone-tree forms,
sevadar documents and certificate scans are served.

Sevadar document and certificate evidence downloads use Plan 09b presentation
filenames (``SVD-{number}-{typecode}-v{NN}.{ext}``) via Content-Disposition.
Profile photos stay ``inline`` without a presentation name.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Path, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from starlette.background import BackgroundTask

from app.api.deps import CurrentAccess, CurrentUser, SessionDep, assert_centre_access
from app.core.time import utc_now
from app.models.file import File
from app.services.audit_service import record_registered
from app.services.files import open_file
from app.services.presentation_filenames import (
    content_disposition_attachment,
    resolve_sevadar_evidence_filename,
)

router = APIRouter(prefix="/files", tags=["files"])


def _resolve_photo_variant(db: SessionDep, file: File, variant: str) -> File:
    if (
        variant == "master"
        or file.variant != "master"
        or file.entity_type != "sevadar"
        or file.document_type != "profile_photo"
    ):
        return file
    derivative_id = db.execute(
        text(
            "SELECT id FROM file "
            "WHERE source_file_id = :source_file_id "
            "AND variant = :variant AND deleted_at IS NULL"
        ),
        {"source_file_id": file.id, "variant": variant},
    ).scalar()
    if derivative_id is None:
        return file
    derivative = db.get(File, derivative_id)
    return derivative if derivative is not None else file


def _qr_may_view_photo(
    db: SessionDep, access: CurrentAccess, sevadar_id: str, home_centre: str
) -> bool:
    """QR check-in confirms identity by photo, at the home centre or a placement centre."""
    now = utc_now()
    rows = db.execute(
        text(
            "SELECT centre_id FROM sevadar_operational_placement "
            "WHERE sevadar_id = :sid AND status = 'ACTIVE' "
            "AND valid_from <= :now AND (valid_to IS NULL OR valid_to > :now)"
        ),
        {"sid": sevadar_id, "now": now},
    ).all()
    centres = [home_centre, *(centre_id for (centre_id,) in rows)]
    return any(
        access.can_access_centre(centre_id) and "attendance.qr" in access.permissions_for(centre_id)
        for centre_id in centres
    )


def _is_profile_photo(db: SessionDep, file: File) -> bool:
    # Photos show on many screens; a row per view is noise. Variants carry their own
    # document_type, so they are matched through the master they derive from.
    if file.document_type == "profile_photo":
        return True
    if file.source_file_id is None:
        return False
    source = db.get(File, file.source_file_id)
    return source is not None and source.document_type == "profile_photo"


@router.get("/{file_id}")
def serve_file(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    file_id: str = Path(min_length=1, max_length=36),
    variant: Literal["master", "card_print", "profile", "thumbnail"] = Query(default="master"),
) -> StreamingResponse:
    requested = db.get(File, file_id)
    if (
        requested is None
        or requested.deleted_at is not None
        or requested.entity_type not in {"sevadar", "family"}
    ):
        _record_file_access(
            db,
            actor_id=current_user.id,
            file_id=file_id,
            action="file.read.denied",
            reason="not_found",
        )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
    f = _resolve_photo_variant(db, requested, variant)

    owner_centre: str | None = None
    owner_is_current_photo = False
    if f.entity_type == "sevadar":
        owner = db.execute(
            text(
                "SELECT m.centre_id FROM sevadar s "
                "JOIN sangat m ON m.id = s.sangat_id "
                "WHERE s.id = :sevadar_id "
                "AND (s.photo_file_id = :file_id OR s.photo_file_id = :source_file_id)"
            ),
            {
                "sevadar_id": f.entity_id,
                "file_id": f.id,
                "source_file_id": f.source_file_id,
            },
        ).first()
        owner_is_current_photo = owner is not None
        if owner is None:
            owner = db.execute(
                text(
                    "SELECT m.centre_id FROM sevadar s "
                    "JOIN sangat m ON m.id = s.sangat_id "
                    "JOIN sevadar_document sd ON sd.sevadar_id = s.id "
                    "AND sd.file_id = :file_id "
                    "WHERE s.id = :sevadar_id AND sd.superseded_at IS NULL"
                ),
                {"sevadar_id": f.entity_id, "file_id": f.id},
            ).first()
        if owner is None:
            owner = db.execute(
                text(
                    "SELECT m.centre_id FROM sevadar s "
                    "JOIN sangat m ON m.id = s.sangat_id "
                    "JOIN sevadar_certificate sc ON sc.sevadar_id = s.id "
                    "AND sc.file_id = :file_id "
                    "WHERE s.id = :sevadar_id"
                ),
                {"sevadar_id": f.entity_id, "file_id": f.id},
            ).first()
        if owner is not None:
            owner_centre = owner[0]
    else:
        owner = db.execute(
            text(
                "SELECT centre_id FROM family "
                "WHERE id = :family_id "
                "AND phone_tree_file_id IN (:file_id, :source_file_id) "
                "AND EXISTS (SELECT 1 FROM file current_file "
                "WHERE current_file.id = family.phone_tree_file_id "
                "AND current_file.deleted_at IS NULL)"
            ),
            {
                "family_id": f.entity_id,
                "file_id": f.id,
                "source_file_id": f.source_file_id,
            },
        ).first()
        if owner is not None:
            owner_centre = owner[0]

    if owner_centre is None:
        _record_file_access(
            db,
            actor_id=current_user.id,
            file_id=file_id,
            action="file.read.denied",
            reason="not_found",
        )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")

    required_permission = "sevadar.read" if f.entity_type == "sevadar" else "sangat.read"
    held = access.permissions_for(owner_centre)
    qr_photo_only = (
        required_permission not in held
        and owner_is_current_photo
        and f.variant in {"profile", "thumbnail"}
        and _qr_may_view_photo(db, access, f.entity_id, owner_centre)
    )
    if required_permission not in held and not qr_photo_only:
        _record_file_access(
            db,
            actor_id=current_user.id,
            file_id=file_id,
            action="file.read.denied",
            reason="missing_permission",
            centre_id=_audit_centre_id(access, owner_centre),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires permission: {required_permission}",
        )
    try:
        if not qr_photo_only:
            assert_centre_access(access, owner_centre)
    except HTTPException:
        _record_file_access(
            db,
            actor_id=current_user.id,
            file_id=file_id,
            action="file.read.denied",
            reason="outside_centre_scope",
        )
        raise

    try:
        stream, content_type = open_file(f)
    except Exception:
        _record_file_access(
            db,
            actor_id=current_user.id,
            file_id=file_id,
            action="file.read.failed",
            centre_id=_audit_centre_id(access, owner_centre),
            reason="storage_error",
        )
        raise
    if not _is_profile_photo(db, f):
        try:
            _record_file_access(
                db,
                actor_id=current_user.id,
                file_id=file_id,
                action="file.read",
                centre_id=_audit_centre_id(access, owner_centre),
                reason="allowed",
            )
        except Exception:
            stream.close()
            raise
    headers = {
        # Private + long-lived: the URL is immutable (UUID), a new photo gets a
        # new id, so caching is safe and avatars don't re-fetch every render.
        "Cache-Control": "private, max-age=86400",
        "Content-Disposition": "inline",
        "ETag": f'"{f.checksum or f.id}"',
    }
    if f.entity_type in {"family", "sevadar"}:
        headers["Cache-Control"] = "private, no-store"
        headers.pop("ETag", None)
    if f.entity_type == "sevadar":
        presentation = resolve_sevadar_evidence_filename(db, f)
        if presentation:
            # Always recompute presentation names; never let browsers keep an
            # old Content-Disposition filename from a prior response.
            headers["Cache-Control"] = "private, no-store"
            headers.pop("ETag", None)
            headers["Content-Disposition"] = content_disposition_attachment(presentation)

    return StreamingResponse(
        stream,
        media_type=content_type,
        background=BackgroundTask(stream.close),
        headers=headers,
    )


def _record_file_access(
    db: SessionDep,
    *,
    actor_id: str,
    file_id: str,
    action: str,
    reason: str,
    centre_id: str | None = None,
) -> None:
    recent_cutoff = utc_now() - timedelta(seconds=60)
    if db.execute(
        text(
            "SELECT 1 FROM audit_log "
            "WHERE action = :action AND entity_id = :entity_id "
            "AND created_by = :actor_id "
            "AND (centre_id = :centre_id OR (centre_id IS NULL AND :centre_id IS NULL)) "
            "AND reason = :reason AND created_at >= :cutoff LIMIT 1"
        ),
        {
            "action": action,
            "entity_id": file_id,
            "actor_id": actor_id,
            "centre_id": centre_id,
            "reason": reason,
            "cutoff": recent_cutoff.replace(tzinfo=None),
        },
    ).first():
        return
    record_registered(
        db,
        action=action,
        entity_type="file",
        entity_id=file_id,
        actor_id=actor_id,
        centre_id=centre_id,
        field="access_result",
        new_value={
            "file.read": "allowed",
            "file.read.denied": "denied",
            "file.read.failed": "failed",
        }[action],
        reason=reason,
    )
    db.commit()


def _audit_centre_id(access: CurrentAccess, centre_id: str) -> str | None:
    if access.is_national:
        return centre_id
    try:
        assert_centre_access(access, centre_id)
    except HTTPException:
        return None
    return centre_id
