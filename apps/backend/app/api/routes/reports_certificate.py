"""Certificate Compliance Report routes (Spec 10).

Read-only report under /reports/certificates. CSV export requires
``reports.certificate.export`` (never implied by read) plus TOTP step-up.
Independent of the Induction Compliance Report (/reports/induction).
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
from app.services.certificate_report import (
    WWCC_CERTIFICATE_CODE,
    CertificateReportResponse,
    build_certificate_export,
    build_certificate_report,
    freeze_filter_scope,
    record_export_denied,
)

router = APIRouter(prefix="/reports/certificates", tags=["reports-certificate"])

CertStatusFilter = Literal["VALID", "EXPIRING", "EXPIRED", "MISSING", "NONE"]


class CertificateReportFilters(BaseModel):
    centre_id: str | None = Field(default=None, max_length=36)
    certificate_code: str = Field(default=WWCC_CERTIFICATE_CODE, min_length=1, max_length=32)
    lead_days: int = Field(default=30, ge=0, le=365)
    certificate_status: CertStatusFilter | None = None
    as_of: date | None = None
    limit: int = Field(default=2000, ge=1, le=10000)


def _build_kwargs(filters: CertificateReportFilters) -> dict:
    return {
        "centre_id": filters.centre_id,
        "certificate_code": filters.certificate_code,
        "lead_days": filters.lead_days,
        "certificate_status_filter": filters.certificate_status,
        "as_of": filters.as_of,
        "limit": filters.limit,
    }


@router.get(
    "",
    response_model=CertificateReportResponse,
)
def get_certificate_report(
    *,
    db: SessionDep,
    access: CurrentAccess,
    filters: Annotated[CertificateReportFilters, Depends()],
) -> CertificateReportResponse:
    scoped = allowed_centre_ids_for_permission(
        access, "reports.certificate.read", filters.centre_id
    )
    allowed = None if scoped is None else set(scoped)
    try:
        return build_certificate_report(db, allowed_centres=allowed, **_build_kwargs(filters))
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
            "description": "CSV certificate compliance report",
        }
    },
)
def export_certificate_report(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    filters: Annotated[CertificateReportFilters, Depends()],
) -> Response:
    try:
        scoped = allowed_centre_ids_for_permission(
            access, "reports.certificate.export", filters.centre_id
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
            reason="reports.certificate.export",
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
        permission="reports.certificate.export",
        on_denied=record_totp_denial,
    )

    allowed = None if scoped is None else set(scoped)
    try:
        result = build_certificate_export(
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
