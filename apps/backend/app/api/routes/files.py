"""File serving.

GET /files/{id} streams a stored blob through the app (works identically for
every storage backend). Capability-URL model: the id is an unguessable UUID, so
bytes are served without an auth challenge — an ``<img src>`` cannot send a
Bearer token, and avatars render constantly. The URL still routes through our
backend (not a public blob), so we can layer signed URLs / token-gating on later
without changing the URL shape. Today only member profile photos are served.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse

from app.api.deps import SessionDep
from app.models.file import File
from app.services.files import open_file

router = APIRouter(prefix="/files", tags=["files"])


@router.get("/{file_id}")
def serve_file(*, db: SessionDep, file_id: str) -> StreamingResponse:
    f = db.get(File, file_id)
    if f is None or f.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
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
