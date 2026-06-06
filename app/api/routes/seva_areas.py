"""SevaArea endpoints.

GET /seva-areas  — return the full tree (depth=0 categories with nested children)
"""

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUser, SessionDep
from app.models.seva_area import SevaAreaRead

router = APIRouter(prefix="/seva-areas", tags=["seva-areas"])


@router.get("", response_model=list[SevaAreaRead])
def list_seva_areas(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    event_type_id: str | None = Query(default=None),
    flat: bool = Query(default=False, description="Return flat list instead of nested tree"),
) -> list[SevaAreaRead]:
    """Return seva area tree.  Top-level nodes (depth=0) contain nested children."""
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")
