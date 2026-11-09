"""ID-card register routes (Plan 08 Package 2a / Decision 021 register slice)."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlmodel import select

from app.api.deps import (
    CurrentAccess,
    CurrentAuthSession,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    allowed_centre_ids_for_permission,
    require_permission,
    require_totp_assurance,
)
from app.models.centre import Centre
from app.models.id_card import (
    CardBulkCommentRequest,
    CardCommentRequest,
    CardHistoryRead,
    CardLifecycleRequest,
    IdCard,
    IdCardBatch,
    IdCardBatchItem,
    IdCardBulkTransition,
    IdCardBulkTransitionResponse,
    IdCardDetail,
    IdCardEventSource,
    IdCardListResponse,
    IdCardStatus,
    IdCardTransition,
    PaperPrintRequest,
)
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
from app.services.export_presentation import public_export_headers
from app.services.id_card_list_export import (
    build_id_card_list_export,
    freeze_filter_scope,
    record_export_denied,
)
from app.services.id_card_paper_pdf import _generate_qr_image

router = APIRouter(prefix="/id-cards", tags=["id-cards"])


class IdCardListFilters(BaseModel):
    centre_id: str | None = Field(default=None, max_length=36)
    sevadar_id: str | None = Field(default=None, max_length=36)
    status: list[IdCardStatus] | None = Field(default=None, max_length=len(IdCardStatus))
    q: str | None = Field(default=None, max_length=100)
    limit: int = Field(default=100, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


class IdCardExportFilters(BaseModel):
    centre_id: str | None = Field(default=None, max_length=36)
    sevadar_id: str | None = Field(default=None, max_length=36)
    status: list[IdCardStatus] | None = Field(default=None, max_length=len(IdCardStatus))
    q: str | None = Field(default=None, max_length=100)
    limit: int = Field(default=10000, ge=1, le=10000)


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


@router.get(
    "/export",
    responses={
        200: {
            "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}},
            "description": "CSV ID-card register changelist export",
        }
    },
)
def export_id_cards_csv(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    filters: Annotated[IdCardExportFilters, Query()],
) -> Response:
    """Export ID-card register rows matching list filters (Spec 10 EXP-06)."""
    filter_kwargs = {
        "centre_id": filters.centre_id,
        "sevadar_id": filters.sevadar_id,
        "statuses": [value.value for value in filters.status] if filters.status else None,
        "q": filters.q,
        "limit": filters.limit,
        "active_sevadars_only": filters.sevadar_id is None,
    }
    freeze_kwargs = {**filter_kwargs}
    try:
        scoped = allowed_centre_ids_for_permission(access, "id_cards.export", filters.centre_id)
    except HTTPException:
        audit_centres = (
            {filters.centre_id}
            if filters.centre_id is not None
            else (None if access.is_national else set(access.centre_ids))
        )
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=(
                filters.centre_id
                if filters.centre_id is not None and db.get(Centre, filters.centre_id) is not None
                else None
            ),
            filter_scope=freeze_filter_scope(
                db,
                allowed_centres=audit_centres,
                **freeze_kwargs,
            ),
            reason="id_cards.export",
        )
        raise

    if filters.centre_id is not None and db.get(Centre, filters.centre_id) is None:
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=None,
            filter_scope=freeze_filter_scope(
                db,
                allowed_centres={filters.centre_id},
                **freeze_kwargs,
            ),
            reason="invalid_centre",
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=refusal(
                "Export ID cards",
                "the selected centre no longer exists",
                "Refresh the page, choose a centre, then try again.",
            ),
        )

    def record_totp_denial() -> None:
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=filters.centre_id,
            filter_scope=freeze_filter_scope(
                db,
                allowed_centres=None if scoped is None else set(scoped),
                **freeze_kwargs,
            ),
            reason="totp_assurance",
        )

    require_totp_assurance(
        auth_session,
        permission="id_cards.export",
        on_denied=record_totp_denial,
    )

    allowed = None if scoped is None else set(scoped)
    try:
        result = build_id_card_list_export(
            db,
            actor_id=current_user.id,
            allowed_centres=allowed,
            centre_id_for_audit=filters.centre_id,
            **filter_kwargs,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=render_problem("Export ID cards", str(exc)),
        ) from exc

    return Response(
        content=result.body,
        media_type="text/csv; charset=utf-8",
        headers={
            **public_export_headers(result),
            "Cache-Control": "no-store",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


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


@router.get(
    "/{card_id}/qr-image",
    response_class=Response,
    responses={
        200: {
            "content": {"image/png": {"schema": {"type": "string", "format": "binary"}}},
            "description": "Printed QR snapshot image",
        },
        404: {"description": "Card or printed QR snapshot not found"},
    },
    dependencies=[Depends(require_permission("id_cards.read"))],
)
def get_card_qr_image(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    card_id: str,
) -> Response:
    detail = id_card_service.get_id_card_detail(db, card_id)
    allowed_centre_ids_for_permission(access, "id_cards.read", detail.centre_id)
    subject = CardSubject(detail.sevadar_first_name, detail.sevadar_last_name, detail.card_id)
    item = db.exec(
        select(IdCardBatchItem)
        .join(IdCardBatch, IdCardBatch.id == IdCardBatchItem.batch_id)
        .where(
            IdCardBatchItem.card_id == detail.id,
            IdCardBatch.centre_id == detail.centre_id,
        )
        .order_by(
            IdCardBatch.created_at.desc(),
            IdCardBatchItem.created_at.desc(),
            IdCardBatchItem.print_order.desc(),
        )
    ).first()
    if item is None or not item.qr_token_ciphertext:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=refusal(
                "Show QR code",
                f"no QR code has been printed for {subject.card}",
                "Print the card first, then try again.",
            ),
        )
    payload = id_card_paper_print.qr_payload_from_snapshot(item.qr_token_ciphertext)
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
