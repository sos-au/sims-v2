"""Canonical audit writer — typed, redacted, same-transaction inserts.

Callers own the commit. Prefer :func:`record_registered` so event class,
source and redaction policy come from the Package 0 action catalog.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from sqlmodel import Session, select

from app.core.time import utc_now
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.audit_contract import AuditEvent, AuditSource, redact_reason, redact_value
from app.services.audit_registry import (
    AUDIT_MAX_FIELDS_PER_MUTATION,
    AuditActorRule,
    require_action,
)


def _stringify(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (dict, list, tuple)):
        return value
    # str(SomeStrEnum.SANGAT) renders as "SomeStrEnum.SANGAT", not the value —
    # unwrap explicitly so history reads as "WAITING", not "WaitlistStatus.WAITING".
    if isinstance(value, Enum):
        return str(value.value)
    return str(value)


def record_registered(
    db: Session,
    *,
    action: str,
    entity_type: str,
    entity_id: str,
    actor_id: str | None,
    centre_id: str | None = None,
    field: str | None = None,
    old_value: Any = None,
    new_value: Any = None,
    correlation_id: str | None = None,
    reason: str | None = None,
    subject_version: int | None = None,
    source: AuditSource | None = None,
    schema_version: int = 1,
) -> None:
    """Insert one catalog-backed audit event. Does not commit."""
    spec = require_action(action)
    record_event(
        db,
        AuditEvent(
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            actor_id=actor_id,
            event_class=spec.event_class,
            source=source or spec.default_source,
            schema_version=schema_version,
            centre_id=centre_id,
            field=field,
            old_value=old_value,
            new_value=new_value,
            correlation_id=correlation_id,
            reason=reason,
            subject_version=subject_version,
            redaction_policy=spec.redaction_policy,
        ),
    )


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
    correlation_id: str | None = None,
    reason: str | None = None,
    subject_version: int | None = None,
) -> None:
    """Compat wrapper — prefer :func:`record_registered`.

    Fills event metadata from the action catalog. Does not commit.
    """
    record_registered(
        db,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_id=actor_id,
        centre_id=centre_id,
        field=field,
        old_value=old_value,
        new_value=new_value,
        correlation_id=correlation_id,
        reason=reason,
        subject_version=subject_version,
    )


def record_event(db: Session, event: AuditEvent) -> None:
    """Insert one typed, redacted audit event without committing.

    ``AuditEvent`` construction already rejects unregistered actions. Writer
    failures raise and must roll back with the owning mutation.
    """
    spec = require_action(event.action)
    if spec.actor_rule is AuditActorRule.AUTHENTICATED_PRINCIPAL and (
        not event.actor_id or event.actor_id == "system"
    ):
        raise ValueError(f"authenticated audit action requires trusted actor_id: {event.action}")
    if (
        spec.actor_rule is AuditActorRule.AUTHENTICATED_PRINCIPAL
        and db.get(User, event.actor_id) is None
    ):
        raise ValueError(f"authenticated audit action requires existing actor_id: {event.action}")
    if spec.actor_rule is AuditActorRule.AUTHENTICATED_PRINCIPAL and event.centre_id:
        now = utc_now()
        placements = db.exec(
            select(UserCentreRole).where(UserCentreRole.user_id == event.actor_id)
        ).all()
        authorised = False
        for placement in placements:
            if placement.revoked_at is not None or placement.valid_from > now:
                continue
            if placement.expires_at is not None and placement.expires_at <= now:
                continue
            role = db.get(RoleModel, placement.role_id)
            if role and (role.is_national or placement.all_centres):
                authorised = True
                break
            candidate = event.centre_id
            visited: set[str] = set()
            placement_centres = {placement.centre_id}
            depth = 0
            while candidate is not None:
                if candidate in visited or depth >= 32:
                    break
                visited.add(candidate)
                if candidate in placement_centres:
                    authorised = True
                    break
                centre = db.get(Centre, candidate)
                candidate = centre.parent_centre_id if centre else None
                depth += 1
            if authorised:
                break
        if not authorised:
            raise ValueError(f"audit actor is outside the requested centre: {event.action}")
    if spec.actor_rule is AuditActorRule.SYSTEM and event.actor_id != "system":
        raise ValueError(f"system audit action requires system actor_id: {event.action}")
    if spec.actor_rule is AuditActorRule.SYSTEM and event.source is not AuditSource.SYSTEM:
        raise ValueError(f"system audit action requires system source: {event.action}")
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
    action: str,
    correlation_id: str | None = None,
    reason: str | None = None,
) -> None:
    """Diff two field->value snapshots and record one row per changed field.

    Fields present in only one snapshot are ignored. Caps at
    ``AUDIT_MAX_FIELDS_PER_MUTATION`` to bound evidence size.
    """
    changed = [field for field in before.keys() & after.keys() if before[field] != after[field]]
    if len(changed) > AUDIT_MAX_FIELDS_PER_MUTATION:
        raise ValueError(
            f"Too many field changes for one mutation "
            f"({len(changed)} > {AUDIT_MAX_FIELDS_PER_MUTATION})"
        )
    for field in changed:
        record_registered(
            db,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            actor_id=actor_id,
            centre_id=centre_id,
            field=field,
            old_value=before[field],
            new_value=after[field],
            correlation_id=correlation_id,
            reason=reason,
        )


def record_duplicate_review_event(
    db: Session,
    *,
    review_id: str,
    actor_id: str,
    centre_id: str,
    action: str,
) -> None:
    """Audit a review decision without recording submitted personal values."""
    record_registered(
        db,
        action="duplicate_review.record",
        entity_type="duplicate_review",
        entity_id=review_id,
        actor_id=actor_id,
        centre_id=centre_id,
        field="decision",
        old_value=None,
        new_value=action,
    )
