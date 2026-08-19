"""Centre endpoints.

GET  /centres       — list all active centres
POST /centres       — create a new centre
GET  /centres/{id}  — get a single centre by id
PATCH /centres/{id} — update centre reference data
POST /centres/{id}/deactivate — deactivate a centre without deleting history
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    allowed_centre_ids_for_permission,
    assert_centre_access,
    assert_centre_permission,
    require_permission,
)
from app.models.centre import (
    Centre,
    CentreCreate,
    CentreDeactivateRequest,
    CentreRead,
    CentreType,
    CentreUpdate,
)
from app.services import audit_service, id_card_paper_print
from app.services.centre_topology import assert_can_deactivate, validate_parent_assignment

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
def create_centre(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: CentreCreate,
) -> CentreRead:
    if body.parent_centre_id:
        allowed_centre_ids_for_permission(access, "centre.write", body.parent_centre_id)
    validate_parent_assignment(
        db,
        centre_id=None,
        centre_type=body.centre_type,
        parent_centre_id=body.parent_centre_id,
        is_active=True,
    )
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


def _centre_values(centre: Centre) -> dict[str, object]:
    return {
        "name": centre.name,
        "code": centre.code,
        "state": centre.state,
        "centre_type": centre.centre_type,
        "parent_centre_id": centre.parent_centre_id,
        "timezone": centre.timezone,
        "street_address": centre.street_address,
        "suburb": centre.suburb,
        "postcode": centre.postcode,
        "is_active": centre.is_active,
    }


def _update_centre(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str,
    updates: dict[str, object],
    reason: str,
) -> CentreRead:
    assert_centre_permission(access, "centre.write", centre_id)
    centre = db.get(Centre, centre_id)
    if centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")

    candidate_type = updates.get("centre_type", centre.centre_type)
    candidate_parent = updates.get("parent_centre_id", centre.parent_centre_id)
    candidate_active = updates.get("is_active", centre.is_active)
    assert isinstance(candidate_type, CentreType)
    assert isinstance(candidate_active, bool)
    validate_parent_assignment(
        db,
        centre_id=centre.id,
        centre_type=candidate_type,
        parent_centre_id=candidate_parent,
        is_active=candidate_active,
    )
    if candidate_parent and candidate_parent != centre.parent_centre_id:
        allowed_centre_ids_for_permission(access, "centre.write", candidate_parent)
    if centre.is_active and not candidate_active:
        assert_can_deactivate(db, centre)

    before = _centre_values(centre)
    for field, value in updates.items():
        setattr(centre, field, value)
    centre.updated_by = current_user.id
    centre.topology_version += 1
    db.add(centre)
    audit_service.record_field_changes(
        db,
        entity_type="centre",
        entity_id=centre.id,
        actor_id=current_user.id,
        centre_id=centre.id,
        before=before,
        after=_centre_values(centre),
        action="centre.deactivate" if not candidate_active else "centre.update",
    )
    if not candidate_active:
        audit_service.record_registered(
            db,
            action="centre.deactivate",
            entity_type="centre",
            entity_id=centre.id,
            actor_id=current_user.id,
            centre_id=centre.id,
            field="is_active",
            old_value=True,
            new_value=False,
            reason=reason,
        )
    db.commit()
    db.refresh(centre)
    return CentreRead.model_validate(centre, from_attributes=True)


@router.patch(
    "/{centre_id}",
    response_model=CentreRead,
    dependencies=[Depends(require_permission("centre.write"))],
)
def update_centre(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str,
    body: CentreUpdate,
) -> CentreRead:
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one centre field is required.",
        )
    return _update_centre(
        db=db,
        current_user=current_user,
        access=access,
        centre_id=centre_id,
        updates=updates,
        reason="centre.update",
    )


@router.post(
    "/{centre_id}/deactivate",
    response_model=CentreRead,
    dependencies=[Depends(require_permission("centre.write"))],
)
def deactivate_centre(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str,
    body: CentreDeactivateRequest,
) -> CentreRead:
    return _update_centre(
        db=db,
        current_user=current_user,
        access=access,
        centre_id=centre_id,
        updates={"is_active": False},
        reason=body.reason,
    )
