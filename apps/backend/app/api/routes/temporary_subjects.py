"""Temporary attendance subject routes — Decision 022 gate slice."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_access,
    require_permission,
)
from app.models.attendance_intake import (
    TemporaryCardIssueRequest,
    TemporaryCardIssueResponse,
    TemporarySubjectCreate,
    TemporarySubjectListResponse,
    TemporarySubjectRecord,
)
from app.services import temporary_subject as temp_service

router = APIRouter(prefix="/temporary-subjects", tags=["temporary-subjects"])


class TemporaryBearerResolveRequest(BaseModel):
    bearer_token: str = Field(min_length=16, max_length=128)
    centre_id: str = Field(min_length=1, max_length=36)


class TemporaryCheckInRequest(BaseModel):
    centre_id: str = Field(min_length=1, max_length=36)
    card_reference: str | None = Field(default=None, max_length=128)


class TemporaryCheckInResponse(BaseModel):
    attendance_id: str


@router.get(
    "",
    response_model=TemporarySubjectListResponse,
    dependencies=[Depends(require_permission("attendance.read"))],
)
def list_temporary_subjects(
    *,
    db: SessionDep,
    access: CurrentAccess,
    centre_id: str,
) -> TemporarySubjectListResponse:
    assert_centre_access(access, centre_id)
    return temp_service.list_temporary_subjects(db, centre_id=centre_id)


@router.post(
    "",
    response_model=TemporarySubjectRecord,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("attendance.write"))],
)
def create_temporary_subject(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: TemporarySubjectCreate,
) -> TemporarySubjectRecord:
    assert_centre_access(access, body.centre_id)
    return temp_service.create_temporary_subject(db, body=body, actor_id=current_user.id)


@router.post(
    "/{subject_id}/issue-card",
    response_model=TemporaryCardIssueResponse,
    dependencies=[Depends(require_permission("attendance.write"))],
)
def issue_temporary_card(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    subject_id: str,
    body: TemporaryCardIssueRequest,
) -> TemporaryCardIssueResponse:
    assert_centre_access(access, body.centre_id)
    return temp_service.issue_temporary_card(
        db, subject_id=subject_id, body=body, actor_id=current_user.id
    )


@router.post(
    "/resolve-bearer",
    response_model=TemporarySubjectRecord,
    dependencies=[Depends(require_permission("attendance.read"))],
)
def resolve_temporary_bearer(
    *,
    db: SessionDep,
    access: CurrentAccess,
    body: TemporaryBearerResolveRequest,
) -> TemporarySubjectRecord:
    assert_centre_access(access, body.centre_id)
    return temp_service.resolve_temporary_bearer(
        db, bearer_token=body.bearer_token, centre_id=body.centre_id
    )


@router.post(
    "/{subject_id}/check-in",
    response_model=TemporaryCheckInResponse,
    dependencies=[Depends(require_permission("attendance.write"))],
)
def check_in_temporary_subject(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    subject_id: str,
    body: TemporaryCheckInRequest,
) -> TemporaryCheckInResponse:
    assert_centre_access(access, body.centre_id)
    attendance_id = temp_service.check_in_temporary_subject(
        db,
        subject_id=subject_id,
        centre_id=body.centre_id,
        actor_id=current_user.id,
        card_reference=body.card_reference,
    )
    return TemporaryCheckInResponse(attendance_id=attendance_id)
