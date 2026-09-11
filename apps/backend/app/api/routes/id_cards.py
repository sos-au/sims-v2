"""ID-card register routes (Plan 08 Package 2a / Decision 021 register slice)."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.api.deps import (
    CurrentAccess,
    CurrentAuthSession,
    CurrentUser,
    SessionDep,
    allowed_centre_ids_for_permission,
    require_permission,
    require_totp_assurance,
)
from app.core.time import utc_now
from app.models.centre import Centre
from app.models.id_card import (
    IdCard,
    IdCardBatch,
    IdCardBatchItem,
    IdCardBatchRead,
    IdCardBulkTransition,
    IdCardBulkTransitionResponse,
    IdCardCreate,
    IdCardDetail,
    IdCardEventSource,
    IdCardListResponse,
    IdCardStatus,
    IdCardTemplate,
    IdCardTemplateCreate,
    IdCardTemplateRead,
    IdCardTransition,
    PaperPrintCandidateList,
    PaperPrintRequest,
)
from app.models.qr_credential import QrCredential, QrCredentialKind, QrCredentialStatus
from app.models.sevadar import Sevadar
from app.services import audit_service, id_card_badgy, id_card_paper_print
from app.services import id_cards as id_card_service
from app.services.export_presentation import public_export_headers
from app.services.id_card_list_export import (
    build_id_card_list_export,
    freeze_filter_scope,
    record_export_denied,
)
from app.services.id_card_paper_pdf import _generate_qr_image

router = APIRouter(prefix="/id-cards", tags=["id-cards"])


class IdCardReplaceBody(BaseModel):
    comments: str | None = Field(default=None, max_length=2000)


class IdCardListFilters(BaseModel):
    centre_id: str | None = Field(default=None, max_length=36)
    sevadar_id: str | None = Field(default=None, max_length=36)
    status: IdCardStatus | None = None
    q: str | None = Field(default=None, max_length=100)
    limit: int = Field(default=100, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


class IdCardExportFilters(BaseModel):
    centre_id: str | None = Field(default=None, max_length=36)
    sevadar_id: str | None = Field(default=None, max_length=36)
    status: IdCardStatus | None = None
    q: str | None = Field(default=None, max_length=100)
    limit: int = Field(default=10000, ge=1, le=10000)


class PaperPrintCandidateFilters(BaseModel):
    centre_id: str = Field(min_length=1, max_length=36)
    q: str | None = Field(default=None, max_length=100)
    limit: int = Field(default=100, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


def _validate_selection_revision(db: Session, body: PaperPrintRequest) -> None:
    if not body.selection_revision:
        return
    try:
        revision = id_card_paper_print.paper_print_selection_revision(
            db,
            centre_id=body.centre_id,
            sevadar_ids=body.sevadar_ids,
        )
    except (HTTPException, ValueError) as exc:
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    if revision != body.selection_revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Selected card inputs changed. Run preflight again.",
        )


class IdCardBatchFilters(BaseModel):
    centre_id: str = Field(min_length=1, max_length=36)
    limit: int = Field(default=20, ge=1, le=100)


class IdCardTemplateFilters(BaseModel):
    centre_id: str = Field(min_length=1, max_length=36)


@router.get(
    "/templates",
    response_model=list[IdCardTemplateRead],
    dependencies=[Depends(require_permission("id_cards.read"))],
)
def list_id_card_templates(
    *,
    db: SessionDep,
    access: CurrentAccess,
    filters: Annotated[IdCardTemplateFilters, Depends()],
) -> list[IdCardTemplateRead]:
    allowed_centre_ids_for_permission(access, "id_cards.read", filters.centre_id)
    templates = db.exec(
        select(IdCardTemplate)
        .where(IdCardTemplate.centre_id == filters.centre_id)
        .order_by(IdCardTemplate.version)
    ).all()
    return [
        IdCardTemplateRead.model_validate(template, from_attributes=True) for template in templates
    ]


@router.post(
    "/templates",
    response_model=IdCardTemplateRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("id_cards.template.write"))],
)
def create_id_card_template(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: IdCardTemplateCreate,
) -> IdCardTemplateRead:
    allowed_centre_ids_for_permission(access, "id_cards.template.write", body.centre_id)
    if db.get(Centre, body.centre_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")
    try:
        id_card_badgy.validate_local_root(body.badgy_local_root)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    existing = db.exec(
        select(IdCardTemplate).where(
            IdCardTemplate.centre_id == body.centre_id,
            IdCardTemplate.template_key == "PERMANENT",
            IdCardTemplate.version == body.version,
        )
    ).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="ID-card template version already exists for this centre.",
        )
    template = IdCardTemplate(
        centre_id=body.centre_id,
        template_key="PERMANENT",
        version=body.version,
        sos_label=body.sos_label,
        return_address_label=body.return_address_label,
        badgy_barcode_template=body.badgy_barcode_template,
        badgy_local_root=body.badgy_local_root,
        card_id_column=body.card_id_column,
        is_approved=False,
        is_active=True,
        owner_user_id=current_user.id,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(template)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="ID-card template version already exists for this centre.",
        ) from exc
    audit_service.record_registered(
        db,
        action="id_card.template.create",
        entity_type="id_card_template",
        entity_id=template.id,
        actor_id=current_user.id,
        centre_id=body.centre_id,
        field="version",
        old_value=None,
        new_value={
            "version": template.version,
            "template_hash": id_card_paper_print.template_snapshot_hash(template),
        },
    )
    db.commit()
    db.refresh(template)
    return IdCardTemplateRead.model_validate(template, from_attributes=True)


@router.post(
    "/templates/{template_id}/approve",
    response_model=IdCardTemplateRead,
    dependencies=[Depends(require_permission("id_cards.template.approve"))],
)
def approve_id_card_template(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    template_id: str,
) -> IdCardTemplateRead:
    template = db.get(IdCardTemplate, template_id)
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    allowed_centre_ids_for_permission(access, "id_cards.template.approve", template.centre_id)
    if template.is_approved:
        return IdCardTemplateRead.model_validate(template, from_attributes=True)
    if not template.sos_label.strip() or not template.return_address_label.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Template labels must not be blank.",
        )
    try:
        id_card_badgy.validate_local_root(template.badgy_local_root)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    template.is_approved = True
    template.approved_by = current_user.id
    template.approved_at = utc_now()
    template.updated_by = current_user.id
    db.add(template)
    audit_service.record_registered(
        db,
        action="id_card.template.approve",
        entity_type="id_card_template",
        entity_id=template.id,
        actor_id=current_user.id,
        centre_id=template.centre_id,
        field="is_approved",
        old_value=False,
        new_value=True,
    )
    db.commit()
    db.refresh(template)
    return IdCardTemplateRead.model_validate(template, from_attributes=True)


@router.get(
    "/batches",
    response_model=list[IdCardBatchRead],
    dependencies=[Depends(require_permission("id_cards.read"))],
)
def list_print_batches(
    *,
    db: SessionDep,
    access: CurrentAccess,
    filters: Annotated[IdCardBatchFilters, Depends()],
) -> list[IdCardBatchRead]:
    allowed_centre_ids_for_permission(access, "id_cards.read", filters.centre_id)
    return id_card_paper_print.list_print_batches(
        db,
        centre_id=filters.centre_id,
        limit=filters.limit,
    )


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
    allowed_centre_ids_for_permission(access, "id_cards.read", filters.centre_id)
    return id_card_paper_print.list_paper_print_candidates(
        db,
        centre_id=filters.centre_id,
        q=filters.q,
        limit=filters.limit,
        offset=filters.offset,
    )


@router.post(
    "/paper-print",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
            "description": "Paper-print ID-card PDF",
        }
    },
    dependencies=[Depends(require_permission("id_cards.write"))],
)
def paper_print(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: PaperPrintRequest,
) -> StreamingResponse:
    """Stream Paper Print (PDF) for new or unprinted register cards."""
    allowed_centre_ids_for_permission(access, "id_cards.write", body.centre_id)
    _validate_selection_revision(db, body)
    try:
        result = id_card_paper_print.render_paper_print(
            db,
            centre_id=body.centre_id,
            sevadar_ids=body.sevadar_ids,
            actor_id=current_user.id,
            require_photo=True,
            batch_id=body.batch_id,
            placeholder_sevadar_ids=body.placeholder_sevadar_ids,
            placeholder_reason=body.placeholder_reason,
            expected_selection_revision=body.selection_revision,
            allow_placeholder=(
                "id_cards.placeholder_photo.approve" in access.permissions_for(body.centre_id)
            ),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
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
    dependencies=[Depends(require_permission("id_cards.write"))],
)
def badgy_print(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: PaperPrintRequest,
) -> Response:
    """Download a Badgy workstation package without marking cards printed."""
    allowed_centre_ids_for_permission(access, "id_cards.write", body.centre_id)
    _validate_selection_revision(db, body)
    try:
        result = id_card_badgy.render_badgy_print(
            db,
            centre_id=body.centre_id,
            sevadar_ids=body.sevadar_ids,
            actor_id=current_user.id,
            require_photo=True,
            batch_id=body.batch_id,
            placeholder_sevadar_ids=body.placeholder_sevadar_ids,
            placeholder_reason=body.placeholder_reason,
            expected_selection_revision=body.selection_revision,
            allow_placeholder=(
                "id_cards.placeholder_photo.approve" in access.permissions_for(body.centre_id)
            ),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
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
        q=filters.q,
        limit=filters.limit,
        offset=filters.offset,
    )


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
    filters: Annotated[IdCardExportFilters, Depends()],
) -> Response:
    """Export ID-card register rows matching list filters (Spec 10 EXP-06)."""
    filter_kwargs = {
        "centre_id": filters.centre_id,
        "sevadar_id": filters.sevadar_id,
        "status": filters.status.value if filters.status else None,
        "q": filters.q,
        "limit": filters.limit,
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
            detail="centre_id not found.",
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
            detail=str(exc),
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
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ID card not found")
    valid_cards = [card for card in cards if card is not None]
    for card in valid_cards:
        allowed_centre_ids_for_permission(access, "id_cards.write", card.centre_id)
        if "id_cards.revoke" not in access.permissions_for(card.centre_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="id_cards.revoke is required for this transition.",
            )
    details = id_card_service.bulk_transition_id_cards(
        db,
        card_ids=unique_ids,
        body=IdCardTransition(to_status=body.to_status, reason=body.reason),
        actor_id=current_user.id,
        allow_revoke=True,
        source=IdCardEventSource.UI,
    )
    return IdCardBulkTransitionResponse(items=details)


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
    if sevadar is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    centre_row = db.execute(
        text("SELECT centre_id, status FROM sangat WHERE id = :sid"),
        {"sid": sevadar.sangat_id},
    ).first()
    if centre_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    allowed_centre_ids_for_permission(access, "id_cards.write", centre_row[0])
    if centre_row[1] != "ACTIVE" or sevadar.status.value != "Active":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Only active sevadars may have ID cards"
        )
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
    credential = db.get(QrCredential, detail.qr_credential_id) if detail.qr_credential_id else None
    if (
        credential is not None
        and credential.kind == QrCredentialKind.LEGACY
        and credential.status == QrCredentialStatus.ACTIVE
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "This is a SIMS v1 card. Its code cannot be displayed. "
                "Print a new card to replace it."
            ),
        )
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
            detail="Printed QR snapshot is unavailable.",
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
    allowed_centre_ids_for_permission(access, "id_cards.revoke", detail.centre_id)
    payload = body or IdCardReplaceBody()
    return id_card_service.replace_id_card(
        db,
        card_id=card_id,
        actor_id=current_user.id,
        comments=payload.comments,
        source=IdCardEventSource.API,
    )
