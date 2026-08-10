"""File serving.

GET /files/{id} streams a stored blob through the app (works identically for
every storage backend). Profile photos require the authenticated user's centre
scope; same-origin ``<img src>`` requests carry the local session cookie. Today
sangat profile photos, sevadar documents and certificate scans are served.

Sevadar document and certificate evidence downloads use Plan 200 presentation
filenames (``SVD-{number}-{typecode}-v{NN}.{ext}``) via Content-Disposition.
Profile photos stay ``inline`` without a presentation name.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from starlette.background import BackgroundTask

from app.api.deps import CurrentAccess, SessionDep, assert_centre_access
from app.models.file import File
from app.services.files import open_file
from app.services.presentation_filenames import (
    content_disposition_attachment,
    resolve_sevadar_evidence_filename,
)

router = APIRouter(prefix="/files", tags=["files"])


@router.get("/{file_id}")
def serve_file(*, db: SessionDep, access: CurrentAccess, file_id: str) -> StreamingResponse:
    f = db.get(File, file_id)
    if f is None or f.deleted_at is not None or f.entity_type not in {"sangat", "sevadar"}:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")

    owner_centre: str | None = None
    if f.entity_type == "sangat":
        owner = db.execute(
            text(
                "SELECT centre_id FROM sangat "
                "WHERE id = :sangat_id AND deleted_at IS NULL "
                "AND (photo_file_id = :file_id OR photo_file_id = :source_file_id)"
            ),
            {
                "sangat_id": f.entity_id,
                "file_id": f.id,
                "source_file_id": f.source_file_id,
            },
        ).first()
        if owner is not None:
            owner_centre = owner[0]
    else:
        owner = db.execute(
            text(
                "SELECT m.centre_id FROM sevadar s "
                "JOIN sangat m ON m.id = s.sangat_id "
                "JOIN sevadar_document sd ON sd.sevadar_id = s.id AND sd.file_id = :file_id "
                "WHERE s.id = :sevadar_id AND s.deleted_at IS NULL AND m.deleted_at IS NULL "
                "AND sd.superseded_at IS NULL"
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
                    "WHERE s.id = :sevadar_id AND s.deleted_at IS NULL AND m.deleted_at IS NULL"
                ),
                {"sevadar_id": f.entity_id, "file_id": f.id},
            ).first()
        if owner is not None:
            owner_centre = owner[0]

    if owner_centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")

    required_permission = "sangat.read" if f.entity_type == "sangat" else "sevadar.read"
    if required_permission not in access.permissions_for(owner_centre):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires permission: {required_permission}",
        )
    assert_centre_access(access, owner_centre)

    stream, content_type = open_file(f)
    headers = {
        # Private + long-lived: the URL is immutable (UUID), a new photo gets a
        # new id, so caching is safe and avatars don't re-fetch every render.
        "Cache-Control": "private, max-age=86400",
        "Content-Disposition": "inline",
        "ETag": f'"{f.checksum or f.id}"',
    }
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
