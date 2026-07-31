"""File serving.

GET /files/{id} streams a stored blob through the app (works identically for
every storage backend). Profile photos require the authenticated user's centre
scope; same-origin ``<img src>`` requests carry the local session cookie. Today
member profile photos and sevadar documents are served.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import text

from app.api.deps import CurrentAccess, SessionDep, assert_centre_access
from app.models.file import File
from app.services.files import open_file

router = APIRouter(prefix="/files", tags=["files"])


@router.get("/{file_id}")
def serve_file(*, db: SessionDep, access: CurrentAccess, file_id: str) -> StreamingResponse:
    f = db.get(File, file_id)
    if f is None or f.deleted_at is not None or f.entity_type not in {"member", "sevadar"}:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")

    if f.entity_type == "member":
        owner = db.execute(
            text(
                "SELECT centre_id FROM member "
                "WHERE id = :member_id AND deleted_at IS NULL "
                "AND (photo_file_id = :file_id OR photo_file_id = :source_file_id)"
            ),
            {
                "member_id": f.entity_id,
                "file_id": f.id,
                "source_file_id": f.source_file_id,
            },
        ).first()
    else:
        owner = db.execute(
            text(
                "SELECT m.centre_id FROM sevadar s "
                "JOIN member m ON m.id = s.member_id "
                "JOIN sevadar_document sd ON sd.sevadar_id = s.id AND sd.file_id = :file_id "
                "WHERE s.id = :sevadar_id AND s.deleted_at IS NULL AND m.deleted_at IS NULL"
            ),
            {"sevadar_id": f.entity_id, "file_id": f.id},
        ).first()
    if owner is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
    required_permission = "member.read" if f.entity_type == "member" else "sevadar.read"
    if required_permission not in access.permissions_for(owner[0]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires permission: {required_permission}",
        )
    assert_centre_access(access, owner[0])

    stream, content_type = open_file(f)
    return StreamingResponse(
        stream,
        media_type=content_type,
        headers={
            # Private + long-lived: the URL is immutable (UUID), a new photo gets a
            # new id, so caching is safe and avatars don't re-fetch every render.
            "Cache-Control": "private, max-age=86400",
            "Content-Disposition": "inline",
            "ETag": f'"{f.checksum or f.id}"',
        },
    )
