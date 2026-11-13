"""Temporary attendance subject routes — Decision 022 gate slice."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field, model_validator

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_permission,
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
    event_id: str = Field(min_length=1, max_length=36)
    session_key: str = Field(min_length=1, max_length=128)


class TemporaryCheckInRequest(BaseModel):
    centre_id: str = Field(min_length=1, max_length=36)
    card_reference: str | None = Field(default=None, max_length=128)
    bearer_token: str | None = Field(default=None, min_length=16, max_length=128)
    event_id: str | None = Field(default=None, min_length=1, max_length=36)
    session_key: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def validate_bearer_scope(self) -> "TemporaryCheckInRequest":
        if self.bearer_token is not None and (self.event_id is None or self.session_key is None):
            raise ValueError("Bearer check-in requires event_id and session_key")
        if self.card_reference is not None and self.bearer_token is None:
            raise ValueError("Card check-in requires bearer_token")
        return self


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
    assert_centre_permission(access, "attendance.read", centre_id)
    include_sensitive = "attendance.import" in access.permissions_for(centre_id)
    return temp_service.list_temporary_subjects(
        db, centre_id=centre_id, include_sensitive=include_sensitive
    )


@router.post(
    "",
    response_model=TemporarySubjectRecord,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("attendance.import"))],
)
def create_temporary_subject(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: TemporarySubjectCreate,
) -> TemporarySubjectRecord:
    assert_centre_permission(access, "attendance.import", body.centre_id)
    return temp_service.create_temporary_subject(db, body=body, actor_id=current_user.id)


@router.post(
    "/{subject_id}/issue-card",
    response_model=TemporaryCardIssueResponse,
    dependencies=[Depends(require_permission("attendance.import"))],
)
def issue_temporary_card(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    subject_id: str,
    body: TemporaryCardIssueRequest,
) -> TemporaryCardIssueResponse:
    assert_centre_permission(access, "attendance.import", body.centre_id)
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
    assert_centre_permission(access, "attendance.read", body.centre_id)
    return temp_service.resolve_temporary_bearer(
        db,
        bearer_token=body.bearer_token,
        centre_id=body.centre_id,
        event_id=body.event_id,
        session_key=body.session_key,
        include_sensitive="attendance.import" in access.permissions_for(body.centre_id),
    )


@router.post(
    "/{subject_id}/check-in",
    response_model=TemporaryCheckInResponse,
    dependencies=[Depends(require_permission("attendance.import"))],
)
def check_in_temporary_subject(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    subject_id: str,
    body: TemporaryCheckInRequest,
) -> TemporaryCheckInResponse:
    assert_centre_permission(access, "attendance.import", body.centre_id)
    attendance_id = temp_service.check_in_temporary_subject(
        db,
        subject_id=subject_id,
        centre_id=body.centre_id,
        actor_id=current_user.id,
        card_reference=body.card_reference,
        bearer_token=body.bearer_token,
        event_id=body.event_id,
        session_key=body.session_key,
    )
    return TemporaryCheckInResponse(attendance_id=attendance_id)
