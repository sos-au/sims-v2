"""Centre endpoints.

GET  /centres       — list all active centres
POST /centres       — create a new centre
GET  /centres/{id}  — get a single centre by id
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    assert_centre_access,
    require_permission,
)
from app.models.centre import Centre, CentreCreate, CentreRead
from app.services import audit_service, id_card_paper_print

router = APIRouter(prefix="/centres", tags=["centres"])


@router.get(
    "",
    response_model=list[CentreRead],
    dependencies=[Depends(require_permission("centre.read"))],
)
def list_centres(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess
) -> list[CentreRead]:
    stmt = select(Centre).where(Centre.is_active == True)  # noqa: E712
    # Scope the centre list to the centres the user holds a role in (national
    # users see every centre). Drives the centre switcher, so this is the
    # primary place a non-national user's world is bounded.
    ids = allowed_centre_ids(access)
    if ids is not None:
        if not ids:
            return []
        stmt = stmt.where(Centre.id.in_(ids))
    centres = db.exec(stmt.order_by(Centre.name)).all()
    return [CentreRead.model_validate(c, from_attributes=True) for c in centres]


@router.post(
    "",
    response_model=CentreRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("centre.write"))],
)
def create_centre(*, db: SessionDep, current_user: CurrentUser, body: CentreCreate) -> CentreRead:
    centre = Centre(**body.model_dump(), created_by=current_user.id, updated_by=current_user.id)
    db.add(centre)
    db.flush()
    id_card_paper_print.create_default_template(
        db,
        centre_id=centre.id,
        actor_id=current_user.id,
    )
    audit_service.record_registered(
        db,
        action="centre.create",
        entity_type="centre",
        entity_id=centre.id,
        actor_id=current_user.id,
        centre_id=centre.id,
        field="code",
        old_value=None,
        new_value=centre.code,
    )
    db.commit()
    db.refresh(centre)
    return CentreRead.model_validate(centre, from_attributes=True)


@router.get(
    "/{centre_id}",
    response_model=CentreRead,
    dependencies=[Depends(require_permission("centre.read"))],
)
def get_centre(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, centre_id: str
) -> CentreRead:
    assert_centre_access(access, centre_id)
    centre = db.get(Centre, centre_id)
    if centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")
    return CentreRead.model_validate(centre, from_attributes=True)
