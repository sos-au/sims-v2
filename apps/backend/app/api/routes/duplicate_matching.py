"""Duplicate matching preview, thresholds and authoritative reviews."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import ConfigDict, Field
from sqlmodel import SQLModel

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_permission,
    require_permission,
)
from app.models.centre import Centre
from app.services import audit_service
from app.services.duplicate_matching import (
    effective_duplicate_threshold,
    global_duplicate_threshold,
    set_global_threshold,
)
from app.services.sangat_identity import (
    duplicate_candidate_payload,
    find_duplicate_candidates,
    record_duplicate_review,
)

router = APIRouter(prefix="/duplicate-matching", tags=["duplicate-matching"])


class DuplicateMatchRequest(SQLModel):
    model_config = ConfigDict(extra="forbid")
    centre_id: str = Field(min_length=1, max_length=36)
    first_name: str | None = None
    last_name: str | None = None
    name: str | None = None
    mobile: str | None = None
    email: str | None = None
    suburb: str | None = None
    emergency_contacts: list[dict[str, Any]] = Field(default_factory=list)
    exclude_sangat_id: str | None = None


class DuplicateThresholdRead(SQLModel):
    centre_id: str | None = None
    threshold: int
    source: str


class DuplicateThresholdUpdate(SQLModel):
    model_config = ConfigDict(extra="forbid")
    threshold: int = Field(ge=0, le=100)


class DuplicateReviewRequest(SQLModel):
    model_config = ConfigDict(extra="forbid")
    centre_id: str
    candidate_ids: list[str]
    candidate_scores: dict[str, int] = Field(default_factory=dict)
    score: int = Field(ge=0, le=100)
    action: Literal["USE_EXISTING", "CREATE_SEPARATE"]
    field_decisions: dict[str, Any] = Field(default_factory=dict)
    result_sangat_id: str | None = None
    linked_sangat_id: str | None = None


@router.post(
    "/candidates",
    response_model=list[dict[str, Any]],
    dependencies=[Depends(require_permission("sangat.read"))],
)
def candidates(
    *,
    db: SessionDep,
    access: CurrentAccess,
    body: DuplicateMatchRequest,
) -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []
    assert_centre_permission(access, "sangat.write", body.centre_id)
    result = find_duplicate_candidates(
        db,
        body.model_dump(exclude={"centre_id", "exclude_sangat_id"}),
        exclude_sangat_id=body.exclude_sangat_id,
    )
    for item in result:
        payloads.append(
            duplicate_candidate_payload(
                item,
                redact_personal=not access.is_national and item.centre_id != body.centre_id,
            )
        )
    return payloads


@router.get(
    "/threshold",
    response_model=DuplicateThresholdRead,
    dependencies=[Depends(require_permission("sangat.read"))],
)
def read_threshold(
    *,
    db: SessionDep,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
) -> DuplicateThresholdRead:
    if centre_id is None:
        if not access.is_national:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Centre is required")
        return DuplicateThresholdRead(threshold=global_duplicate_threshold(db), source="global")
    assert_centre_permission(access, "sangat.read", centre_id)
    centre = db.get(Centre, centre_id)
    if centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")
    threshold = effective_duplicate_threshold(db, centre_id)
    source = "centre" if centre.duplicate_match_threshold is not None else "global"
    return DuplicateThresholdRead(centre_id=centre_id, threshold=threshold, source=source)


@router.put(
    "/threshold/global",
    response_model=DuplicateThresholdRead,
    dependencies=[Depends(require_permission("sangat.write"))],
)
def update_global_threshold(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: DuplicateThresholdUpdate,
) -> DuplicateThresholdRead:
    if not access.is_national:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="National Admin scope required"
        )
    old = global_duplicate_threshold(db)
    try:
        set_global_threshold(db, body.threshold, actor_id=current_user.id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    audit_service.record_registered(
        db,
        action="duplicate_match_threshold.update",
        entity_type="system_setting",
        entity_id="duplicate_match_threshold",
        actor_id=current_user.id,
        field="threshold",
        old_value=old,
        new_value=body.threshold,
        reason="global",
    )
    db.commit()
    return DuplicateThresholdRead(threshold=body.threshold, source="global")


@router.put(
    "/threshold/centres/{centre_id}",
    response_model=DuplicateThresholdRead,
    dependencies=[Depends(require_permission("sangat.write"))],
)
def update_centre_threshold(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str,
    body: DuplicateThresholdUpdate,
) -> DuplicateThresholdRead:
    assert_centre_permission(access, "sangat.write", centre_id)
    if not 0 <= body.threshold <= 100:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="threshold must be between 0 and 100",
        )
    centre = db.get(Centre, centre_id)
    if centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")
    old = effective_duplicate_threshold(db, centre_id)
    centre.duplicate_match_threshold = body.threshold
    centre.updated_by = current_user.id
    audit_service.record_registered(
        db,
        action="duplicate_match_threshold.update",
        entity_type="centre",
        entity_id=centre_id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="threshold",
        old_value=old,
        new_value=body.threshold,
        reason="centre",
    )
    db.commit()
    return DuplicateThresholdRead(centre_id=centre_id, threshold=body.threshold, source="centre")


@router.post(
    "/reviews",
    response_model=dict[str, Any],
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("sangat.write"))],
)
def create_review(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: DuplicateReviewRequest,
) -> dict[str, Any]:
    assert_centre_permission(access, "sangat.write", body.centre_id)
    try:
        review = record_duplicate_review(db, body.model_dump(), actor_id=current_user.id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    audit_service.record_registered(
        db,
        action="duplicate_review.record",
        entity_type="duplicate_review",
        entity_id=review.id,
        actor_id=current_user.id,
        centre_id=body.centre_id,
        field="decision",
        old_value=None,
        new_value=body.action,
    )
    db.commit()
    return {
        "id": review.id,
        "candidate_ids": review.candidate_ids,
        "candidate_scores": review.candidate_scores,
        "score": review.score,
        "action": review.action,
        "field_decisions": review.field_decisions,
        "result_sangat_id": review.result_sangat_id,
    }
