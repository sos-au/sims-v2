"""Plan 30 bounded selected-record exports and ID-card preflight."""

from __future__ import annotations

import hashlib
import logging
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlmodel import Session

from app.api.deps import (
    CurrentAccess,
    CurrentAuthSession,
    CurrentUser,
    SessionDep,
    allowed_centre_ids_for_permission,
    require_totp_assurance,
)
from app.api.routes.sevadars import (
    _detail_to_profile_pdf_input,
    _sevadar_centre_id,
    get_sevadar,
)
from app.core.time import centre_timezone, centre_today
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.sevadar import Sevadar
from app.services import audit_service, id_card_paper_print
from app.services.bulk_operations import (
    MAX_PROFILE_ARCHIVE_BYTES,
    MAX_SELECTION,
    SelectionResolution,
    archive_entry_name,
    build_profile_archive,
    compact_selection_manifest,
    public_exclusion,
    resolve_sangat_selection,
    resolve_sevadar_selection,
)
from app.services.sangat_list_export import build_sangat_list_export
from app.services.sevadar_list_export import build_sevadar_list_export
from app.services.sevadar_profile_export import (
    load_profile_photo_bytes,
    profile_pdf_filename,
)
from app.services.sevadar_profile_pdf import render_sevadar_profile_pdf

router = APIRouter()
PROFILE_STREAM_TTL = timedelta(minutes=15)
logger = logging.getLogger(__name__)


class BulkSelectionRequest(BaseModel):
    centre_id: str = Field(min_length=1, max_length=36)
    ids: list[
        Annotated[
            str,
            Field(min_length=1, max_length=36, json_schema_extra={"format": "uuid"}),
        ]
    ] = Field(
        min_length=1,
        max_length=MAX_SELECTION,
        json_schema_extra={"uniqueItems": True},
    )

    @field_validator("ids")
    @classmethod
    def ids_are_unique_and_non_blank(cls, value: list[str]) -> list[str]:
        if any(not item.strip() or len(item) > 36 for item in value):
            raise ValueError("Selection contains an invalid record ID.")
        try:
            for item in value:
                UUID(item)
        except ValueError as exc:
            raise ValueError("Selection contains an invalid record ID.") from exc
        if len(set(value)) != len(value):
            raise ValueError("Selection contains duplicate record IDs.")
        return value


class BulkExclusion(BaseModel):
    id: str
    reason: str


class BulkOperationError(BaseModel):
    detail: str | dict[str, Any] | list[dict[str, Any]]


class CardPreflightResponse(BaseModel):
    centre_id: str
    requested_count: int
    eligible_ids: list[str]
    excluded: list[BulkExclusion]
    warnings: dict[str, list[str]]
    selection_revision: str
    handoff_url: str = "/id-cards/print"


class ProfileArchiveLimitError(ValueError):
    """Profile render output exceeded bounded archive memory."""


def _validate_centre(db: Session, centre_id: str) -> None:
    if db.get(Centre, centre_id) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="centre_id not found.",
        )


def _selection_error(
    db: Session,
    current_user: CurrentUser,
    *,
    action: str,
    centre_id: str,
    resolution: SelectionResolution,
) -> HTTPException:
    audit_service.record_audit(
        db,
        entity_type="bulk_selection",
        entity_id=new_uuid(),
        action=f"{action}.denied",
        actor_id=current_user.id,
        centre_id=centre_id,
        field="selection",
        old_value={
            "selection_count": len(resolution.requested_ids),
            "excluded_count": len(resolution.exclusions),
        },
        new_value="no_accessible_records",
    )
    db.commit()
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail={
            "message": "No selected records are accessible for this operation.",
            "selection": resolution.manifest(),
        },
    )


def _export_headers(result: Any, resolution: SelectionResolution) -> dict[str, str]:
    generated = result.generated_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    expires = result.stream_expires_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "Content-Disposition": f'attachment; filename="{result.filename}"',
        "X-Checksum-SHA256": result.checksum_sha256,
        "X-Generated-At": generated,
        "X-Classification": result.classification,
        "X-Stream-Expires-At": expires,
        "X-Selection-Revision": resolution.selection_input_revision,
        "X-Selection-Included": str(len(resolution.included_ids)),
        "X-Selection-Excluded": str(len(resolution.exclusions)),
        "Cache-Control": "no-store",
        "Pragma": "no-cache",
        "Expires": "0",
    }


