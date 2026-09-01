"""Authorised permanent deletion endpoints for Sangat and Sevadar profiles."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_permission,
    require_privileged_permission,
)
from app.models.base import new_uuid
from app.models.person_deletion import (
    DeletionOperation,
    DeletionOperationStatus,
    DeletionType,
    PersonDeletionPreflight,
    PersonDeletionRequest,
    PersonDeletionResponse,
)
from app.models.role_enum import Role
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar
from app.services.person_deletion import (
    commit_person_deletion,
    preflight_person_deletion,
    purge_staged_files,
    retry_person_deletion_purge,
    stage_person_files,
)

router = APIRouter(prefix="/person-deletion", tags=["person-deletion"])
_ADMIN_ROLES = {Role.CENTRE_ADMIN.value, Role.NATIONAL_ADMIN.value}


def _subject_centre(db, subject_type: DeletionType, subject_id: str) -> str | None:
    subject = db.get(Sangat if subject_type is DeletionType.SANGAT else Sevadar, subject_id)
    if subject is None:
        return None
    if subject_type is DeletionType.SANGAT:
        return subject.centre_id
    sangat = db.get(Sangat, subject.sangat_id)
    return sangat.centre_id if sangat else None


def _authorise(access: CurrentAccess, centre_id: str | None) -> None:
    if not _ADMIN_ROLES.intersection(access.role_names):
        raise HTTPException(status_code=403, detail="Person deletion requires administrator access.")
    assert_centre_permission(access, "person.delete", centre_id)


def _preflight(
    db,
    access: CurrentAccess,
    current_user: CurrentUser,
    subject_type: DeletionType,
    subject_id: str,
    *,
    physical_card_returned: bool | None = None,
) -> PersonDeletionPreflight:
    centre_id = _subject_centre(db, subject_type, subject_id)
    _authorise(access, centre_id)
    return preflight_person_deletion(
        db,
        subject_type,
        subject_id,
        current_user.id,
        physical_card_returned=physical_card_returned,
    )


@router.get(
    "/sangat/{sangat_id}",
    response_model=PersonDeletionPreflight,
    dependencies=[Depends(require_privileged_permission("person.delete"))],
)
def preflight_sangat_deletion(
    *, db: SessionDep, access: CurrentAccess, current_user: CurrentUser, sangat_id: str
) -> PersonDeletionPreflight:
    return _preflight(db, access, current_user, DeletionType.SANGAT, sangat_id)


@router.get(
    "/sevadar/{sevadar_id}",
    response_model=PersonDeletionPreflight,
    dependencies=[Depends(require_privileged_permission("person.delete"))],
)
def preflight_sevadar_deletion(
    *, db: SessionDep, access: CurrentAccess, current_user: CurrentUser, sevadar_id: str
) -> PersonDeletionPreflight:
    return _preflight(db, access, current_user, DeletionType.SEVADAR, sevadar_id)


def _delete(
    db,
    access: CurrentAccess,
    current_user: CurrentUser,
    subject_type: DeletionType,
    subject_id: str,
    body: PersonDeletionRequest,
) -> PersonDeletionResponse:
    preflight = _preflight(
        db,
        access,
        current_user,
        subject_type,
        subject_id,
        physical_card_returned=body.physical_card_returned,
    )
    if preflight.blockers:
        raise HTTPException(
            status_code=409,
            detail={"preflight": preflight.model_dump(mode="json")},
        )
    missing = set(preflight.required_confirmations) - set(body.confirmations)
    if not body.confirmed or missing:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Deletion confirmations are required.",
                "required_confirmations": sorted(missing),
                "preflight": preflight.model_dump(mode="json"),
            },
        )
    operation_id = new_uuid()
    stage_person_files(db, subject_type, subject_id, operation_id)
    operation = db.get(DeletionOperation, operation_id)
    if operation is None:
        raise HTTPException(status_code=500, detail="Deletion staging failed")
    operation.actor_id = current_user.id
    operation.reason_code = body.reason_code
    db.add(operation)
    db.flush()
    try:
        commit_person_deletion(db, preflight, operation_id)
        purge_staged_files(operation_id, db)
    except Exception as exc:
        operation = db.get(DeletionOperation, operation_id)
        if operation and operation.status == DeletionOperationStatus.DB_COMMITTED_PENDING_PURGE:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"operation_id": operation_id, "status": operation.status.value, "retryable": True},
            ) from exc
        raise HTTPException(status_code=500, detail="Person deletion failed") from exc
    return PersonDeletionResponse(
        operation_id=operation_id,
        status=DeletionOperationStatus.COMPLETE,
        preflight=preflight,
    )


@router.post(
    "/sangat/{sangat_id}",
    response_model=PersonDeletionResponse,
    dependencies=[Depends(require_privileged_permission("person.delete"))],
)
def delete_sangat(
    *, db: SessionDep, access: CurrentAccess, current_user: CurrentUser, sangat_id: str, body: PersonDeletionRequest
) -> PersonDeletionResponse:
    return _delete(db, access, current_user, DeletionType.SANGAT, sangat_id, body)


@router.post(
    "/sevadar/{sevadar_id}",
    response_model=PersonDeletionResponse,
    dependencies=[Depends(require_privileged_permission("person.delete"))],
)
def delete_sevadar(
    *, db: SessionDep, access: CurrentAccess, current_user: CurrentUser, sevadar_id: str, body: PersonDeletionRequest
) -> PersonDeletionResponse:
    return _delete(db, access, current_user, DeletionType.SEVADAR, sevadar_id, body)


@router.post(
    "/operations/{operation_id}/retry",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_privileged_permission("person.delete"))],
)
def retry_deletion(
    *, db: SessionDep, access: CurrentAccess, current_user: CurrentUser, operation_id: str
) -> None:
    operation = db.get(DeletionOperation, operation_id)
    if operation is None:
        raise HTTPException(status_code=404, detail="Deletion operation not found")
    _authorise(access, operation.centre_id)
    try:
        retry_person_deletion_purge(operation_id, current_user.id, db)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
