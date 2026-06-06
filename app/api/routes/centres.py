"""Centre endpoints.

GET  /centres       — list all active centres
POST /centres       — create a new centre
GET  /centres/{id}  — get a single centre by id
"""

from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUser, SessionDep
from app.models.centre import Centre, CentreCreate, CentreRead

router = APIRouter(prefix="/centres", tags=["centres"])


@router.get("", response_model=list[CentreRead])
def list_centres(*, db: SessionDep, current_user: CurrentUser) -> list[CentreRead]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.post("", response_model=CentreRead, status_code=status.HTTP_201_CREATED)
def create_centre(
    *, db: SessionDep, current_user: CurrentUser, body: CentreCreate
) -> CentreRead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.get("/{centre_id}", response_model=CentreRead)
def get_centre(
    *, db: SessionDep, current_user: CurrentUser, centre_id: str
) -> CentreRead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")
