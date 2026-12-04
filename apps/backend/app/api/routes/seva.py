"""Seva (assignment) endpoints.

GET    /seva         — paged assignment changelist (legacy Seva admin equivalent)
GET    /seva/export  — assignment changelist CSV (Spec 10 EXP-05)
GET    /seva/{id}    — get a single seva record (enriched)
PATCH  /seva/{id}    — update a seva (serves both "edit" and "finish")
POST   /seva/bulk-assign — assign one seva to many sevadars (atomic)
POST   /seva/bulk-finish — finish many seva with one end date (atomic)

Seva are created and listed per-sevadar under
``/sevadars/{sevadar_id}/seva`` (see ``sevadars.py``); the nontrivial logic
lives in ``app.services.seva_service``.

"Finish" a seva = PATCH with ``{"status": "CLOSED", "end_date": "<date>"}``.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlmodel import SQLModel

from app.api.deps import (
    CurrentAccess,
    CurrentAuthSession,
    CurrentUser,
    SessionDep,
    allowed_centre_ids_for_permission,
    assert_centre_access,
    require_permission,
    require_totp_assurance,
)
from app.models.centre import Centre
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import Event
from app.services import seva_service
from app.services.export_presentation import public_export_headers
from app.services.seva_assignment_list_export import (
    build_seva_assignment_list_export,
    freeze_filter_scope,
    list_seva_assignment_rows,
    record_export_denied,
)
from app.services.seva_service import (
    BulkSevaAssignBody,
    BulkSevaFinishBody,
    SevaCreateBody,
    SevaRecord,
    SevaUpdateBody,
)

router = APIRouter(prefix="/seva", tags=["seva"])


class SevaExportFilters(BaseModel):
    centre_id: str | None = Field(default=None, max_length=36)
    category: str | None = Field(default=None, max_length=100)
    status_filter: SevaStatus | None = Field(default=None, alias="status")
    role: SevaRole | None = None
    seva_area_id: str | None = Field(default=None, max_length=36)
    event_id: str | None = Field(default=None, max_length=36)
    search: str | None = Field(default=None, max_length=100)
    ids: str | None = Field(default=None, max_length=8000)
    limit: int = Field(default=10000, ge=1, le=10000)


class SevaAssignmentRow(SQLModel):
    """One row of the Seva Assignments changelist."""

    id: str
    sevadar_id: str
    sevadar_ref: str | None = None
    simsv1_sevadar_id: int | None = None
    card_id: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    mobile: str | None = None
    photo_url: str | None = None
    centre_id: str
    centre_name: str
    seva_area_id: str
    category: str | None = None
    area: str | None = None
    sub_area: str | None = None
    role: str
    status: str
    start_date: str | None = None
    end_date: str | None = None
    event_id: str
    event_name: str | None = None
    comments: str | None = None


class SevaAssignmentListResponse(SQLModel):
    total: int
    items: list[SevaAssignmentRow]


def _seva_centre_id(db, seva_id: str) -> str | None:
    """Resolve ops centre of a seva assignment (via its event)."""
    row = db.execute(
        text(
            "SELECT e.centre_id FROM seva sv JOIN event e ON e.id = sv.event_id WHERE sv.id = :sid"
        ),
        {"sid": seva_id},
    ).first()
    return row[0] if row else None


@router.get(
    "",
    response_model=SevaAssignmentListResponse,
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def list_seva_assignments(
    *,
    db: SessionDep,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None, max_length=36),
    category: str | None = Query(default=None, max_length=100),
    status_filter: SevaStatus | None = Query(default=None, alias="status"),
    role: SevaRole | None = None,
    seva_area_id: str | None = Query(default=None, max_length=36),
    event_id: str | None = Query(default=None, max_length=36),
    search: str | None = Query(default=None, max_length=100),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
) -> SevaAssignmentListResponse:
    """Paged seva assignment changelist across sevadars (legacy Seva page)."""
    scoped = allowed_centre_ids_for_permission(access, "sevadar.read", centre_id)
    allowed = None if scoped is None else set(scoped)
    total, rows = list_seva_assignment_rows(
        db,
        allowed_centres=allowed,
        category=category,
        status=status_filter.value if status_filter else None,
        role=role.value if role else None,
        seva_area_id=seva_area_id,
        event_id=event_id,
        search=search,
        offset=offset,
        limit=limit,
    )
    return SevaAssignmentListResponse(
        total=total,
        items=[
            SevaAssignmentRow(
                id=r.id,
                sevadar_id=r.sevadar_id,
                sevadar_ref=r.sevadar_ref,
                simsv1_sevadar_id=r.simsv1_sevadar_id,
                card_id=r.card_id,
                first_name=r.first_name,
                last_name=r.last_name,
                mobile=r.mobile,
                photo_url=r.photo_url,
                centre_id=r.centre_id,
                centre_name=r.centre_name,
                seva_area_id=r.seva_area_id,
                category=r.category,
                area=r.area,
                sub_area=r.sub_area,
                role=r.role,
                status=r.status,
                start_date=r.start_date,
                end_date=r.end_date,
                event_id=r.event_id,
                event_name=r.event_name,
                comments=r.comments,
            )
            for r in rows
        ],
    )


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
    seva_ids = (
        [part.strip() for part in filters.ids.split(",") if part.strip()] if filters.ids else None
    )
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
                db,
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
                db,
                allowed_centres={filters.centre_id},
                **filter_kwargs,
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
                **filter_kwargs,
            ),
            reason="totp_assurance",
        )

    require_totp_assurance(
        auth_session,
        permission="seva.export",
        on_denied=record_totp_denial,
    )

    allowed = None if scoped is None else set(scoped)
    try:
        result = build_seva_assignment_list_export(
            db,
            actor_id=current_user.id,
            allowed_centres=allowed,
            centre_id_for_audit=filters.centre_id,
            seva_ids=seva_ids,
            **filter_kwargs,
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


@router.post(
    "/bulk-assign",
    response_model=list[SevaRecord],
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def bulk_assign_seva(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: BulkSevaAssignBody,
) -> list[SevaRecord]:
    """Assign the same seva to many sevadars — all-or-nothing.

    Legacy admin semantics: every sevadar is validated before any row is
    written, then one commit persists (or rolls back) the whole batch.
    """
    event = db.get(Event, body.event_id) if body.event_id else None
    if event is not None:
        assert_centre_access(access, event.centre_id)
    assign_body = SevaCreateBody(
        event_id=body.event_id,
        seva_area_id=body.seva_area_id,
        role=body.role,
        start_date=body.start_date,
        comments=body.comments,
    )
    return seva_service.bulk_create_seva(db, body.sevadar_ids, assign_body, current_user.id)


@router.post(
    "/bulk-finish",
    response_model=list[SevaRecord],
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def bulk_finish_seva(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: BulkSevaFinishBody,
) -> list[SevaRecord]:
    """Finish (close) many seva with a shared end date — all-or-nothing."""
    for seva_id in body.seva_ids:
        centre_id = _seva_centre_id(db, seva_id)
        if centre_id is not None:
            assert_centre_access(access, centre_id)
    return seva_service.bulk_finish_seva(db, body.seva_ids, body.end_date, current_user.id)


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
    if seva is None or seva.deleted_at is not None:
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
    ``end_date``, ``status``, ``comments``. Role/status are validated against
    the enums; a blank comment clears the stored one.
    """
    seva = db.get(Seva, seva_id)
    if seva is None or seva.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seva not found.")
    assert_centre_access(access, _seva_centre_id(db, seva_id))
    return seva_service.update_seva(db, seva_id, body, current_user.id)
