"""Audit log endpoints.

GET /audit-log — filterable change history (who changed what, when), across
whatever entities call app.services.audit_service.record_audit.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    require_permission,
)
from app.core.sql import full_name_expr
from app.models.audit_log import AuditLogListResponse, AuditLogRead
from app.services.audit_contract import redact_reason, redact_value
from app.services.audit_registry import AUDIT_LIST_DEFAULT_LIMIT, AUDIT_LIST_MAX_LIMIT

router = APIRouter(prefix="/audit-log", tags=["audit"])


def _record(row) -> AuditLogRead:
    return AuditLogRead(
        id=row.id,
        entity_type=row.entity_type,
        entity_id=row.entity_id,
        action=row.action,
        event_class=row.event_class,
        source=row.source,
        schema_version=row.schema_version,
        field=row.field,
        old_value=redact_value(row.field, row.old_value),
        new_value=redact_value(row.field, row.new_value),
        correlation_id=row.correlation_id,
        reason=redact_reason(row.reason),
        subject_version=row.subject_version,
        redaction_policy=row.redaction_policy,
        centre_id=row.centre_id,
        actor_name=(row.actor_name or None),
        created_at=row.created_at,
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
    limit: int = Query(default=AUDIT_LIST_DEFAULT_LIMIT, le=AUDIT_LIST_MAX_LIMIT),
    offset: int = Query(default=0),
) -> AuditLogListResponse:
    scoped = allowed_centre_ids(access, centre_id)
    if scoped is not None and not scoped:
        return AuditLogListResponse(total=0, items=[])

    where = ["1=1"]
    params: dict = {}
    if scoped is not None:
        ph = ",".join(f":c{i}" for i in range(len(scoped)))
        # NULL centre_id rows (e.g. national-level user/role changes) are only
        # visible to callers who aren't centre-scoped in the first place.
        where.append(f"a.centre_id IN ({ph})")
        for i, cid in enumerate(scoped):
            params[f"c{i}"] = cid
    if entity_type:
        where.append("a.entity_type = :etype")
        params["etype"] = entity_type
    if entity_id:
        where.append("a.entity_id = :eid")
        params["eid"] = entity_id
    w = " AND ".join(where)
    select_sql = (
        "SELECT a.id, a.entity_type, a.entity_id, a.action, a.event_class, a.source, "
        "a.schema_version, a.field, a.old_value, a.new_value, a.correlation_id, a.reason, "
        "a.subject_version, a.redaction_policy, a.centre_id, a.created_at, "
        f"{full_name_expr('u.first_name', 'u.last_name', db)} AS actor_name "
        "FROM audit_log a LEFT JOIN user u ON u.id = a.created_by"
    )

    total = db.execute(text(f"SELECT COUNT(*) FROM audit_log a WHERE {w}"), params).scalar()
    rows = db.execute(
        text(f"{select_sql} WHERE {w} ORDER BY a.created_at DESC LIMIT :lim OFFSET :off"),
        {**params, "lim": limit, "off": offset},
    ).all()
    return AuditLogListResponse(total=int(total or 0), items=[_record(r) for r in rows])
