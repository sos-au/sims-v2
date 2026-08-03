"""Allocation-gap report routes (Decision 028 / Plan 24 Package 2).

Read-only GET. Write methods are rejected by FastAPI method routing (405).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.api.deps import (
    CurrentAccess,
    SessionDep,
    allowed_centre_ids,
    require_permission,
)
from app.services.allocation_report import AllocationReportResponse, build_allocation_report

router = APIRouter(prefix="/reports/allocation", tags=["reports-allocation"])


@router.get(
    "",
    response_model=AllocationReportResponse,
    dependencies=[Depends(require_permission("reports.allocation.read"))],
)
def get_allocation_report(
    *,
    db: SessionDep,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
    event_id: str | None = Query(default=None),
    category_id: str | None = Query(default=None),
    area_id: str | None = Query(default=None),
    sub_area_id: str | None = Query(default=None),
) -> AllocationReportResponse:
    scoped = allowed_centre_ids(access, centre_id)
    allowed = None if scoped is None else set(scoped)
    return build_allocation_report(
        db,
        allowed_centres=allowed,
        event_id=event_id,
        category_id=category_id,
        area_id=area_id,
        sub_area_id=sub_area_id,
    )
