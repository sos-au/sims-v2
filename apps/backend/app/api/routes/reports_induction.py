"""Induction Compliance Report routes (Spec 10).

Read-only report under /reports/induction. CSV export requires
``reports.induction.export`` (never implied by read) plus TOTP step-up.
Independent of the Certificate Compliance Report (/reports/certificates).
"""

from __future__ import annotations

import json
from datetime import UTC, date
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
from app.services.induction_report import (
    InductionReportResponse,
    build_induction_export,
    build_induction_report,
    freeze_filter_scope,
    record_export_denied,
)

router = APIRouter(prefix="/reports/induction", tags=["reports-induction"])

InductionStatusFilter = Literal["COMPLETE", "COMPLETE_NO_DATE", "INCOMPLETE"]


class InductionReportFilters(BaseModel):
    centre_id: str | None = Field(default=None, max_length=36)
    induction_status: InductionStatusFilter | None = None
    as_of: date | None = None
    limit: int = Field(default=2000, ge=1, le=10000)


def _build_kwargs(filters: InductionReportFilters) -> dict:
    return {
        "centre_id": filters.centre_id,
        "induction_status_filter": filters.induction_status,
        "as_of": filters.as_of,
        "limit": filters.limit,
    }


@router.get(
    "",
    response_model=InductionReportResponse,
)
def get_induction_report(
    *,
    db: SessionDep,
    access: CurrentAccess,
    filters: Annotated[InductionReportFilters, Depends()],
) -> InductionReportResponse:
    scoped = allowed_centre_ids_for_permission(access, "reports.induction.read", filters.centre_id)
    allowed = None if scoped is None else set(scoped)
    try:
        return build_induction_report(db, allowed_centres=allowed, **_build_kwargs(filters))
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
            "description": "CSV induction compliance report",
        }
    },
)
def export_induction_report(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    filters: Annotated[InductionReportFilters, Depends()],
) -> Response:
    try:
        scoped = allowed_centre_ids_for_permission(
            access, "reports.induction.export", filters.centre_id
        )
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
            reason="reports.induction.export",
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
        permission="reports.induction.export",
        on_denied=record_totp_denial,
    )

    allowed = None if scoped is None else set(scoped)
    try:
        result = build_induction_export(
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
