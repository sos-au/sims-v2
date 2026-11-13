"""Approvers decide queued manual attendance; settings hold the review limits."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlmodel import select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids_for_permission,
    require_permission,
)
from app.models.attendance_review import (
    AttendanceReviewApprove,
    AttendanceReviewBulkApprove,
    AttendanceReviewBulkResponse,
    AttendanceReviewBulkResult,
    AttendanceReviewCount,
    AttendanceReviewEntry,
    AttendanceReviewEntryRead,
    AttendanceReviewPage,
    AttendanceReviewReject,
    AttendanceReviewSettingsBody,
    ReviewRoute,
)
from app.services import attendance_review as review
from app.services.attendance_review import submitter_view
from app.services.card_messages import refusal

router = APIRouter(prefix="/attendance/review-entries", tags=["attendance"])
settings_router = APIRouter(prefix="/attendance/review-settings", tags=["attendance"])

APPROVE = "attendance.approve"
MANUAL = "attendance.manual"
PAGE_MAX = 100
PAGE_DEFAULT = 50


def _read(
    entry: AttendanceReviewEntry,
    duplicate: bool = False,
    names: dict[str, str | None] | None = None,
    approver_view: bool = True,
) -> AttendanceReviewEntryRead:
    payload = AttendanceReviewEntryRead.model_validate(entry, from_attributes=True)
    payload.possible_duplicate = duplicate
    for field, value in (names or {}).items():
        setattr(payload, field, value)
    return payload if approver_view else submitter_view(payload)


@router.get(
    "",
    dependencies=[Depends(require_permission(APPROVE, MANUAL))],
)
def list_review_entries(
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    view: Annotated[Literal["waiting", "mine"], Query()] = "waiting",
    centre_id: Annotated[str | None, Query(max_length=36)] = None,
    limit: Annotated[int, Query(ge=1, le=PAGE_MAX)] = PAGE_DEFAULT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AttendanceReviewPage:
    if view == "waiting":
        clauses = review.waiting_filter(
            allowed_centre_ids_for_permission(access, APPROVE, centre_id),
            exclude_user_id=current_user.id,
        )
    else:
        if MANUAL not in access.all_permissions:
            raise HTTPException(
                status_code=403,
                detail=refusal(
                    "Show your sent entries",
                    "your role cannot record manual attendance",
                    "Ask an administrator to give you that permission.",
                ),
            )
        clauses = [
            AttendanceReviewEntry.requested_by == current_user.id,
            AttendanceReviewEntry.route == ReviewRoute.QUEUED.value,
        ]
    entries, total = review.list_entries(
        db, clauses=clauses, newest_first=view == "mine", limit=limit, offset=offset
    )
    flags = review.duplicate_flags(db, entries) if view == "waiting" else {}
    names = review.display_fields(db, entries)
    return AttendanceReviewPage(
        items=[
            _read(
                entry,
                flags.get(entry.id, False),
                names.get(entry.id),
                approver_view=view == "waiting",
            )
            for entry in entries
        ],
        total=total,
    )


@router.get("/count", dependencies=[Depends(require_permission(APPROVE, MANUAL))])
def count_waiting(
    db: SessionDep, current_user: CurrentUser, access: CurrentAccess
) -> AttendanceReviewCount:
    queue_on = review.review_settings(db).queue_on
    if APPROVE not in access.all_permissions:
        return AttendanceReviewCount(waiting=0, queue_on=queue_on)
    centre_ids = allowed_centre_ids_for_permission(access, APPROVE)
    clauses = review.waiting_filter(centre_ids, exclude_user_id=current_user.id)
    total = db.exec(select(func.count()).select_from(AttendanceReviewEntry).where(*clauses)).one()
    return AttendanceReviewCount(waiting=int(total), queue_on=queue_on)


@router.post("/approve", dependencies=[Depends(require_permission(APPROVE))])
def approve_many(
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: AttendanceReviewBulkApprove,
) -> AttendanceReviewBulkResponse:
    outcomes = review.bulk_approve(
        db,
        items=[(item.id, item.row_version) for item in body.items],
        actor_id=current_user.id,
        access=access,
    )
    db.commit()
    return AttendanceReviewBulkResponse(
        results=[
            AttendanceReviewBulkResult(id=entry_id, ok=message is None, message=message)
            for entry_id, message in outcomes
        ]
    )


@router.post("/{entry_id}/approve", dependencies=[Depends(require_permission(APPROVE))])
def approve_review_entry(
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    entry_id: str,
    body: AttendanceReviewApprove,
) -> AttendanceReviewEntryRead:
    entry = review.approve_entry(
        db,
        entry_id=entry_id,
        expected_row_version=body.row_version,
        actor_id=current_user.id,
        access=access,
        note=body.note,
        share_note=body.share_note,
    )
    db.commit()
    db.refresh(entry)
    return _read(entry, names=review.display_fields(db, [entry]).get(entry.id))


@router.post("/{entry_id}/reject", dependencies=[Depends(require_permission(APPROVE))])
def reject_review_entry(
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    entry_id: str,
    body: AttendanceReviewReject,
) -> AttendanceReviewEntryRead:
    entry = review.reject_entry(
        db,
        entry_id=entry_id,
        expected_row_version=body.row_version,
        actor_id=current_user.id,
        access=access,
        note=body.note,
        share_note=body.share_note,
    )
    db.commit()
    db.refresh(entry)
    return _read(entry, names=review.display_fields(db, [entry]).get(entry.id))


def _settings_body(settings: review.ReviewSettings) -> AttendanceReviewSettingsBody:
    return AttendanceReviewSettingsBody(
        max_days_back=settings.max_days_back,
        max_days_back_enabled=settings.max_days_back_enabled,
        max_entries_per_day=settings.max_entries_per_day,
        max_entries_per_day_enabled=settings.max_entries_per_day_enabled,
    )


@settings_router.get(
    "",
    dependencies=[Depends(require_permission(APPROVE, "role.manage"))],
)
def get_review_settings(db: SessionDep) -> AttendanceReviewSettingsBody:
    return _settings_body(review.review_settings(db))


@settings_router.put("", dependencies=[Depends(require_permission("role.manage"))])
def put_review_settings(
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: AttendanceReviewSettingsBody,
) -> AttendanceReviewSettingsBody:
    if "role.manage" not in access.permissions_for(None):
        raise HTTPException(
            status_code=403,
            detail=refusal(
                "Change the approval limits",
                "only a national administrator can change them",
                "Ask a national administrator to make the change.",
            ),
        )
    stored = review.set_review_settings(
        db,
        max_days_back=body.max_days_back,
        max_days_back_enabled=body.max_days_back_enabled,
        max_entries_per_day=body.max_entries_per_day,
        max_entries_per_day_enabled=body.max_entries_per_day_enabled,
        actor_id=current_user.id,
    )
    db.commit()
    return _settings_body(stored)
