"""ID-card register routes (Plan 08 Package 2a / Decision 021 register slice)."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    allowed_centre_ids_for_permission,
    require_permission,
)
from app.models.centre import Centre
from app.models.id_card import (
    CardBulkCommentRequest,
    CardCommentRequest,
    CardHistoryRead,
    CardLifecycleRequest,
    IdCard,
    IdCardBulkTransition,
    IdCardBulkTransitionResponse,
    IdCardDetail,
    IdCardEventSource,
    IdCardListResponse,
    IdCardStatus,
    IdCardTransition,
    PaperPrintRequest,
)
from app.models.qr_credential import QrCredential
from app.services import (
    audit_service,
    card_comments,
    card_history,
    card_revocation,
    id_card_badgy,
    id_card_paper_print,
)
from app.services import id_cards as id_card_service
from app.services.card_messages import CardSubject, refusal, render_problem
from app.services.id_card_paper_pdf import _generate_qr_image

router = APIRouter(prefix="/id-cards", tags=["id-cards"])


class IdCardListFilters(BaseModel):
    centre_id: str | None = Field(default=None, max_length=36)
    sevadar_id: str | None = Field(default=None, max_length=36)
    status: list[IdCardStatus] | None = Field(default=None, max_length=len(IdCardStatus))
    q: str | None = Field(default=None, max_length=100)
    limit: int = Field(default=100, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


@router.post(
    "/paper-print",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
            "description": "Paper-print ID-card PDF",
        }
    },
    dependencies=[Depends(require_permission("id_cards.print.pdf"))],
)
def paper_print(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: PaperPrintRequest,
) -> StreamingResponse:
    """Stream Paper Print (PDF) for new or unprinted register cards."""
    allowed_centre_ids_for_permission(access, "id_cards.print.pdf", body.centre_id)
    try:
        result = id_card_paper_print.render_paper_print(
            db,
            centre_id=body.centre_id,
            sevadar_ids=body.sevadar_ids,
            actor_id=current_user.id,
            require_photo=True,
            placeholder_sevadar_ids=body.placeholder_sevadar_ids,
            placeholder_reason=body.placeholder_reason,
            allow_placeholder=(
                "id_cards.placeholder_photo.approve" in access.permissions_for(body.centre_id)
            ),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=render_problem("Print as PDF", str(exc)),
        ) from exc
    headers = {
        "Content-Disposition": f'attachment; filename="{result.filename}"',
        "X-Id-Card-Batch-Number": result.batch.batch_number,
        "X-Id-Card-Output-Checksum": result.batch.output_checksum or "",
        "X-Id-Card-Item-Count": str(result.batch.item_count),
        "X-Id-Card-Skipped-Missing-Photo": str(result.skipped_missing_photo),
        "X-Id-Card-Placeholder-Count": str(result.placeholder_count),
        "Cache-Control": "no-store",
        "Pragma": "no-cache",
        "Expires": "0",
    }
    return StreamingResponse(
        iter([result.pdf_bytes]),
        media_type="application/pdf",
        headers=headers,
    )


@router.post(
    "/badgy-print",
    response_class=Response,
    responses={
        200: {
            "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}},
            "description": "Badgy workstation ZIP containing XLSX and card photos",
            "headers": {
                "X-Id-Card-Batch-Number": {"schema": {"type": "string"}},
                "X-Id-Card-Output-Checksum": {"schema": {"type": "string"}},
                "X-Id-Card-Item-Count": {"schema": {"type": "integer"}},
                "X-Id-Card-Skipped-Missing-Photo": {"schema": {"type": "integer"}},
                "X-Id-Card-Package-Password": {"schema": {"type": "string"}},
            },
        },
        404: {"description": "Centre or sevadar not found"},
        409: {"description": "Centre scope or live-card conflict"},
        413: {"description": "Selected photo data exceeds the batch limit"},
        422: {"description": "Invalid selection or missing approved template data"},
    },
    dependencies=[Depends(require_permission("id_cards.print.badgy"))],
)
def badgy_print(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: PaperPrintRequest,
) -> Response:
    """Download a Badgy workstation package without marking cards printed."""
    allowed_centre_ids_for_permission(access, "id_cards.print.badgy", body.centre_id)
    try:
        result = id_card_badgy.render_badgy_print(
            db,
            centre_id=body.centre_id,
            sevadar_ids=body.sevadar_ids,
            actor_id=current_user.id,
            require_photo=True,
            placeholder_sevadar_ids=body.placeholder_sevadar_ids,
            placeholder_reason=body.placeholder_reason,
            allow_placeholder=(
                "id_cards.placeholder_photo.approve" in access.permissions_for(body.centre_id)
            ),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=render_problem("Print for Badgy", str(exc)),
        ) from exc
    audit_service.record_registered(
        db,
        action="id_card.badgy_print.download",
        entity_type="id_card_batch",
        entity_id=result.batch_id,
        actor_id=current_user.id,
        centre_id=body.centre_id,
        field="output_checksum",
        old_value=None,
        new_value=result.checksum,
    )
    db.commit()
    headers = {
        "Content-Disposition": f'attachment; filename="{result.filename}"',
        "X-Id-Card-Batch-Number": result.batch_number,
        "X-Id-Card-Output-Checksum": result.checksum,
        "X-Id-Card-Item-Count": str(result.item_count),
        "X-Id-Card-Skipped-Missing-Photo": str(result.skipped_missing_photo),
        "X-Id-Card-Placeholder-Count": str(result.placeholder_count),
        "Cache-Control": "no-store",
        "Pragma": "no-cache",
        "Expires": "0",
    }
    if result.package_password:
        headers["X-Id-Card-Package-Password"] = result.package_password
    return Response(
        content=result.archive_bytes,
        media_type="application/zip",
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
    filters: Annotated[IdCardListFilters, Query()],
) -> IdCardListResponse:
    scoped = allowed_centre_ids_for_permission(access, "id_cards.read", filters.centre_id)
    allowed = None if scoped is None else set(scoped)
    return id_card_service.list_id_cards(
        db,
        allowed_centres=allowed,
        centre_id=filters.centre_id,
        sevadar_id=filters.sevadar_id,
        statuses=filters.status,
        # The ID Cards screen shows Active sevadars only; a profile sees all its own cards.
        active_sevadars_only=filters.sevadar_id is None,
        q=filters.q,
        limit=filters.limit,
        offset=filters.offset,
    )


class CardHistoryQuery(BaseModel):
    sevadar_id: str = Field(min_length=1, max_length=36)


@router.get("/history", response_model=CardHistoryRead)
def get_card_history(
    *,
    db: SessionDep,
    access: CurrentAccess,
    query: Annotated[CardHistoryQuery, Query()],
) -> CardHistoryRead:
    centre = card_history.sevadar_centre(db, query.sevadar_id)
    card_history.require_history_access(access, centre)
    return card_history.card_history(db, query.sevadar_id)


@router.post(
    "/bulk-transition",
    response_model=IdCardBulkTransitionResponse,
    dependencies=[Depends(require_permission("id_cards.write"))],
)
def bulk_transition_cards(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: IdCardBulkTransition,
) -> IdCardBulkTransitionResponse:
    unique_ids = list(dict.fromkeys(body.card_ids))
    cards = [db.get(IdCard, card_id) for card_id in unique_ids]
    if any(card is None for card in cards):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=refusal(
                id_card_service.action_for_status(body.to_status),
                "this ID card no longer exists"
                if len(unique_ids) == 1
                else "one of the selected cards no longer exists",
                "Refresh the page, then try again.",
            ),
        )
    valid_cards = [card for card in cards if card is not None]
    can_revoke = body.to_status == IdCardStatus.REVOKED
    for card in valid_cards:
        allowed_centre_ids_for_permission(access, "id_cards.write", card.centre_id)
        if can_revoke and "id_cards.revoke" not in access.permissions_for(card.centre_id):
            raise id_card_service.revoke_not_allowed()
    details = id_card_service.bulk_transition_id_cards(
        db,
        card_ids=unique_ids,
        body=IdCardTransition(
            to_status=body.to_status,
            reason=body.reason,
            handover=body.handover,
            print_format=body.print_format,
            reprint_reason_code=body.reprint_reason_code,
            reprint_reason=body.reprint_reason,
        ),
        actor_id=current_user.id,
        allow_revoke=can_revoke,
        source=IdCardEventSource.UI,
    )
    return IdCardBulkTransitionResponse(items=details)


@router.post(
    "/comments",
    response_model=IdCardBulkTransitionResponse,
    dependencies=[Depends(require_permission("id_cards.write"))],
)
def comment_on_cards(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: CardBulkCommentRequest,
) -> IdCardBulkTransitionResponse:
    details = card_comments.add_comments(
        db,
        access=access,
        card_ids=body.card_ids,
        comment=body.comment,
        actor_id=current_user.id,
    )
    return IdCardBulkTransitionResponse(items=details)


@router.post(
    "/{card_id}/comments",
    response_model=IdCardDetail,
    dependencies=[Depends(require_permission("id_cards.write"))],
)
def comment_on_card(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    card_id: str,
    body: CardCommentRequest,
) -> IdCardDetail:
    return card_comments.add_comments(
        db,
        access=access,
        card_ids=[card_id],
        comment=body.comment,
        actor_id=current_user.id,
    )[0]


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
    allowed_centre_ids_for_permission(access, "id_cards.read", detail.centre_id)
    return detail


def _require_qr_image_access(db: SessionDep, access: CurrentAccess, centre_id: str) -> None:
    if access.can_access_centre(centre_id) and "id_cards.read" in access.permissions_for(centre_id):
        return
    centre = db.get(Centre, centre_id)
    where = centre.name if centre else "this centre"
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=refusal(
            "Show QR code",
            f"your role does not allow you to see ID cards at {where}",
            "Ask your administrator for access, then try again.",
        ),
    )


@router.get(
    "/{card_id}/qr-image",
    response_class=Response,
    summary="Show the card's own QR code image",
    description=(
        "Returns the QR code image of the card's current QR code, whether or not the card "
        "has been printed. Needs `id_cards.read` at the card's centre. Every call writes an "
        "`id_card.qr_image.read` audit row. The response is never cached. Returns 404 when "
        "the card has no QR code."
    ),
    responses={
        200: {
            "content": {"image/png": {"schema": {"type": "string", "format": "binary"}}},
            "description": "QR code image of the card's current QR code",
        },
        403: {"description": "The role cannot see ID cards at the card's centre"},
        404: {"description": "Card not found, or the card has no QR code"},
    },
)
def get_card_qr_image(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    card_id: str,
) -> Response:
    detail = id_card_service.get_id_card_detail(db, card_id)
    _require_qr_image_access(db, access, detail.centre_id)
    subject = CardSubject(detail.sevadar_first_name, detail.sevadar_last_name, detail.card_id)
    credential = db.get(QrCredential, detail.qr_credential_id) if detail.qr_credential_id else None
    if credential is None or not credential.id_qr_code:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=refusal(
                "Show QR code",
                f"{subject.card} has no QR code yet",
                "Ask the system administrator to check this sevadar's card.",
            ),
        )
    payload = id_card_paper_print.qr_payload_from_snapshot(credential.id_qr_code)
    with TemporaryDirectory() as directory:
        path = Path(directory) / "qr.png"
        _generate_qr_image(payload, path)
        content = path.read_bytes()
    audit_service.record_registered(
        db,
        action="id_card.qr_image.read",
        entity_type="id_card",
        entity_id=detail.id,
        actor_id=current_user.id,
        centre_id=detail.centre_id,
        field="qr_image",
        old_value=None,
        new_value="read",
    )
    db.commit()
    return Response(
        content=content,
        media_type="image/png",
        headers={"Cache-Control": "no-store"},
    )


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
    allowed_centre_ids_for_permission(access, "id_cards.write", detail.centre_id)
    allow_revoke = "id_cards.revoke" in access.permissions_for(detail.centre_id)
    return id_card_service.transition_id_card(
        db,
        card_id=card_id,
        body=body,
        actor_id=current_user.id,
        allow_revoke=allow_revoke,
        source=IdCardEventSource.API,
    )


def _revoke_centre_check(
    db: SessionDep, access: CurrentAccess, card_id: str, *, button: str
) -> None:
    card = db.get(IdCard, card_id)
    if card is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=refusal(
                button, "this ID card no longer exists", "Refresh the page, then try again."
            ),
        )
    allowed_centre_ids(access, card.centre_id)
    if "id_cards.revoke" not in access.permissions_for(card.centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=refusal(
                button,
                "your role does not allow revoking, reinstating or reissuing cards",
                "Ask the system administrator to let your role do this, then try again.",
            ),
        )


@router.post(
    "/{card_id}/reinstate",
    response_model=IdCardDetail,
    dependencies=[Depends(require_permission("id_cards.revoke"))],
)
def reinstate_card(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    card_id: str,
    body: CardLifecycleRequest,
) -> IdCardDetail:
    _revoke_centre_check(db, access, card_id, button="Reinstate card")
    return card_revocation.reinstate_card(db, card_id=card_id, body=body, actor_id=current_user.id)


@router.post(
    "/{card_id}/issue-new",
    response_model=IdCardDetail,
    dependencies=[Depends(require_permission("id_cards.revoke"))],
)
def issue_new_card(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    card_id: str,
    body: CardLifecycleRequest,
) -> IdCardDetail:
    _revoke_centre_check(db, access, card_id, button="Issue new card")
    return card_revocation.issue_new_card(db, card_id=card_id, body=body, actor_id=current_user.id)
