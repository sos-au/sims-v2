"""Seva Report routes (Spec 10 RPT-04).

Read-only report under /reports/seva. CSV export requires
``reports.seva.export`` (never implied by read) plus TOTP step-up.
"""

from __future__ import annotations

import json
from datetime import UTC
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from app.api.deps import (
    CurrentAccess,
    CurrentAuthSession,
    CurrentUser,
    SessionDep,
    allowed_centre_ids_for_permission,
    require_totp_assurance,
)
from app.models.centre import Centre
from app.services.seva_report import (
    SevaReportResponse,
    build_seva_export,
    build_seva_report,
    freeze_filter_scope,
    record_export_denied,
)

router = APIRouter(prefix="/reports/seva", tags=["reports-seva"])

SevaRoleFilter = Literal[
    "SEVADAR",
    "HEAD_SEVADAR",
    "SECOND_INCHARGE",
    "RELIEF_SEVADAR",
    "ASSISTANT_SECRETARY",
    "TREASURER",
    "CONVENOR",
    "SECRETARY",
    "NATIONAL_TREASURER",
    "CHAIRMAN",
    "REPRESENTATIVE",
    "THIRD_INCHARGE",
]


class SevaReportFilters(BaseModel):
    centre_id: str | None = Field(default=None, max_length=36)
    category_id: str | None = Field(default=None, max_length=36)
    area_id: str | None = Field(default=None, max_length=36)
    sub_area_id: str | None = Field(default=None, max_length=36)
    role: SevaRoleFilter | None = None
    event_id: str | None = Field(default=None, max_length=36)
    limit: int = Field(default=2000, ge=1, le=10000)


def _build_kwargs(filters: SevaReportFilters) -> dict:
    return {
        "centre_id": filters.centre_id,
        "category_id": filters.category_id,
        "area_id": filters.area_id,
        "sub_area_id": filters.sub_area_id,
        "role": filters.role,
        "event_id": filters.event_id,
        "limit": filters.limit,
    }


@router.get(
    "",
    response_model=SevaReportResponse,
)
def get_seva_report(
    *,
    db: SessionDep,
    access: CurrentAccess,
    filters: Annotated[SevaReportFilters, Depends()],
) -> SevaReportResponse:
    scoped = allowed_centre_ids_for_permission(access, "reports.seva.read", filters.centre_id)
    allowed = None if scoped is None else set(scoped)
    try:
        return build_seva_report(db, allowed_centres=allowed, **_build_kwargs(filters))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get(
    "/export",
    responses={
        200: {
            "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}},
            "description": "CSV seva report",
        }
    },
)
def export_seva_report(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    filters: Annotated[SevaReportFilters, Depends()],
) -> Response:
    try:
        scoped = allowed_centre_ids_for_permission(access, "reports.seva.export", filters.centre_id)
    except HTTPException:
        audit_centres = (
            {filters.centre_id}
            if filters.centre_id is not None
            else (None if access.is_national else set(access.centre_ids))
        )
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=None,
            filter_scope=freeze_filter_scope(
                allowed_centres=audit_centres,
                **_build_kwargs(filters),
            ),
            reason="reports.seva.export",
        )
        raise

    if filters.centre_id is not None and db.get(Centre, filters.centre_id) is None:
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=None,
            filter_scope=freeze_filter_scope(
                allowed_centres={filters.centre_id},
                **_build_kwargs(filters),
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
                allowed_centres=None if scoped is None else set(scoped),
                **_build_kwargs(filters),
            ),
            reason="totp_assurance",
        )

    require_totp_assurance(
        auth_session,
        permission="reports.seva.export",
        on_denied=record_totp_denial,
    )

    allowed = None if scoped is None else set(scoped)
    try:
        result = build_seva_export(
            db,
            actor_id=current_user.id,
            allowed_centres=allowed,
            centre_id_for_audit=filters.centre_id,
            **_build_kwargs(filters),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    generated = result.generated_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    expires = result.stream_expires_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return Response(
        content=result.body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{result.filename}"',
            "X-Checksum-SHA256": result.checksum_sha256,
            "X-Generated-At": generated,
            "X-Generation-Id": result.generation_id,
            "X-Classification": result.classification,
            "X-Stream-Expires-At": expires,
            "X-Filter-Scope": json.dumps(result.filter_scope, sort_keys=True),
        },
    )