def _record_failed_operation(
    db: Session,
    *,
    action: str,
    actor_id: str,
    centre_id: str,
    old_value: Any,
    reason: str,
) -> None:
    audit_service.record_audit(
        db,
        entity_type="bulk_selection",
        entity_id=new_uuid(),
        action=action,
        actor_id=actor_id,
        centre_id=centre_id,
        field="operation",
        old_value=old_value,
        new_value={"reason": reason},
    )
    db.commit()


def _assert_current_resolution(
    db: Session,
    *,
    expected: SelectionResolution,
    current: SelectionResolution,
    action: str,
    actor_id: str,
    centre_id: str,
) -> None:
    if (
        expected.included_ids == current.included_ids
        and expected.selection_input_revision == current.selection_input_revision
    ):
        return
    db.rollback()
    _record_failed_operation(
        db,
        action=action,
        actor_id=actor_id,
        centre_id=centre_id,
        old_value=compact_selection_manifest(expected.manifest()),
        reason="source_changed",
    )
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Selected records changed. Run the operation again.",
    )


def _require_export_permission(
    db: Session,
    current_user: CurrentUser,
    access: CurrentAccess,
    permission: str,
    centre_id: str,
    selection_count: int,
) -> list[str] | None:
    try:
        return allowed_centre_ids_for_permission(access, permission, centre_id)
    except HTTPException as exc:
        audit_service.record_audit(
            db,
            entity_type="bulk_selection",
            entity_id=new_uuid(),
            action=f"{permission}.denied",
            actor_id=current_user.id,
            centre_id=None,
            field="selection",
            old_value={"centre_id": "<redacted>", "selection_count": selection_count},
            new_value=str(exc.detail),
        )
        db.commit()
        raise


def _require_totp(
    db: Session,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    *,
    permission: str,
    centre_id: str,
    selection_count: int,
) -> None:
    def record_denial() -> None:
        audit_service.record_audit(
            db,
            entity_type="bulk_selection",
            entity_id=new_uuid(),
            action=f"{permission}.denied",
            actor_id=current_user.id,
            centre_id=centre_id if db.get(Centre, centre_id) is not None else None,
            field="selection",
            old_value={"selection_count": selection_count},
            new_value="totp_assurance",
        )
        db.commit()

    require_totp_assurance(
        auth_session,
        permission=permission,
        on_denied=record_denial,
    )


@router.post(
    "/sangat/bulk/export",
    response_class=Response,
    responses={
        200: {
            "description": "Selected Sangat CSV export",
            "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}},
        },
        403: {
            "model": BulkOperationError,
            "description": "Export permission or TOTP assurance denied",
        },
        409: {"model": BulkOperationError, "description": "Selected records changed during export"},
        422: {"model": BulkOperationError, "description": "Invalid bulk selection"},
    },
)
def export_selected_sangat_csv(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    body: BulkSelectionRequest,
) -> Response:
    allowed = _require_export_permission(
        db,
        current_user,
        access,
        "sangat.export",
        body.centre_id,
        len(body.ids),
    )
    _validate_centre(db, body.centre_id)
    resolution = resolve_sangat_selection(db, centre_id=body.centre_id, ids=body.ids)
    if not resolution.included_ids:
        raise _selection_error(
            db,
            current_user,
            action="sangat.export",
            centre_id=body.centre_id,
            resolution=resolution,
        )

    _require_totp(
        db,
        current_user,
        auth_session,
        permission="sangat.export",
        centre_id=body.centre_id,
        selection_count=len(body.ids),
    )
    try:
        result = build_sangat_list_export(
            db,
            actor_id=current_user.id,
            allowed_centres=None if allowed is None else set(allowed),
            centre_id=body.centre_id,
            selected_ids=resolution.included_ids,
            limit=MAX_SELECTION,
            centre_id_for_audit=body.centre_id,
            selection_manifest=resolution.manifest(),
            commit=False,
        )
    except Exception:
        _record_failed_operation(
            db,
            action="sangat.export.failed",
            actor_id=current_user.id,
            centre_id=body.centre_id,
            old_value=compact_selection_manifest(resolution.manifest()),
            reason="generation_failed",
        )
        raise
    _assert_current_resolution(
        db,
        expected=resolution,
        current=resolve_sangat_selection(db, centre_id=body.centre_id, ids=body.ids),
        action="sangat.export.failed",
        actor_id=current_user.id,
        centre_id=body.centre_id,
    )
    db.commit()
    return Response(
        content=result.body,
        media_type="text/csv; charset=utf-8",
        headers=_export_headers(result, resolution),
    )


