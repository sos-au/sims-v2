"""Centre endpoints.

GET  /centres       — list all active centres
POST /centres       — create a new centre
GET  /centres/{id}  — get a single centre by id
"""

from fastapi import APIRouter, HTTPException, status
from sqlmodel import select

from app.api.deps import CurrentUser, SessionDep
from app.models.centre import Centre, CentreCreate, CentreRead

router = APIRouter(prefix="/centres", tags=["centres"])


@router.get("", response_model=list[CentreRead])
def list_centres(*, db: SessionDep, current_user: CurrentUser) -> list[CentreRead]:
    centres = db.exec(select(Centre).where(Centre.is_active == True).order_by(Centre.name)).all()
    return [CentreRead.model_validate(c, from_attributes=True) for c in centres]


@router.post("", response_model=CentreRead, status_code=status.HTTP_201_CREATED)
def create_centre(
    *, db: SessionDep, current_user: CurrentUser, body: CentreCreate
) -> CentreRead:
    centre = Centre(**body.model_dump(), created_by=current_user.id, updated_by=current_user.id)
    db.add(centre)
    db.commit()
    db.refresh(centre)
    return CentreRead.model_validate(centre, from_attributes=True)


@router.get("/{centre_id}", response_model=CentreRead)
def get_centre(
    *, db: SessionDep, current_user: CurrentUser, centre_id: str
) -> CentreRead:
    centre = db.get(Centre, centre_id)
    if centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")
    return CentreRead.model_validate(centre, from_attributes=True)
