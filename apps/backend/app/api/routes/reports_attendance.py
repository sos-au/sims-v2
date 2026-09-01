"""Sevadar Attendance Report routes (Spec 10 RPT-01).

Read-only report under /reports/attendance. CSV export requires
``reports.attendance.export`` (never implied by read) plus TOTP step-up.
"""

from __future__ import annotations

import json
from datetime import UTC, date
from typing import Annotated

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
from app.services.sevadar_attendance_report import (
    SevadarAttendanceReportResponse,
    build_sevadar_attendance_export,
    build_sevadar_attendance_report,
    freeze_filter_scope,
    record_export_denied,
    resolve_date_bounds,
)

router = APIRouter(prefix="/reports/attendance", tags=["reports-attendance"])


class SevadarAttendanceReportFilters(BaseModel):
    centre_id: str | None = None
    search: str | None = Field(default=None, max_length=100)
    date_from: date | None = None
    date_to: date | None = None
    year: int | None = Field(default=None, ge=1900, le=2100)
    quarter: int | None = Field(default=None, ge=1, le=4)
    weekday: int | None = Field(
        default=None,
        ge=1,
        le=7,
        description="ISO weekday: 1=Monday … 7=Sunday",
    )
    weekend: bool | None = None
    seva_area_id: str | None = None
    limit: int = Field(default=2000, ge=1, le=10000)


def _build_kwargs(filters: SevadarAttendanceReportFilters) -> dict:
    return {
        "centre_id": filters.centre_id,
        "search": filters.search,
        "date_from": filters.date_from,
        "date_to": filters.date_to,
        "year": filters.year,
        "quarter": filters.quarter,
        "weekday": filters.weekday,
        "weekend": filters.weekend,
        "seva_area_id": filters.seva_area_id,
        "limit": filters.limit,
    }


@router.get(
    "",
    response_model=SevadarAttendanceReportResponse,
)
def get_sevadar_attendance_report(
    *,
    db: SessionDep,
    access: CurrentAccess,
    filters: Annotated[SevadarAttendanceReportFilters, Depends()],
) -> SevadarAttendanceReportResponse:
    scoped = allowed_centre_ids_for_permission(access, "reports.attendance.read", filters.centre_id)
    allowed = None if scoped is None else set(scoped)
    try:
        return build_sevadar_attendance_report(
            db, allowed_centres=allowed, **_build_kwargs(filters)
        )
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
            "description": "CSV sevadar attendance report",
        }
    },
)
def export_sevadar_attendance_report(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    filters: Annotated[SevadarAttendanceReportFilters, Depends()],
) -> Response:
    try:
        scoped = allowed_centre_ids_for_permission(
            access, "reports.attendance.export", filters.centre_id
        )
    except HTTPException:
        try:
            start, end = resolve_date_bounds(
                date_from=filters.date_from,
                date_to=filters.date_to,
                year=filters.year,
                quarter=filters.quarter,
            )
        except ValueError:
            start, end = filters.date_from, filters.date_to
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
                allowed_centres=audit_centres,
                date_from=start,
                search=filters.search,
                date_to=end,
                year=filters.year,
                quarter=filters.quarter,
                weekday=filters.weekday,
                weekend=filters.weekend,
                seva_area_id=filters.seva_area_id,
                limit=filters.limit,
            ),
            reason="reports.attendance.export",
        )
        raise

    if filters.centre_id is not None and db.get(Centre, filters.centre_id) is None:
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=None,
            filter_scope=freeze_filter_scope(
                allowed_centres={filters.centre_id},
                date_from=filters.date_from,
                search=filters.search,
                date_to=filters.date_to,
                year=filters.year,
                quarter=filters.quarter,
                weekday=filters.weekday,
                weekend=filters.weekend,
                seva_area_id=filters.seva_area_id,
                limit=filters.limit,
            ),
            reason="invalid_centre",
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="centre_id not found.",
        )

    def record_totp_denial() -> None:
        start, end = resolve_date_bounds(
            date_from=filters.date_from,
            date_to=filters.date_to,
            year=filters.year,
            quarter=filters.quarter,
        )
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=filters.centre_id,
            filter_scope=freeze_filter_scope(
                allowed_centres=None if scoped is None else set(scoped),
                date_from=start,
                date_to=end,
                search=filters.search,
                year=filters.year,
                quarter=filters.quarter,
                weekday=filters.weekday,
                weekend=filters.weekend,
                seva_area_id=filters.seva_area_id,
                limit=filters.limit,
            ),
            reason="totp_assurance",
        )

    require_totp_assurance(
        auth_session,
        permission="reports.attendance.export",
        on_denied=record_totp_denial,
    )

    allowed = None if scoped is None else set(scoped)
    try:
        result = build_sevadar_attendance_export(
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
