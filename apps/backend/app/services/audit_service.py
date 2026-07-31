"""Audit log — record a single changed field for any entity.

Callers write one row per changed field (not one row per action) so history
reads as a clean "field: old -> new" timeline regardless of how many fields a
single request touched.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from sqlmodel import Session

from app.models.audit_log import AuditLog
from app.services.audit_contract import AuditEvent, redact_reason, redact_value


def _stringify(value: Any) -> str | None:
    if value is None:
        return None
    # str(SomeStrEnum.MEMBER) renders as "SomeStrEnum.MEMBER", not the value —
    # unwrap explicitly so history reads as "WAITING", not "WaitlistStatus.WAITING".
    if isinstance(value, Enum):
        return str(value.value)
    return str(value)


def record_audit(
    db: Session,
    *,
    entity_type: str,
    entity_id: str,
    action: str,
    actor_id: str | None,
    centre_id: str | None = None,
    field: str | None = None,
    old_value: Any = None,
    new_value: Any = None,
) -> None:
    """Insert one audit row. Does not commit — caller's existing transaction
    (the mutation this is attached to) owns the commit."""
    record_event(
        db,
        AuditEvent(
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            actor_id=actor_id,
            centre_id=centre_id,
            field=field,
            old_value=old_value,
            new_value=new_value,
        ),
    )


def record_event(db: Session, event: AuditEvent) -> None:
    """Insert one typed, redacted audit event without committing."""
    db.add(
        AuditLog(
            entity_type=event.entity_type,
            entity_id=event.entity_id,
            action=event.action,
            event_class=event.event_class.value,
            source=event.source.value,
            schema_version=event.schema_version,
            field=event.field,
            old_value=redact_value(event.field, _stringify(event.old_value)),
            new_value=redact_value(event.field, _stringify(event.new_value)),
            centre_id=event.centre_id,
            correlation_id=event.correlation_id,
            reason=redact_reason(event.reason),
            subject_version=event.subject_version,
            redaction_policy=event.redaction_policy,
            created_by=event.actor_id,
        )
    )


def record_field_changes(
    db: Session,
    *,
    entity_type: str,
    entity_id: str,
    actor_id: str | None,
    centre_id: str | None,
    before: dict[str, Any],
    after: dict[str, Any],
) -> None:
    """Diff two field->value snapshots and record one 'update' row per field
    that actually changed. Fields present in only one snapshot are ignored."""
    for field in before.keys() & after.keys():
        old, new = before[field], after[field]
        if old != new:
            record_audit(
                db,
                entity_type=entity_type,
                entity_id=entity_id,
                action="update",
                actor_id=actor_id,
                centre_id=centre_id,
                field=field,
                old_value=old,
                new_value=new,
            )
