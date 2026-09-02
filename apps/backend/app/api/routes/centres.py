"""Centre endpoints and centre catalogue setup."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids_for_permission,
    assert_centre_access,
    assert_centre_permission,
    require_permission,
)
from app.core.time import timezone_for_state
from app.models.centre import (
    Centre,
    CentreClassification,
    CentreCreate,
    CentreDeactivateRequest,
    CentreRead,
    CentreUpdate,
)
from app.services import audit_service, id_card_paper_print
from app.services.catalogue_scope import (
    clone_parent_catalogue,
    validate_centre_topology,
)
from app.services.centre_codes import generate_centre_code
from app.services.centre_topology import assert_can_deactivate

router = APIRouter(prefix="/centres", tags=["centres"])


@router.get(
    "",
    response_model=list[CentreRead],
    dependencies=[Depends(require_permission("centre.read", "centre.write"))],
)
def list_centres(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess
) -> list[CentreRead]:
    del current_user
    stmt = select(Centre).where(Centre.is_active == True)  # noqa: E712
    centre_permissions = {"centre.read", "centre.write"}
    global_permissions = centre_permissions & access.permissions_for(None)
    ids = None if global_permissions else sorted(access.centre_ids)
    if ids is not None:
        ids = [
            centre_id for centre_id in ids if centre_permissions & access.permissions_for(centre_id)
        ]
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
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, body: CentreCreate
) -> CentreRead:
    source_id = body.catalogue_source_centre_id
    if (
        body.hierarchy_role is not None
        and body.hierarchy_role.value == "PARENT"
        and "centre.write" not in access.permissions_for(None)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only national users can create parent centres.",
        )
    if body.parent_centre_id:
        allowed_centre_ids_for_permission(access, "centre.write", body.parent_centre_id)
    if body.hierarchy_role is not None and body.hierarchy_role.value == "PARENT" and not source_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A new parent centre requires an existing catalogue source.",
        )
    if source_id:
        allowed_centre_ids_for_permission(access, "centre.write", source_id)
    if (
        body.classification == CentreClassification.CONSTRUCTION_SITE
        and "centre.write" not in access.permissions_for(None)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only national users can create construction sites.",
        )
    validate_centre_topology(db, body.classification, body.hierarchy_role, body.parent_centre_id)
    values = body.model_dump(exclude={"catalogue_source_centre_id"})
    values["code"] = generate_centre_code(db, body.name)
    values["timezone"] = timezone_for_state(body.state)
    centre = Centre(**values, created_by=current_user.id, updated_by=current_user.id)
    db.add(centre)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        detail = str(exc.orig or exc).lower()
        if not any(
            marker in detail
            for marker in ("centre.code", "uq_centre_code", "centre_code_key", "duplicate key")
        ):
            raise
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A centre with this code already exists.",
        ) from exc
    if source_id:
        clone_parent_catalogue(db, source_id, centre.id, current_user.id)
    id_card_paper_print.create_default_template(db, centre_id=centre.id, actor_id=current_user.id)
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
    del current_user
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
        "classification": centre.classification,
        "hierarchy_role": centre.hierarchy_role,
        "parent_centre_id": centre.parent_centre_id,
        "timezone": centre.timezone,
        "street_address": centre.street_address,
        "suburb": centre.suburb,
        "postcode": centre.postcode,
        "is_active": centre.is_active,
        "notes": centre.notes,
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

    if "code" in updates:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Centre code is immutable after publication.",
        )

    if ("classification" in updates and updates["classification"] != centre.classification) or (
        "hierarchy_role" in updates and updates["hierarchy_role"] != centre.hierarchy_role
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Centre classification and hierarchy role are immutable after publication.",
        )

    candidate_classification = updates.get("classification", centre.classification)
    candidate_role = updates.get("hierarchy_role", centre.hierarchy_role)
    candidate_parent = updates.get("parent_centre_id", centre.parent_centre_id)
    candidate_active = updates.get("is_active", centre.is_active)
    validate_centre_topology(
        db,
        candidate_classification,
        candidate_role,
        candidate_parent,
        centre_id=centre.id,
        is_active=bool(candidate_active),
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
    if "state" in updates:
        updates["timezone"] = timezone_for_state(updates["state"])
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