@router.post(
    "/sevadars/bulk/export",
    response_class=Response,
    responses={
        200: {
            "description": "Selected Sevadar CSV export",
            "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}},
        },
        403: {
            "model": BulkOperationError,
            "description": "Export permission or TOTP assurance denied",
        },
        409: {"model": BulkOperationError, "description": "Selected records changed during export"},
        422: {"model": BulkOperationError, "description": "Invalid bulk selection"},
    },
)
def export_selected_sevadar_csv(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    body: BulkSelectionRequest,
) -> Response:
    allowed = _require_export_permission(
        db,
        current_user,
        access,
        "sevadar.export",
        body.centre_id,
        len(body.ids),
    )
    _validate_centre(db, body.centre_id)
    resolution = resolve_sevadar_selection(db, centre_id=body.centre_id, ids=body.ids)
    if not resolution.included_ids:
        raise _selection_error(
            db,
            current_user,
            action="sevadar.export",
            centre_id=body.centre_id,
            resolution=resolution,
        )

    _require_totp(
        db,
        current_user,
        auth_session,
        permission="sevadar.export",
        centre_id=body.centre_id,
        selection_count=len(body.ids),
    )
    try:
        result = build_sevadar_list_export(
            db,
            actor_id=current_user.id,
            allowed_centres=None if allowed is None else set(allowed),
            centre_id=body.centre_id,
            selected_ids=resolution.included_ids,
            limit=MAX_SELECTION,
            centre_id_for_audit=body.centre_id,
            selection_manifest=resolution.manifest(),
            commit=False,
        )
    except Exception:
        _record_failed_operation(
            db,
            action="sevadar.export.failed",
            actor_id=current_user.id,
            centre_id=body.centre_id,
            old_value=compact_selection_manifest(resolution.manifest()),
            reason="generation_failed",
        )
        raise
    _assert_current_resolution(
        db,
        expected=resolution,
        current=resolve_sevadar_selection(db, centre_id=body.centre_id, ids=body.ids),
        action="sevadar.export.failed",
        actor_id=current_user.id,
        centre_id=body.centre_id,
    )
    db.commit()
    return Response(
        content=result.body,
        media_type="text/csv; charset=utf-8",
        headers=_export_headers(result, resolution),
    )


def _profile_archive_entries(
    db: Session,
    *,
    access: CurrentAccess,
    current_user: CurrentUser,
    resolution: SelectionResolution,
    generated_at: datetime,
) -> tuple[list[tuple[str, bytes]], list[dict[str, str]]]:
    entries: list[tuple[str, bytes]] = []
    excluded = [public_exclusion(item) for item in resolution.exclusions]
    rendered_bytes = 0
    unavailable_sequence = 0
    for sevadar_id in resolution.included_ids:
        try:
            centre_id = _sevadar_centre_id(db, sevadar_id)
            detail = get_sevadar(
                db=db,
                current_user=current_user,
                access=access,
                sevadar_id=sevadar_id,
            )
            sd = db.get(Sevadar, sevadar_id)
            if sd is None:
                excluded.append({"id": "<redacted>", "reason": "not_found"})
                continue
            photo_file_id = db.execute(
                text("SELECT photo_file_id FROM sevadar WHERE id = :sid"),
                {"sid": sevadar_id},
            ).scalar()
            photo_bytes, photo_suffix = load_profile_photo_bytes(db, photo_file_id)
            profile = _detail_to_profile_pdf_input(
                detail,
                reference_year=centre_today(db, centre_id).year,
                relevant_experience_yrs=sd.relevant_experience_yrs,
                photo_bytes=photo_bytes,
                photo_suffix=photo_suffix,
            )
            try:
                body = render_sevadar_profile_pdf(
                    profile,
                    generated_at=generated_at,
                    display_timezone=centre_timezone(db, centre_id),
                )
            except Exception:
                logger.exception("Profile PDF render failed", extra={"sevadar_id": sevadar_id})
                excluded.append({"id": "<redacted>", "reason": "render_failed"})
                continue
            rendered_bytes += len(body)
            if rendered_bytes > MAX_PROFILE_ARCHIVE_BYTES:
                raise ProfileArchiveLimitError("Profile archive exceeds the 25 MB limit.")
            if profile.sevadar_id == "Unavailable":
                unavailable_sequence += 1
                profile_name = f"profile-{unavailable_sequence:03d}.pdf"
            else:
                profile_name = profile_pdf_filename(profile)
            entries.append((archive_entry_name(profile_name), body))
        except ProfileArchiveLimitError:
            raise
        except HTTPException:
            excluded.append({"id": "<redacted>", "reason": "render_failed"})
        except ValueError:
            excluded.append({"id": "<redacted>", "reason": "render_failed"})
        except RuntimeError:
            excluded.append({"id": "<redacted>", "reason": "render_failed"})
    return entries, excluded


