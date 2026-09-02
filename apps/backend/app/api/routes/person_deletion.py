"""Authorised permanent deletion endpoints for Sangat and Sevadar profiles."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_permission,
    require_privileged_permission,
)
from app.models.base import new_uuid
from app.models.duplicate_review import DuplicateReview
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
    restore_staged_files,
    retry_person_deletion_purge,
    stage_person_files,
)

router = APIRouter(prefix="/person-deletion", tags=["person-deletion"])


class ReviewResolution(BaseModel):
    model_config = {"extra": "forbid"}
    action: Literal["PERSON_DELETE_REVIEW_RESOLVED", "PERSON_DELETE_APPROVED"]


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
        raise HTTPException(
            status_code=403, detail="Person deletion requires administrator access."
        )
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
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    sangat_id: str,
    physical_card_returned: bool | None = Query(default=None),
) -> PersonDeletionPreflight:
    return _preflight(
        db,
        access,
        current_user,
        DeletionType.SANGAT,
        sangat_id,
        physical_card_returned=physical_card_returned,
    )


@router.get(
    "/sevadar/{sevadar_id}",
    response_model=PersonDeletionPreflight,
    dependencies=[Depends(require_privileged_permission("person.delete"))],
)
def preflight_sevadar_deletion(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    sevadar_id: str,
    physical_card_returned: bool | None = Query(default=None),
) -> PersonDeletionPreflight:
    return _preflight(
        db,
        access,
        current_user,
        DeletionType.SEVADAR,
        sevadar_id,
        physical_card_returned=physical_card_returned,
    )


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
    operation = DeletionOperation(
        id=operation_id,
        status=DeletionOperationStatus.STAGED,
        deletion_type=subject_type,
        centre_id=preflight.centre_id,
        actor_id=current_user.id,
        reason_code=body.reason_code.value if body.reason_code else None,
        grouped_counts=preflight.counts,
        staged_keys=[],
    )
    db.add(operation)
    db.commit()
    try:
        stage_person_files(db, subject_type, subject_id, operation_id)
        commit_person_deletion(db, preflight, operation_id)
        purge_staged_files(operation_id, db)
    except Exception as exc:
        db.rollback()
        operation = db.get(DeletionOperation, operation_id)
        if operation and operation.status == DeletionOperationStatus.DB_COMMITTED_PENDING_PURGE:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "operation_id": operation_id,
                    "status": operation.status.value,
                    "retryable": True,
                },
            ) from exc
        try:
            restore_staged_files(operation_id, db)
        except Exception as restore_exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "operation_id": operation_id,
                    "status": DeletionOperationStatus.STAGED.value,
                    "retryable": True,
                },
            ) from restore_exc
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
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    sangat_id: str,
    body: PersonDeletionRequest,
) -> PersonDeletionResponse:
    return _delete(db, access, current_user, DeletionType.SANGAT, sangat_id, body)


@router.post(
    "/sevadar/{sevadar_id}",
    response_model=PersonDeletionResponse,
    dependencies=[Depends(require_privileged_permission("person.delete"))],
)
def delete_sevadar(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    sevadar_id: str,
    body: PersonDeletionRequest,
) -> PersonDeletionResponse:
    return _delete(db, access, current_user, DeletionType.SEVADAR, sevadar_id, body)


@router.post(
    "/reviews/{review_id}/resolve",
    dependencies=[Depends(require_privileged_permission("person.delete"))],
)
def resolve_deletion_review(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    review_id: str,
    body: ReviewResolution,
) -> dict[str, str]:
    if not access.is_national:
        raise HTTPException(status_code=403, detail="National Admin scope required.")
    review = db.get(DuplicateReview, review_id)
    if review is None or review.linked_sangat_id is None:
        raise HTTPException(status_code=404, detail="Deletion review not found.")
    if review.action != "PERSON_DELETE_REVIEW_REQUIRED":
        raise HTTPException(
            status_code=409, detail="Deletion review is already resolved or not a deletion handoff."
        )
    metadata = review.field_decisions or {}
    try:
        subject_type = DeletionType(metadata["person_delete_subject_type"])
        subject_id = str(metadata["person_delete_subject_id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=409, detail="Deletion review subject is invalid.") from exc
    if _subject_centre(db, subject_type, subject_id) != review.centre_id:
        raise HTTPException(status_code=409, detail="Deletion review subject is invalid.")
    subject = db.get(Sangat if subject_type is DeletionType.SANGAT else Sevadar, subject_id)
    linked_id = (
        subject_id
        if subject_type is DeletionType.SANGAT
        else (subject.sangat_id if subject else None)
    )
    if linked_id != review.linked_sangat_id:
        raise HTTPException(status_code=409, detail="Deletion review subject is invalid.")
    review.action = body.action
    review.updated_by = current_user.id
    db.add(review)
    db.commit()
    return {"review_request_id": review.id, "status": "RESOLVED", "action": review.action}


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
