"""Sevadar endpoints.

GET  /sevadars       — list sevadars (filterable by status, centre_id)
POST /sevadars       — register a member as a sevadar
GET  /sevadars/{id}  — get a single sevadar record
"""

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUser, SessionDep
from app.models.sevadar import SevdarCreate, SevdarRead

router = APIRouter(prefix="/sevadars", tags=["sevadars"])


@router.get("", response_model=list[SevdarRead])
def list_sevadars(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    centre_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
) -> list[SevdarRead]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.post("", response_model=SevdarRead, status_code=status.HTTP_201_CREATED)
def create_sevadar(
    *, db: SessionDep, current_user: CurrentUser, body: SevdarCreate
) -> SevdarRead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.get("/{sevadar_id}", response_model=SevdarRead)
def get_sevadar(
    *, db: SessionDep, current_user: CurrentUser, sevadar_id: str
) -> SevdarRead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")
