"""Audit log endpoints.

GET /audit-log — bounded, site-scoped change history explorer.
GET /audit-log/export — redacted CSV/JSON evidence with manifest + checksum.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    require_permission,
)
from app.models.audit_log import AuditLogListResponse
from app.services.audit_explorer import (
    EXPORT_FORMATS,
    AuditQueryFilters,
    export_audit_evidence,
    query_audit_rows,
    record_list_access,
    row_to_read,
)
from app.services.audit_registry import AUDIT_LIST_DEFAULT_LIMIT, AUDIT_LIST_MAX_LIMIT
from app.services.audit_service import record_registered

router = APIRouter(prefix="/audit-log", tags=["audit"])


def _filters(
    *,
    entity_type: str | None,
    entity_id: str | None,
    centre_id: str | None,
    event_class: str | None,
    action: str | None,
    source: str | None,
    correlation_id: str | None,
) -> AuditQueryFilters:
    return AuditQueryFilters(
        entity_type=entity_type,
        entity_id=entity_id,
        centre_id=centre_id,
        event_class=event_class,
        action=action,
        source=source,
        correlation_id=correlation_id,
    )


@router.get(
    "",
    response_model=AuditLogListResponse,
    dependencies=[Depends(require_permission("audit.read"))],
)
def list_audit_log(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    entity_type: str | None = Query(default=None),
    entity_id: str | None = Query(default=None),
    centre_id: str | None = Query(default=None),
    event_class: str | None = Query(default=None),
    action: str | None = Query(default=None),
    source: str | None = Query(default=None),
    correlation_id: str | None = Query(default=None),
    limit: int = Query(default=AUDIT_LIST_DEFAULT_LIMIT, le=AUDIT_LIST_MAX_LIMIT),
    offset: int = Query(default=0, ge=0),
) -> AuditLogListResponse:
    scoped = allowed_centre_ids(access, centre_id)
    if scoped is not None and not scoped:
        return AuditLogListResponse(total=0, items=[])

    filters = _filters(
        entity_type=entity_type,
        entity_id=entity_id,
        centre_id=centre_id,
        event_class=event_class,
        action=action,
        source=source,
        correlation_id=correlation_id,
    )
    total, rows = query_audit_rows(db, filters=filters, scoped=scoped, limit=limit, offset=offset)
    record_list_access(
        db,
        actor_id=current_user.id,
        filters=filters,
        scoped=scoped,
        total=total,
        limit=limit,
        offset=offset,
    )
    return AuditLogListResponse(total=total, items=[row_to_read(r) for r in rows])


@router.get(
    "/export",
    responses={
        200: {
            "content": {
                "text/csv": {},
                "application/json": {},
            }
        }
    },
    dependencies=[Depends(require_permission("audit.read"))],
)
def export_audit_log(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    format: str = Query(default="csv", pattern="^(csv|json)$"),
    entity_type: str | None = Query(default=None),
    entity_id: str | None = Query(default=None),
    centre_id: str | None = Query(default=None),
    event_class: str | None = Query(default=None),
    action: str | None = Query(default=None),
    source: str | None = Query(default=None),
    correlation_id: str | None = Query(default=None),
    limit: int = Query(default=AUDIT_LIST_MAX_LIMIT, le=AUDIT_LIST_MAX_LIMIT, ge=1),
) -> Response:
    """Download redacted audit evidence with checksum + manifest headers."""
    if format not in EXPORT_FORMATS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="format must be csv or json",
        )
    scoped = allowed_centre_ids(access, centre_id)
    filters = _filters(
        entity_type=entity_type,
        entity_id=entity_id,
        centre_id=centre_id,
        event_class=event_class,
        action=action,
        source=source,
        correlation_id=correlation_id,
    )
    if scoped is not None and not scoped:
        record_registered(
            db,
            action="audit.log.export.denied",
            entity_type="audit_log_export",
            entity_id="denied",
            actor_id=current_user.id,
            centre_id=centre_id,
            field="scope",
            new_value="empty_centre_scope",
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No centre scope available for audit export",
        )

    result = export_audit_evidence(
        db,
        actor_id=current_user.id,
        filters=filters,
        scoped=scoped,
        export_format=format,
        limit=limit,
    )
    headers = {
        "Content-Disposition": f'attachment; filename="{result.filename}"',
        "X-Checksum-SHA256": result.checksum_sha256,
        "X-Generation-Id": result.generation_id,
        "X-Generated-At": result.generated_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "X-Classification": result.classification,
        "X-Row-Count": str(result.row_count),
        "X-Filter-Scope": json.dumps(result.filter_scope, sort_keys=True),
        "X-Manifest": json.dumps(result.manifest, sort_keys=True),
    }
    return Response(content=result.body, media_type=result.media_type, headers=headers)
