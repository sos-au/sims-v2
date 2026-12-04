"""Allocation-gap report routes (Decision 029 / Plan 25 Packages 2–3).

Read-only GET for the report. CSV export is a separate permission and never
mutates demand or seva. Write methods are rejected by FastAPI method routing.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.deps import (
    CurrentAccess,
    CurrentAuthSession,
    CurrentUser,
    SessionDep,
    allowed_centre_ids_for_permission,
    require_totp_assurance,
)
from app.models.allocation_report import AllocationReportFilters
from app.models.centre import Centre
from app.services.allocation_report import AllocationReportResponse, build_allocation_report
from app.services.allocation_report_export import (
    build_allocation_export,
    freeze_filter_scope,
    record_export_denied,
)
from app.services.allocation_report_people import AllocationDemandPeople, demand_people
from app.services.export_presentation import public_export_headers

router = APIRouter(prefix="/reports/allocation", tags=["reports-allocation"])


@router.get("/demands/{demand_id}/people", response_model_exclude_unset=True)
def get_allocation_demand_people(
    demand_id: str,
    db: SessionDep,
    access: CurrentAccess,
    response: Response,
) -> AllocationDemandPeople:
    allowed = allowed_centre_ids_for_permission(access, "reports.allocation.read")
    response.headers["Cache-Control"] = "private, no-store"
    return demand_people(db, demand_id, access, allowed)


@router.get(
    "",
    response_model=AllocationReportResponse,
)
def get_allocation_report(
    *,
    db: SessionDep,
    access: CurrentAccess,
    filters: Annotated[AllocationReportFilters, Depends()],
) -> AllocationReportResponse:
    scoped = allowed_centre_ids_for_permission(access, "reports.allocation.read", filters.centre_id)
    allowed = None if scoped is None else set(scoped)
    try:
        return build_allocation_report(
            db,
            allowed_centres=allowed,
            access=access,
            event_id=filters.event_id,
            category_id=filters.category_id,
            area_id=filters.area_id,
            sub_area_id=filters.sub_area_id,
            limit=filters.limit,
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
            "description": "CSV allocation report",
        }
    },
)
def export_allocation_report(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    filters: Annotated[AllocationReportFilters, Depends()],
) -> Response:
    """CSV export — requires ``reports.allocation.export`` (not implied by read)."""
    try:
        scoped = allowed_centre_ids_for_permission(
            access, "reports.allocation.export", filters.centre_id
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
            centre_id=(
                filters.centre_id
                if filters.centre_id is not None and db.get(Centre, filters.centre_id) is not None
                else None
            ),
            filter_scope=freeze_filter_scope(
                db,
                allowed_centres=audit_centres,
                event_id=filters.event_id,
                category_id=filters.category_id,
                area_id=filters.area_id,
                sub_area_id=filters.sub_area_id,
                limit=filters.limit,
            ),
            reason="reports.allocation.export",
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
                event_id=filters.event_id,
                category_id=filters.category_id,
                area_id=filters.area_id,
                sub_area_id=filters.sub_area_id,
                limit=filters.limit,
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
                event_id=filters.event_id,
                category_id=filters.category_id,
                area_id=filters.area_id,
                sub_area_id=filters.sub_area_id,
                limit=filters.limit,
            ),
            reason="totp_assurance",
        )

    require_totp_assurance(
        auth_session,
        permission="reports.allocation.export",
        on_denied=record_totp_denial,
    )
    allowed = None if scoped is None else set(scoped)

    try:
        result = build_allocation_export(
            db,
            actor_id=current_user.id,
            allowed_centres=allowed,
            event_id=filters.event_id,
            category_id=filters.category_id,
            area_id=filters.area_id,
            sub_area_id=filters.sub_area_id,
            limit=filters.limit,
            centre_id_for_audit=filters.centre_id,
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
