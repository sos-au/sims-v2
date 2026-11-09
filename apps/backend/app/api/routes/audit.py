"""Audit log endpoints.

GET /audit-log — bounded, site-scoped change history explorer.
GET /audit-log/export — redacted CSV/JSON evidence with manifest + checksum.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids_for_permission,
)
from app.core.time import as_utc, utc_now
from app.models.audit_log import (
    AuditDenialCoalesce,
    AuditFilterOptions,
    AuditLogListResponse,
)
from app.models.centre import Centre
from app.services.audit_explorer import (
    AuditQueryFilters,
    centre_reference_map_for_rows,
    entity_id_for_reference,
    entity_ids_for_name,
    entity_references_for_rows,
    export_audit_evidence,
    id_card_ids_for_reference,
    query_audit_rows,
    record_list_access,
    reference_from_screen_text,
    row_to_plain,
    value_ids_for_rows,
)
from app.services.audit_labels import filter_options
from app.services.audit_registry import (
    AUDIT_LIST_DEFAULT_LIMIT,
    AUDIT_LIST_MAX_LIMIT,
    AUDIT_LIST_MAX_OFFSET,
)
from app.services.audit_service import record_registered
from app.services.display_time import database_time_zone

router = APIRouter(prefix="/audit-log", tags=["audit"])


class AuditFilterQuery(BaseModel):
    entity_type: str | None = Field(default=None, max_length=40)
    entity_reference: str | None = Field(default=None, max_length=255)
    centre_id: str | None = Field(default=None, max_length=36)
    event_class: str | None = Field(default=None, max_length=32)
    action: str | None = Field(default=None, max_length=40)
    source: str | None = Field(default=None, max_length=32)
    correlation_id: str | None = Field(default=None, max_length=64)


class AuditListQuery(AuditFilterQuery):
    limit: int = Field(default=AUDIT_LIST_DEFAULT_LIMIT, ge=1, le=AUDIT_LIST_MAX_LIMIT)
    offset: int = Field(default=0, ge=0, le=AUDIT_LIST_MAX_OFFSET)
    snapshot_at: datetime | None = None


class AuditExportQuery(AuditFilterQuery):
    format: Literal["csv", "json"] = "csv"
    limit: int = Field(default=AUDIT_LIST_MAX_LIMIT, ge=1, le=AUDIT_LIST_MAX_LIMIT)


def _require_audit_permission(permission: str, denied_action: str):
    def dependency(
        db: SessionDep,
        current_user: CurrentUser,
        access: CurrentAccess,
    ) -> CurrentAccess:
        if permission not in access.all_permissions:
            _record_denied_access(
                db,
                action=denied_action,
                entity_type="audit_log_query",
                entity_id="denied",
                actor_id=current_user.id,
                field="permission",
                new_value=permission,
                coalesce_key=f"permission:{permission}",
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires permission: {permission}",
            )
        return access

    return dependency


def _record_denied_access(
    db: SessionDep,
    *,
    action: str,
    entity_type: str,
    entity_id: str,
    actor_id: str,
    centre_id: str | None = None,
    field: str,
    new_value: str,
    coalesce_key: str,
) -> None:
    now = utc_now()
    bucket = now.replace(second=0, microsecond=0).isoformat()
    gate_key = f"{bucket}:{action}:{actor_id}:{coalesce_key}"
    db.execute(
        delete(AuditDenialCoalesce).where(
            AuditDenialCoalesce.recorded_at < now - timedelta(minutes=2)
        )
    )
    db.add(AuditDenialCoalesce(key=gate_key, recorded_at=now))
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        message = str(exc.orig or exc).upper()
        if "UNIQUE" not in message and "DUPLICATE" not in message:
            raise
        return
    record_registered(
        db,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_id=actor_id,
        centre_id=centre_id,
        field=field,
        new_value=new_value,
        correlation_id=coalesce_key,
    )
    db.commit()


def _scope_digest(centre_id: str | None) -> str:
    value = centre_id or "<all>"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]


def _stable_snapshot_at(
    requested: datetime | None,
    now: datetime,
    *,
    second_precision: bool,
) -> datetime:
    bounded = min(as_utc(requested or now), as_utc(now))
    if not second_precision:
        return bounded
    if requested is None or bounded.microsecond:
        return bounded.replace(microsecond=0) - timedelta(seconds=1)
    return bounded


def _persisted_centre_id(db: SessionDep, centre_id: str | None) -> str | None:
    if centre_id is None or db.get(Centre, centre_id) is not None:
        return centre_id
    return None


def _resolved_entity_id(
    db: SessionDep,
    *,
    entity_type: str | None,
    entity_id: str | None,
    entity_reference: str | None,
    centre_id: str | None,
    scoped_centre_ids: set[str] | None,
) -> tuple[str, ...]:
    if entity_reference is None:
        return (entity_id,) if entity_id else ()
    if not entity_reference.strip():
        return ()
    entity_reference = reference_from_screen_text(entity_reference)
    single = entity_id_for_reference(
        db,
        entity_type=entity_type,
        reference=entity_reference,
        centre_id=centre_id,
        scoped_centre_ids=scoped_centre_ids,
    )
    if single:
        return (single,)
    cards = (
        id_card_ids_for_reference(
            db,
            reference=entity_reference,
            centre_id=centre_id,
            scoped_centre_ids=scoped_centre_ids,
        )
        if entity_type in {None, "id_card"}
        else ()
    )
    if cards:
        return cards
    return entity_ids_for_name(
        db,
        name=entity_reference,
        entity_type=entity_type,
        centre_id=centre_id,
        scoped_centre_ids=scoped_centre_ids,
    )


def _filters(
    *,
    entity_type: str | None,
    entity_id: str | None,
    entity_ids: tuple[str, ...],
    entity_reference: str | None,
    entity_reference_not_found: bool,
    centre_id: str | None,
    centre_reference: str | None,
    event_class: str | None,
    action: str | None,
    source: str | None,
    correlation_id: str | None,
) -> AuditQueryFilters:
    return AuditQueryFilters(
        entity_type=entity_type,
        entity_id=entity_id,
        entity_ids=entity_ids,
        entity_reference=entity_reference,
        entity_reference_not_found=entity_reference_not_found,
        centre_id=centre_id,
        centre_reference=centre_reference,
        event_class=event_class,
        action=action,
        source=source,
        correlation_id=correlation_id,
    )


@router.get(
    "/filter-options",
    response_model=AuditFilterOptions,
    dependencies=[Depends(_require_audit_permission("audit.read", "audit.log.list.denied"))],
)
def audit_filter_options() -> dict[str, list[dict[str, str]]]:
    """Plain-word choices for the activity log filters."""
    return filter_options()


@router.get(
    "",
    response_model=AuditLogListResponse,
    dependencies=[Depends(_require_audit_permission("audit.read", "audit.log.list.denied"))],
)
def list_audit_log(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    query: Annotated[AuditListQuery, Depends()],
) -> AuditLogListResponse:
    requested_centre_id = _persisted_centre_id(db, query.centre_id)
    if query.centre_id is not None and requested_centre_id is None:
        _record_denied_access(
            db,
            action="audit.log.list.denied",
            entity_type="audit_log_query",
            entity_id="denied",
            actor_id=current_user.id,
            field="scope",
            new_value="unknown_centre",
            coalesce_key="scope:unknown-centre",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this centre's data.",
        )
    try:
        scoped = allowed_centre_ids_for_permission(access, "audit.read", requested_centre_id)
    except HTTPException:
        _record_denied_access(
            db,
            action="audit.log.list.denied",
            entity_type="audit_log_query",
            entity_id="denied",
            actor_id=current_user.id,
            centre_id=None,
            field="scope",
            new_value="outside_centre_scope",
            coalesce_key=f"scope:{_scope_digest(requested_centre_id)}",
        )
        raise
    if scoped is not None and not scoped:
        return AuditLogListResponse(
            total=0,
            items=[],
            snapshot_at=_stable_snapshot_at(
                None,
                utc_now(),
                second_precision=db.get_bind().dialect.name == "mysql",
            ),
        )

    now = utc_now()
    snapshot_at = _stable_snapshot_at(
        query.snapshot_at,
        now,
        second_precision=db.get_bind().dialect.name == "mysql",
    )

    resolved_entity_ids = _resolved_entity_id(
        db,
        entity_type=query.entity_type,
        entity_id=None,
        entity_reference=query.entity_reference,
        centre_id=requested_centre_id,
        scoped_centre_ids=scoped,
    )
    filters = _filters(
        entity_type=query.entity_type,
        entity_id=resolved_entity_ids[0] if len(resolved_entity_ids) == 1 else None,
        entity_ids=resolved_entity_ids if len(resolved_entity_ids) > 1 else (),
        entity_reference=query.entity_reference,
        entity_reference_not_found=(query.entity_reference is not None and not resolved_entity_ids),
        centre_id=query.centre_id,
        centre_reference=(
            db.get(Centre, requested_centre_id).name if requested_centre_id else None
        ),
        event_class=query.event_class,
        action=query.action,
        source=query.source,
        correlation_id=query.correlation_id,
    )
    total, rows = query_audit_rows(
        db,
        filters=filters,
        scoped=scoped,
        limit=query.limit,
        offset=query.offset,
        snapshot_at=snapshot_at,
    )
    record_list_access(
        db,
        actor_id=current_user.id,
        filters=filters,
        scoped=scoped,
        total=total,
        limit=query.limit,
        offset=query.offset,
        snapshot_at=snapshot_at,
    )
    entity_references = entity_references_for_rows(db, rows)
    centre_references = centre_reference_map_for_rows(db, rows)
    zone = database_time_zone(db)
    value_ids = value_ids_for_rows(db, rows)
    return AuditLogListResponse(
        total=total,
        items=[
            row_to_plain(
                row,
                zone=zone,
                ids=value_ids,
                entity_reference=entity_references.get((row.entity_type, row.entity_id)),
                centre_reference=centre_references.get(row.centre_id),
            )
            for row in rows
        ],
        snapshot_at=snapshot_at,
    )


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
    dependencies=[Depends(_require_audit_permission("audit.read", "audit.log.export.denied"))],
)
def export_audit_log(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    query: Annotated[AuditExportQuery, Depends()],
) -> Response:
    """Download redacted audit evidence with checksum + manifest headers."""
    requested_centre_id = _persisted_centre_id(db, query.centre_id)
    if query.centre_id is not None and requested_centre_id is None:
        _record_denied_access(
            db,
            action="audit.log.export.denied",
            entity_type="audit_log_export",
            entity_id="denied",
            actor_id=current_user.id,
            field="scope",
            new_value="unknown_centre",
            coalesce_key="scope:unknown-centre",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this centre's data.",
        )
    try:
        scoped = allowed_centre_ids_for_permission(access, "audit.read", requested_centre_id)
    except HTTPException:
        _record_denied_access(
            db,
            action="audit.log.export.denied",
            entity_type="audit_log_export",
            entity_id="denied",
            actor_id=current_user.id,
            centre_id=None,
            field="scope",
            new_value="outside_centre_scope",
            coalesce_key=f"scope:{_scope_digest(requested_centre_id)}",
        )
        raise
    resolved_entity_ids = _resolved_entity_id(
        db,
        entity_type=query.entity_type,
        entity_id=None,
        entity_reference=query.entity_reference,
        centre_id=requested_centre_id,
        scoped_centre_ids=scoped,
    )
    filters = _filters(
        entity_type=query.entity_type,
        entity_id=resolved_entity_ids[0] if len(resolved_entity_ids) == 1 else None,
        entity_ids=resolved_entity_ids if len(resolved_entity_ids) > 1 else (),
        entity_reference=query.entity_reference,
        entity_reference_not_found=(query.entity_reference is not None and not resolved_entity_ids),
        centre_id=query.centre_id,
        centre_reference=(
            db.get(Centre, requested_centre_id).name if requested_centre_id else None
        ),
        event_class=query.event_class,
        action=query.action,
        source=query.source,
        correlation_id=query.correlation_id,
    )
    if scoped is not None and not scoped:
        _record_denied_access(
            db,
            action="audit.log.export.denied",
            entity_type="audit_log_export",
            entity_id="denied",
            actor_id=current_user.id,
            centre_id=None,
            field="scope",
            new_value="empty_centre_scope",
            coalesce_key="scope:no-centre-scope",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No centre scope available for audit export",
        )

    result = export_audit_evidence(
        db,
        actor_id=current_user.id,
        filters=filters,
        scoped=scoped,
        export_format=query.format,
        limit=query.limit,
    )
    headers = {
        "Content-Disposition": f'attachment; filename="{result.filename}"',
        "X-Checksum-SHA256": result.checksum_sha256,
        "X-Generated-At": result.generated_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "X-Classification": result.classification,
        "X-Row-Count": str(result.row_count),
        "X-Matched-Row-Count": str(result.matched_row_count),
        "X-Truncated": str(result.truncated).lower(),
        "X-Filter-Scope": json.dumps(result.filter_scope, sort_keys=True),
        "X-Manifest": json.dumps(result.manifest, sort_keys=True),
    }
    return Response(content=result.body, media_type=result.media_type, headers=headers)
