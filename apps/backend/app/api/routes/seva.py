"""Seva (assignment) endpoints.

GET    /seva/export  — assignment changelist CSV (Spec 10 EXP-05)
GET    /seva/{id}    — get a single seva record (enriched)
PATCH  /seva/{id}    — update a seva (serves both "edit" and "finish")

Seva are created and listed per-sevadar under
``/sevadars/{sevadar_id}/seva`` (see ``sevadars.py``); the nontrivial logic
lives in ``app.services.seva_service``.

"Finish" a seva = PATCH with ``{"status": "CLOSED", "end_date": "<date>"}``.
"""

from __future__ import annotations

import json
from datetime import UTC
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.api.deps import (
    CurrentAccess,
    CurrentAuthSession,
    CurrentUser,
    SessionDep,
    allowed_centre_ids_for_permission,
    assert_centre_access,
    require_permission,
)
from app.models.centre import Centre
from app.models.seva import Seva, SevaRole, SevaStatus
from app.services import privileged_assurance, seva_service
from app.services.seva_assignment_list_export import (
    build_seva_assignment_list_export,
    freeze_filter_scope,
    record_export_denied,
)
from app.services.seva_service import SevaRecord, SevaUpdateBody

router = APIRouter(prefix="/seva", tags=["seva"])


class SevaExportFilters(BaseModel):
    centre_id: str | None = Field(default=None, max_length=36)
    category: str | None = Field(default=None, max_length=100)
    status_filter: SevaStatus | None = Field(default=None, alias="status")
    role: SevaRole | None = None
    seva_area_id: str | None = Field(default=None, max_length=36)
    event_id: str | None = Field(default=None, max_length=36)
    search: str | None = Field(default=None, max_length=100)
    limit: int = Field(default=10000, ge=1, le=10000)


def _seva_centre_id(db, seva_id: str) -> str | None:
    """Resolve owning centre of seva (seva -> sevadar -> sangat person)."""
    row = db.execute(
        text(
            "SELECT m.centre_id FROM seva sv "
            "JOIN sevadar s ON s.id = sv.sevadar_id "
            "JOIN sangat m ON m.id = s.sangat_id WHERE sv.id = :sid"
        ),
        {"sid": seva_id},
    ).first()
    return row[0] if row else None


@router.get(
    "/export",
    responses={
        200: {
            "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}},
            "description": "CSV seva assignment changelist export",
        }
    },
)
def export_seva_assignments_csv(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    filters: Annotated[SevaExportFilters, Depends()],
) -> Response:
    """Export seva assignments matching filters (Spec 10 EXP-05).

    Distinct from RPT-04: includes CLOSED/INACTIVE; no certificate columns.
    """
    filter_kwargs = {
        "centre_id": filters.centre_id,
        "category": filters.category,
        "status": filters.status_filter.value if filters.status_filter else None,
        "role": filters.role.value if filters.role else None,
        "seva_area_id": filters.seva_area_id,
        "event_id": filters.event_id,
        "search": filters.search,
        "limit": filters.limit,
    }
    try:
        scoped = allowed_centre_ids_for_permission(access, "seva.export", filters.centre_id)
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
                allowed_centres=audit_centres,
                **filter_kwargs,
            ),
            reason="seva.export",
        )
        raise

    if filters.centre_id is not None and db.get(Centre, filters.centre_id) is None:
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=None,
            filter_scope=freeze_filter_scope(
                allowed_centres={filters.centre_id},
                **filter_kwargs,
            ),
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
            filter_scope=freeze_filter_scope(
                allowed_centres=None if scoped is None else set(scoped),
                **filter_kwargs,
            ),
            reason="totp_assurance",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires TOTP step-up",
        )

    allowed = None if scoped is None else set(scoped)
    try:
        result = build_seva_assignment_list_export(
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


@router.get(
    "/{seva_id}",
    response_model=SevaRecord,
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def get_seva(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, seva_id: str
) -> SevaRecord:
    """Get one seva, enriched with resolved area names + event name."""
    seva = db.get(Seva, seva_id)
    if seva is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seva not found.")
    assert_centre_access(access, _seva_centre_id(db, seva_id))
    return seva_service._to_record(db, seva)


@router.patch(
    "/{seva_id}",
    response_model=SevaRecord,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def update_seva(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    seva_id: str,
    body: SevaUpdateBody,
) -> SevaRecord:
    """Update seva fields. Serves both "edit" and "finish".

    Body (all optional): ``seva_area_id``, ``role``, ``start_date``,
    ``end_date``, ``status``. Role/status are validated against the enums.
    """
    seva = db.get(Seva, seva_id)
    if seva is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seva not found.")
    assert_centre_access(access, _seva_centre_id(db, seva_id))
    return seva_service.update_seva(db, seva_id, body, current_user.id)
