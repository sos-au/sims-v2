"""Sevadar Attendance Report routes (Spec 10 RPT-01).

Read-only report under /reports/attendance. CSV export requires
``reports.attendance.export`` (never implied by read) plus TOTP step-up.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status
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
from app.services.export_presentation import public_export_headers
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
    quarter: list[Annotated[int, Field(ge=1, le=4)]] | None = Field(default=None, max_length=4)
    weekday: list[Annotated[int, Field(ge=1, le=7)]] | None = Field(
        default=None,
        max_length=7,
        description="ISO weekdays: 1=Monday … 7=Sunday",
    )
    weekend: bool | None = None
    event_type_id: str | None = Field(default=None, max_length=36)
    category: str | None = Field(default=None, max_length=100)
    seva_area_id: str | None = Field(default=None, max_length=36)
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
        "event_type_id": filters.event_type_id,
        "category": filters.category,
        "seva_area_id": filters.seva_area_id,
        "limit": filters.limit,
    }


def _denied_scope(
    db: SessionDep,
    filters: SevadarAttendanceReportFilters,
    *,
    allowed_centres: set[str] | None,
    date_from: date | None,
    date_to: date | None,
) -> dict:
    return freeze_filter_scope(
        db,
        allowed_centres=allowed_centres,
        centre_id=filters.centre_id,
        date_from=date_from,
        date_to=date_to,
        search=filters.search,
        year=filters.year,
        quarter=filters.quarter,
        weekday=filters.weekday,
        weekend=filters.weekend,
        event_type_id=filters.event_type_id,
        category=filters.category,
        seva_area_id=filters.seva_area_id,
        limit=filters.limit,
    )


@router.get(
    "",
    response_model=SevadarAttendanceReportResponse,
)
def get_sevadar_attendance_report(
    *,
    db: SessionDep,
    access: CurrentAccess,
    filters: Annotated[SevadarAttendanceReportFilters, Query()],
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
    filters: Annotated[SevadarAttendanceReportFilters, Query()],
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
            filter_scope=_denied_scope(
                db, filters, allowed_centres=audit_centres, date_from=start, date_to=end
            ),
            reason="reports.attendance.export",
        )
        raise

    if filters.centre_id is not None and db.get(Centre, filters.centre_id) is None:
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=None,
            filter_scope=_denied_scope(
                db,
                filters,
                allowed_centres={filters.centre_id},
                date_from=filters.date_from,
                date_to=filters.date_to,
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
        )
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=filters.centre_id,
            filter_scope=_denied_scope(
                db,
                filters,
                allowed_centres=None if scoped is None else set(scoped),
                date_from=start,
                date_to=end,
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

    return Response(
        content=result.body,
        media_type="text/csv; charset=utf-8",
        headers=public_export_headers(result),
    )