@router.post(
    "/sevadars/bulk/profile-export",
    response_class=Response,
    responses={
        200: {
            "description": "Selected Sevadar profile archive",
            "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}},
        },
        403: {
            "model": BulkOperationError,
            "description": "Export permission or TOTP assurance denied",
        },
        409: {"model": BulkOperationError, "description": "Selected records changed during export"},
        413: {
            "model": BulkOperationError,
            "description": "Profile archive exceeds the 25 MB limit",
        },
        422: {"model": BulkOperationError, "description": "Invalid bulk selection"},
    },
)
def export_selected_sevadar_profiles(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    body: BulkSelectionRequest,
) -> Response:
    _require_export_permission(
        db,
        current_user,
        access,
        "sevadar.profile.export",
        body.centre_id,
        len(body.ids),
    )
    _validate_centre(db, body.centre_id)
    resolution = resolve_sevadar_selection(db, centre_id=body.centre_id, ids=body.ids)
    if not resolution.included_ids:
        raise _selection_error(
            db,
            current_user,
            action="sevadar.profile.export",
            centre_id=body.centre_id,
            resolution=resolution,
        )

    _require_totp(
        db,
        current_user,
        auth_session,
        permission="sevadar.profile.export",
        centre_id=body.centre_id,
        selection_count=len(body.ids),
    )
    generated_at = datetime.now(UTC)
    try:
        entries, excluded = _profile_archive_entries(
            db,
            access=access,
            current_user=current_user,
            resolution=resolution,
            generated_at=generated_at,
        )
    except ProfileArchiveLimitError as exc:
        _record_failed_operation(
            db,
            action="sevadar.profile.export.failed",
            actor_id=current_user.id,
            centre_id=body.centre_id,
            old_value=compact_selection_manifest(resolution.manifest()),
            reason="archive_bound",
        )
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
        ) from exc
    except Exception:
        _record_failed_operation(
            db,
            action="sevadar.profile.export.failed",
            actor_id=current_user.id,
            centre_id=body.centre_id,
            old_value=compact_selection_manifest(resolution.manifest()),
            reason="generation_failed",
        )
        raise
    _assert_current_resolution(
        db,
        expected=resolution,
        current=resolve_sevadar_selection(db, centre_id=body.centre_id, ids=body.ids),
        action="sevadar.profile.export.failed",
        actor_id=current_user.id,
        centre_id=body.centre_id,
    )
    if not entries:
        audit_service.record_audit(
            db,
            entity_type="sevadar_profile_bulk_export",
            entity_id=new_uuid(),
            action="sevadar.profile.export.failed",
            actor_id=current_user.id,
            centre_id=body.centre_id,
            field="export",
            old_value={"selection_count": len(body.ids)},
            new_value={
                "reason": "no_renderable_profiles",
                "excluded_count": len(excluded),
                "excluded": excluded,
            },
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"message": "No selected profiles could be rendered.", "excluded": excluded},
        )
    manifest = {
        "classification": "TRANSIENT",
        "generated_at": generated_at.isoformat(),
        "selection_input_revision": resolution.selection_input_revision,
        "included": [filename for filename, _ in entries],
        "excluded": excluded,
    }
    try:
        archive = build_profile_archive(entries, manifest=manifest)
    except ValueError as exc:
        audit_service.record_audit(
            db,
            entity_type="sevadar_profile_bulk_export",
            entity_id=new_uuid(),
            action="sevadar.profile.export.failed",
            actor_id=current_user.id,
            centre_id=body.centre_id,
            field="export",
            old_value={"selection_count": len(body.ids)},
            new_value={
                "reason": "archive_bound",
                "excluded_count": len(excluded),
                "excluded": excluded,
            },
        )
        db.commit()
        status_code = (
            status.HTTP_413_CONTENT_TOO_LARGE
            if "25 MB" in str(exc)
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    except Exception:
        _record_failed_operation(
            db,
            action="sevadar.profile.export.failed",
            actor_id=current_user.id,
            centre_id=body.centre_id,
            old_value=compact_selection_manifest(resolution.manifest()),
            reason="archive_failed",
        )
        raise
    generation_id = new_uuid()
    archive_checksum = hashlib.sha256(archive).hexdigest()
    audit_service.record_audit(
        db,
        entity_type="sevadar_profile_bulk_export",
        entity_id=generation_id,
        action="sevadar.profile.export",
        actor_id=current_user.id,
        centre_id=body.centre_id,
        field="export",
        old_value={"selection": compact_selection_manifest(resolution.manifest())},
        new_value={
            "bytes": len(archive),
            "files": len(entries),
            "checksum_sha256": archive_checksum,
            "generated_at": generated_at.isoformat(),
            "excluded_count": len(excluded),
            "excluded": excluded,
        },
    )
    db.commit()
    return Response(
        content=archive,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="sevadar_profiles.zip"',
            "X-Checksum-SHA256": archive_checksum,
            "X-Generated-At": generated_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "X-Stream-Expires-At": (generated_at + PROFILE_STREAM_TTL)
            .astimezone(UTC)
            .strftime("%Y-%m-%dT%H:%M:%SZ"),
            "X-Classification": "TRANSIENT",
            "X-Selection-Revision": resolution.selection_input_revision,
            "X-Selection-Included": str(len(entries)),
            "X-Selection-Excluded": str(len(excluded)),
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "/sevadars/bulk/id-card-preflight",
    response_model=CardPreflightResponse,
    responses={
        403: {"model": BulkOperationError, "description": "ID-card read permission denied"},
        422: {"model": BulkOperationError, "description": "Invalid bulk selection"},
    },
)
def preflight_selected_id_cards(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: BulkSelectionRequest,
) -> CardPreflightResponse:
    try:
        allowed_centre_ids_for_permission(access, "id_cards.read", body.centre_id)
    except HTTPException as exc:
        audit_service.record_audit(
            db,
            entity_type="id_card_preflight",
            entity_id=new_uuid(),
            action="id_card.preflight.denied",
            actor_id=current_user.id,
            centre_id=None,
            field="selection",
            old_value={"centre_id": "<redacted>", "selection_count": len(body.ids)},
            new_value=str(exc.detail),
        )
        db.commit()
        raise
    _validate_centre(db, body.centre_id)
    try:
        id_card_paper_print.validate_paper_print_preflight(db, centre_id=body.centre_id)
    except HTTPException:
        _record_failed_operation(
            db,
            action="id_card.preflight.failed",
            actor_id=current_user.id,
            centre_id=body.centre_id,
            old_value={"selection_count": len(body.ids)},
            reason="template_validation_failed",
        )
        raise
    resolution = resolve_sevadar_selection(
        db,
        centre_id=body.centre_id,
        ids=body.ids,
        require_active=True,
    )
    preflight = id_card_paper_print.preflight_paper_print_selection(
        db,
        centre_id=body.centre_id,
        sevadar_ids=resolution.included_ids,
    )
    excluded = [BulkExclusion(**public_exclusion(item)) for item in resolution.exclusions]
    eligible_ids: list[str] = []
    warnings: dict[str, list[str]] = {"missing_qr": []}
    for item in preflight:
        if item["eligible"]:
            eligible_ids.append(item["sevadar_id"])
            if not item["has_active_qr"]:
                warnings["missing_qr"].append(item["sevadar_id"])
        else:
            excluded.append(BulkExclusion(id=item["sevadar_id"], reason=item["reason"]))
    selection_revision = id_card_paper_print.paper_print_selection_revision(
        db,
        centre_id=body.centre_id,
        sevadar_ids=eligible_ids,
        preflight=[item for item in preflight if item["eligible"]],
    )
    exclusion_reasons = Counter(item.reason for item in excluded)
    audit_service.record_audit(
        db,
        entity_type="id_card_preflight",
        entity_id=new_uuid(),
        action="id_card.preflight",
        actor_id=current_user.id,
        centre_id=body.centre_id,
        field="selection",
        old_value=compact_selection_manifest(resolution.manifest()),
        new_value={
            "eligible_count": len(eligible_ids),
            "excluded_count": len(excluded),
            "excluded_reasons": dict(exclusion_reasons),
            "selection_revision": selection_revision,
        },
    )
    db.commit()
    return CardPreflightResponse(
        centre_id=body.centre_id,
        requested_count=len(body.ids),
        eligible_ids=eligible_ids,
        excluded=excluded,
        warnings={key: value for key, value in warnings.items() if value},
        selection_revision=selection_revision,
    )
