"""ID-card register routes (Plan 08 Package 2a / Decision 021 register slice)."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids_for_permission,
    assert_centre_access,
    require_permission,
)
from app.models.id_card import (
    IdCardCreate,
    IdCardDetail,
    IdCardEventSource,
    IdCardListResponse,
    IdCardStatus,
    IdCardTransition,
    PaperPrintCandidateList,
    PaperPrintRequest,
)
from app.models.sevadar import Sevadar
from app.services import id_card_paper_print
from app.services import id_cards as id_card_service

router = APIRouter(prefix="/id-cards", tags=["id-cards"])


class IdCardReplaceBody(BaseModel):
    expires_at: date | None = None
    comments: str | None = None


class IdCardListFilters(BaseModel):
    centre_id: str | None = None
    sevadar_id: str | None = None
    status: IdCardStatus | None = None
    expires_before: date | None = None
    q: str | None = None
    limit: int = Field(default=100, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


class PaperPrintCandidateFilters(BaseModel):
    centre_id: str
    q: str | None = None
    limit: int = Field(default=100, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


@router.get(
    "/print-candidates",
    response_model=PaperPrintCandidateList,
    dependencies=[Depends(require_permission("id_cards.read"))],
)
def list_print_candidates(
    *,
    db: SessionDep,
    access: CurrentAccess,
    filters: Annotated[PaperPrintCandidateFilters, Depends()],
) -> PaperPrintCandidateList:
    assert_centre_access(access, filters.centre_id)
    return id_card_paper_print.list_paper_print_candidates(
        db,
        centre_id=filters.centre_id,
        q=filters.q,
        limit=filters.limit,
        offset=filters.offset,
    )


@router.post(
    "/paper-print",
    dependencies=[Depends(require_permission("id_cards.write"))],
)
def paper_print(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: PaperPrintRequest,
) -> StreamingResponse:
    """Stream Paper Print (PDF). Issues DRAFT register cards; does not mark PRINTED."""
    assert_centre_access(access, body.centre_id)
    result = id_card_paper_print.render_paper_print(
        db,
        centre_id=body.centre_id,
        sevadar_ids=body.sevadar_ids,
        actor_id=current_user.id,
        require_photo=body.require_photo,
    )
    headers = {
        "Content-Disposition": f'attachment; filename="{result.filename}"',
        "X-Id-Card-Batch-Id": result.batch.id,
        "X-Id-Card-Batch-Number": result.batch.batch_number,
        "X-Id-Card-Output-Checksum": result.batch.output_checksum or "",
        "X-Id-Card-Item-Count": str(result.batch.item_count),
        "X-Id-Card-Skipped-Missing-Photo": str(result.skipped_missing_photo),
    }
    return StreamingResponse(
        iter([result.pdf_bytes]),
        media_type="application/pdf",
        headers=headers,
    )


@router.get(
    "",
    response_model=IdCardListResponse,
    dependencies=[Depends(require_permission("id_cards.read"))],
)
def list_cards(
    *,
    db: SessionDep,
    access: CurrentAccess,
    filters: Annotated[IdCardListFilters, Depends()],
) -> IdCardListResponse:
    scoped = allowed_centre_ids_for_permission(access, "id_cards.read", filters.centre_id)
    allowed = None if scoped is None else set(scoped)
    return id_card_service.list_id_cards(
        db,
        allowed_centres=allowed,
        centre_id=filters.centre_id,
        sevadar_id=filters.sevadar_id,
        status_filter=filters.status,
        expires_before=filters.expires_before,
        q=filters.q,
        limit=filters.limit,
        offset=filters.offset,
    )


@router.post(
    "",
    response_model=IdCardDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("id_cards.write"))],
)
def issue_card(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: IdCardCreate,
) -> IdCardDetail:
    sevadar = db.get(Sevadar, body.sevadar_id)
    if sevadar is None or sevadar.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    centre_row = db.execute(
        text("SELECT centre_id FROM sangat WHERE id = :sid"),
        {"sid": sevadar.sangat_id},
    ).first()
    if centre_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    assert_centre_access(access, centre_row[0])
    return id_card_service.issue_id_card(
        db,
        body=body,
        actor_id=current_user.id,
        source=IdCardEventSource.API,
    )


@router.get(
    "/{card_id}",
    response_model=IdCardDetail,
    dependencies=[Depends(require_permission("id_cards.read"))],
)
def get_card(
    *,
    db: SessionDep,
    access: CurrentAccess,
    card_id: str,
) -> IdCardDetail:
    detail = id_card_service.get_id_card_detail(db, card_id)
    assert_centre_access(access, detail.centre_id)
    return detail


@router.post(
    "/{card_id}/transition",
    response_model=IdCardDetail,
    dependencies=[Depends(require_permission("id_cards.write"))],
)
def transition_card(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    card_id: str,
    body: IdCardTransition,
) -> IdCardDetail:
    detail = id_card_service.get_id_card_detail(db, card_id)
    assert_centre_access(access, detail.centre_id)
    allow_revoke = "id_cards.revoke" in access.all_permissions
    return id_card_service.transition_id_card(
        db,
        card_id=card_id,
        body=body,
        actor_id=current_user.id,
        allow_revoke=allow_revoke,
        source=IdCardEventSource.API,
    )


@router.post(
    "/{card_id}/replace",
    response_model=IdCardDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("id_cards.revoke"))],
)
def replace_card(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    card_id: str,
    body: IdCardReplaceBody | None = None,
) -> IdCardDetail:
    detail = id_card_service.get_id_card_detail(db, card_id)
    assert_centre_access(access, detail.centre_id)
    payload = body or IdCardReplaceBody()
    return id_card_service.replace_id_card(
        db,
        card_id=card_id,
        actor_id=current_user.id,
        expires_at=payload.expires_at,
        comments=payload.comments,
        source=IdCardEventSource.API,
    )
