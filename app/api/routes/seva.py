"""Seva (assignment) endpoints.

GET  /seva       — list seva assignments (filterable by sevadar_id, event_id, seva_area_id)
POST /seva       — create a seva assignment
GET  /seva/{id}  — get a single seva record
"""

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUser, SessionDep
from app.models.seva import SevaCreate, SevaRead

router = APIRouter(prefix="/seva", tags=["seva"])


@router.get("", response_model=list[SevaRead])
def list_seva(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    sevadar_id: str | None = Query(default=None),
    event_id: str | None = Query(default=None),
    seva_area_id: str | None = Query(default=None),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
) -> list[SevaRead]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.post("", response_model=SevaRead, status_code=status.HTTP_201_CREATED)
def create_seva(
    *, db: SessionDep, current_user: CurrentUser, body: SevaCreate
) -> SevaRead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.get("/{seva_id}", response_model=SevaRead)
def get_seva(
    *, db: SessionDep, current_user: CurrentUser, seva_id: str
) -> SevaRead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")
