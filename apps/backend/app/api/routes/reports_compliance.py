"""Induction + certificate compliance report routes (Spec 10)."""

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
)
from app.models.centre import Centre
from app.services import privileged_assurance
from app.services.compliance_report import (
    WWCC_CERTIFICATE_CODE,
    ComplianceReportResponse,
    ComplianceReportSummary,
    build_compliance_export,
    build_compliance_report,
    freeze_filter_scope,
    record_export_denied,
)

router = APIRouter(prefix="/reports/compliance", tags=["reports-compliance"])

InductionStatusFilter = Literal["COMPLETE", "COMPLETE_NO_DATE", "INCOMPLETE"]
CertStatusFilter = Literal["VALID", "EXPIRING", "EXPIRED", "MISSING", "NONE"]


class ComplianceReportFilters(BaseModel):
    centre_id: str | None = Field(default=None, max_length=36)
    certificate_code: str = Field(default=WWCC_CERTIFICATE_CODE, min_length=1, max_length=32)
    lead_days: int = Field(default=30, ge=0, le=365)
    induction_status: InductionStatusFilter | None = None
    certificate_status: CertStatusFilter | None = None
    as_of: date | None = None
    limit: int = Field(default=2000, ge=1, le=10000)


class ComplianceSummaryFilters(BaseModel):
    centre_id: str | None = Field(default=None, max_length=36)
    certificate_code: str = Field(default=WWCC_CERTIFICATE_CODE, min_length=1, max_length=32)
    lead_days: int = Field(default=30, ge=0, le=365)


@router.get(
    "",
    response_model=ComplianceReportResponse,
)
def get_compliance_report(
    *,
    db: SessionDep,
    access: CurrentAccess,
    filters: Annotated[ComplianceReportFilters, Depends()],
) -> ComplianceReportResponse:
    scoped = allowed_centre_ids_for_permission(access, "reports.compliance.read", filters.centre_id)
    allowed = None if scoped is None else set(scoped)
    try:
        return build_compliance_report(
            db,
            allowed_centres=allowed,
            centre_id=filters.centre_id,
            certificate_code=filters.certificate_code,
            lead_days=filters.lead_days,
            induction_status_filter=filters.induction_status,
            certificate_status_filter=filters.certificate_status,
            as_of=filters.as_of,
            limit=filters.limit,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get(
    "/summary",
    response_model=ComplianceReportSummary,
)
def get_compliance_summary(
    *,
    db: SessionDep,
    access: CurrentAccess,
    filters: Annotated[ComplianceSummaryFilters, Depends()],
) -> ComplianceReportSummary:
    """Lightweight summary for dashboard attention cards."""
    scoped = allowed_centre_ids_for_permission(access, "reports.compliance.read", filters.centre_id)
    allowed = None if scoped is None else set(scoped)
    try:
        report = build_compliance_report(
            db,
            allowed_centres=allowed,
            centre_id=filters.centre_id,
            certificate_code=filters.certificate_code,
            lead_days=filters.lead_days,
            limit=10000,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    return report.summary


@router.get(
    "/export",
    response_class=Response,
    responses={
        200: {
            "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}},
            "description": "CSV compliance report",
        }
    },
)
def export_compliance_report(
    *,
    db: SessionDep,
    access: CurrentAccess,
    auth_session: CurrentAuthSession,
    current_user: CurrentUser,
    filters: Annotated[ComplianceReportFilters, Depends()],
) -> Response:
    filter_scope = freeze_filter_scope(
        allowed_centres=None if access.is_national else set(access.centre_ids),
        centre_id=filters.centre_id,
        certificate_code=filters.certificate_code,
        lead_days=filters.lead_days,
        induction_status=filters.induction_status,
        certificate_status=filters.certificate_status,
        as_of=filters.as_of,
        limit=filters.limit,
    )
    try:
        scoped = allowed_centre_ids_for_permission(
            access, "reports.compliance.export", filters.centre_id
        )
    except HTTPException:
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=None,
            filter_scope=filter_scope,
            reason="reports.compliance.export",
        )
        raise
    filter_scope["effective_centres"] = sorted(scoped) if scoped is not None else "ALL"
    if filters.centre_id is not None and db.get(Centre, filters.centre_id) is None:
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=None,
            filter_scope=filter_scope,
            reason="invalid_centre",
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="centre_id not found.",
        )
    if not privileged_assurance.has_totp_assurance(auth_session):
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=filters.centre_id,
            filter_scope=filter_scope,
            reason="totp_assurance",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires TOTP step-up",
        )
    allowed = None if scoped is None else set(scoped)
    try:
        result = build_compliance_export(
            db,
            actor_id=current_user.id,
            allowed_centres=allowed,
            centre_id=filters.centre_id,
            certificate_code=filters.certificate_code,
            lead_days=filters.lead_days,
            induction_status_filter=filters.induction_status,
            certificate_status_filter=filters.certificate_status,
            as_of=filters.as_of,
            limit=filters.limit,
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
