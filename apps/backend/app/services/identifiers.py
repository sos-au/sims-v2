"""Allocation and resolution of centre-scoped external identifiers."""

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import or_, text
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.identifier_alias import (
    ExternalIdentifierAlias,
    IdentifierNamespace,
    IdentifierType,
)

ENTITY_PREFIXES = {"member": "SGT", "family": "FAM", "sevadar": "SVD"}
HUMAN_REF_SOURCE = "sims"


class IdentifierError(ValueError):
    """Base error for invalid identifier operations."""


class IdentifierLeaseConflict(IdentifierError):
    """Another writer currently owns a live namespace lease."""


class IdentifierAliasConflict(IdentifierError):
    """An alias collides with an existing active or overlapping alias."""


@dataclass(frozen=True)
class IdentifierLease:
    centre_id: str
    entity_type: str
    writer_id: str
    epoch: int
    lease_id: str
    expires_at: datetime


def utc_now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _validate_entity_type(entity_type: str) -> None:
    if entity_type not in ENTITY_PREFIXES:
        raise IdentifierError(f"Unsupported identifier entity type: {entity_type}")


def _active_key(
    source_system: str,
    namespace: str,
    entity_type: str,
    external_id: str,
    site_scope: str | None,
) -> str:
    payload = json.dumps(
        [source_system, namespace, entity_type, external_id, site_scope],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(payload).hexdigest()


def _entity_centre_id(db: Session, entity_type: str, entity_uuid: str) -> str | None:
    statements = {
        "member": "SELECT centre_id FROM member WHERE id = :entity_uuid AND deleted_at IS NULL",
        "family": "SELECT centre_id FROM family WHERE id = :entity_uuid",
        "sevadar": (
            "SELECT m.centre_id FROM sevadar s JOIN member m ON m.id = s.member_id "
            "WHERE s.id = :entity_uuid AND s.deleted_at IS NULL AND m.deleted_at IS NULL"
        ),
    }
    statement = statements.get(entity_type)
    if statement is None:
        raise IdentifierError(f"Unsupported identifier entity type: {entity_type}")
    row = db.execute(text(statement), {"entity_uuid": entity_uuid}).first()
    return row[0] if row else None


def _entity_is_resolvable(db: Session, entity_type: str, entity_uuid: str) -> bool:
    statements = {
        "member": (
            "SELECT 1 FROM member WHERE id = :entity_uuid AND status = 'ACTIVE' "
            "AND deleted_at IS NULL"
        ),
        "family": "SELECT 1 FROM family WHERE id = :entity_uuid",
        "sevadar": (
            "SELECT 1 FROM sevadar WHERE id = :entity_uuid "
            "AND status = 'ACTIVE' AND deleted_at IS NULL"
        ),
    }
    statement = statements.get(entity_type)
    if statement is None:
        raise IdentifierError(f"Unsupported identifier entity type: {entity_type}")
    return db.execute(text(statement), {"entity_uuid": entity_uuid}).first() is not None


def acquire_writer_lease(
    db: Session,
    *,
    centre_id: str,
    entity_type: str,
    writer_id: str,
    lease_seconds: int = 30,
    now: datetime | None = None,
) -> IdentifierLease:
    """Acquire or renew a fencing lease for one centre/entity namespace."""
    _validate_entity_type(entity_type)
    if not writer_id or lease_seconds <= 0:
        raise IdentifierError("writer_id and positive lease_seconds are required")
    current = _aware(now or utc_now())
    centre = db.get(Centre, centre_id)
    if centre is None:
        raise IdentifierError("Centre not found")

    namespace = db.exec(
        select(IdentifierNamespace)
        .where(
            IdentifierNamespace.centre_id == centre_id,
            IdentifierNamespace.entity_type == entity_type,
        )
        .with_for_update()
    ).first()
    if namespace is None:
        namespace = IdentifierNamespace(
            centre_id=centre_id,
            entity_type=entity_type,
            prefix=f"{ENTITY_PREFIXES[entity_type]}-{centre.code.upper()}",
        )
        db.add(namespace)
        db.flush()

    live_until = namespace.lease_expires_at
    if live_until is not None and _aware(live_until) > current:
        if namespace.writer_id != writer_id:
            raise IdentifierLeaseConflict("Identifier namespace lease is held by another writer")
        epoch = namespace.writer_epoch
        lease_id = namespace.lease_id or str(uuid.uuid7())
    else:
        epoch = namespace.writer_epoch + 1
        lease_id = str(uuid.uuid7())

    expires_at = current + timedelta(seconds=lease_seconds)
    namespace.writer_epoch = epoch
    namespace.writer_id = writer_id
    namespace.lease_id = lease_id
    namespace.lease_expires_at = expires_at
    db.add(namespace)
    db.flush()
    return IdentifierLease(centre_id, entity_type, writer_id, epoch, lease_id, expires_at)


def _validate_lease(db: Session, lease: IdentifierLease, *, now: datetime) -> IdentifierNamespace:
    namespace = db.exec(
        select(IdentifierNamespace)
        .where(
            IdentifierNamespace.centre_id == lease.centre_id,
            IdentifierNamespace.entity_type == lease.entity_type,
        )
        .with_for_update()
    ).first()
    if namespace is None or namespace.writer_id != lease.writer_id:
        raise IdentifierLeaseConflict("Identifier writer lease is no longer current")
    if namespace.writer_epoch != lease.epoch or namespace.lease_id != lease.lease_id:
        raise IdentifierLeaseConflict("Identifier writer lease has been fenced")
    if namespace.lease_expires_at is None or _aware(namespace.lease_expires_at) <= now:
        raise IdentifierLeaseConflict("Identifier writer lease has expired")
    return namespace


def allocate_human_reference(
    db: Session,
    *,
    entity_type: str,
    entity_uuid: str,
    centre_id: str,
    lease: IdentifierLease,
    provenance: dict[str, Any] | None = None,
    created_by: str | None = None,
    now: datetime | None = None,
) -> ExternalIdentifierAlias:
    """Allocate one immutable centre-namespaced human reference."""
    _validate_entity_type(entity_type)
    if lease.centre_id != centre_id or lease.entity_type != entity_type:
        raise IdentifierLeaseConflict("Lease scope does not match identifier allocation")
    current = _aware(now or utc_now())
    namespace = _validate_lease(db, lease, now=current)
    if _entity_centre_id(db, entity_type, entity_uuid) != centre_id:
        raise IdentifierError("Entity does not belong to the requested centre")

    existing = db.exec(
        select(ExternalIdentifierAlias).where(
            ExternalIdentifierAlias.entity_type == entity_type,
            ExternalIdentifierAlias.entity_uuid == entity_uuid,
            ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
            ExternalIdentifierAlias.valid_to.is_(None),
        )
    ).first()
    if existing is not None:
        return existing
    updated = db.execute(
        text(
            "UPDATE identifier_namespace SET next_sequence = next_sequence + 1 "
            "WHERE id = :namespace_id AND writer_epoch = :writer_epoch "
            "AND lease_id = :lease_id AND lease_expires_at > :now "
            "AND next_sequence <= 999999"
        ),
        {
            "namespace_id": namespace.id,
            "writer_epoch": lease.epoch,
            "lease_id": lease.lease_id,
            "now": current,
        },
    )
    if updated.rowcount != 1:
        raise IdentifierError("Human reference sequence exhausted or lease fenced")
    next_sequence = db.exec(
        select(IdentifierNamespace.next_sequence).where(IdentifierNamespace.id == namespace.id)
    ).one()
    external_id = f"{namespace.prefix}-{next_sequence - 1:06d}"
    key = _active_key(HUMAN_REF_SOURCE, namespace.prefix, entity_type, external_id, centre_id)
    collision = db.exec(
        select(ExternalIdentifierAlias).where(ExternalIdentifierAlias.active_key == key)
    ).first()
    if collision is not None:
        raise IdentifierAliasConflict("Human reference active-key collision")

    alias = ExternalIdentifierAlias(
        source_system=HUMAN_REF_SOURCE,
        namespace=namespace.prefix,
        identifier_type=IdentifierType.HUMAN_REF,
        entity_type=entity_type,
        external_id=external_id,
        site_scope=centre_id,
        entity_uuid=entity_uuid,
        valid_from=current,
        provenance=provenance or {"source": "allocator", "writer_epoch": lease.epoch},
        active_key=key,
        created_by=created_by,
        updated_by=created_by,
    )
    db.add(alias)
    db.flush()
    return alias


def ensure_human_references(db: Session, *, writer_id: str, created_by: str | None = None) -> int:
    """Backfill missing human refs for current centre-owned domain records."""
    created = 0
    entity_queries = {
        "member": (
            "SELECT id FROM member WHERE centre_id = :centre_id AND deleted_at IS NULL ORDER BY id"
        ),
        "family": "SELECT id FROM family WHERE centre_id = :centre_id ORDER BY id",
        "sevadar": (
            "SELECT s.id FROM sevadar s JOIN member m ON m.id = s.member_id "
            "WHERE m.centre_id = :centre_id AND s.deleted_at IS NULL "
            "AND m.deleted_at IS NULL ORDER BY s.id"
        ),
    }
    for centre in db.exec(select(Centre)).all():
        for entity_type, query in entity_queries.items():
            lease = acquire_writer_lease(
                db,
                centre_id=centre.id,
                entity_type=entity_type,
                writer_id=writer_id,
            )
            for row in db.execute(text(query), {"centre_id": centre.id}).all():
                before = db.exec(
                    select(ExternalIdentifierAlias).where(
                        ExternalIdentifierAlias.entity_type == entity_type,
                        ExternalIdentifierAlias.entity_uuid == row[0],
                        ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
                        ExternalIdentifierAlias.valid_to.is_(None),
                    )
                ).first()
                allocate_human_reference(
                    db,
                    entity_type=entity_type,
                    entity_uuid=row[0],
                    centre_id=centre.id,
                    lease=lease,
                    created_by=created_by,
                )
                if before is None:
                    created += 1
    return created


def create_external_alias(
    db: Session,
    *,
    source_system: str,
    namespace: str,
    identifier_type: IdentifierType,
    entity_type: str,
    external_id: str,
    site_scope: str | None,
    entity_uuid: str,
    valid_from: datetime | None = None,
    valid_to: datetime | None = None,
    provenance: dict[str, Any] | None = None,
    source_row: str | None = None,
    migration_run: str | None = None,
    confidence: str | None = None,
    created_by: str | None = None,
) -> ExternalIdentifierAlias:
    """Insert one preserved alias, rejecting overlapping scoped bindings."""
    _validate_entity_type(entity_type)
    if not external_id:
        raise IdentifierError("external_id must not be empty")
    owner_centre_id = _entity_centre_id(db, entity_type, entity_uuid)
    if owner_centre_id is None:
        raise IdentifierError("Entity not found")
    if site_scope is not None and owner_centre_id != site_scope:
        raise IdentifierError("Alias site scope does not match entity centre")
    start = _aware(valid_from or utc_now())
    end = _aware(valid_to) if valid_to else None
    if end is not None and end <= start:
        raise IdentifierError("valid_to must be after valid_from")

    filters = [
        ExternalIdentifierAlias.source_system == source_system,
        ExternalIdentifierAlias.namespace == namespace,
        ExternalIdentifierAlias.identifier_type == identifier_type,
        ExternalIdentifierAlias.entity_type == entity_type,
        ExternalIdentifierAlias.external_id == external_id,
    ]
    if site_scope is not None:
        filters.append(
            or_(
                ExternalIdentifierAlias.site_scope == site_scope,
                ExternalIdentifierAlias.site_scope.is_(None),
            )
        )
    aliases = db.exec(select(ExternalIdentifierAlias).where(*filters)).all()
    end_bound = end or datetime.max.replace(tzinfo=UTC)
    for existing in aliases:
        existing_end = (
            _aware(existing.valid_to) if existing.valid_to else datetime.max.replace(tzinfo=UTC)
        )
        if _aware(existing.valid_from) < end_bound and start < existing_end:
            if (
                existing.entity_uuid == entity_uuid
                and existing.site_scope == site_scope
                and _aware(existing.valid_from) == start
                and existing.valid_to == valid_to
            ):
                return existing
            raise IdentifierAliasConflict("External identifier overlaps an existing alias")

    active_key = None
    if end is None:
        active_key = _active_key(source_system, namespace, entity_type, external_id, site_scope)
    alias = ExternalIdentifierAlias(
        source_system=source_system,
        namespace=namespace,
        identifier_type=identifier_type,
        entity_type=entity_type,
        external_id=external_id,
        site_scope=site_scope,
        entity_uuid=entity_uuid,
        valid_from=start,
        valid_to=end,
        source_row=source_row,
        migration_run=migration_run,
        confidence=confidence,
        provenance=provenance or {},
        active_key=active_key,
        created_by=created_by,
        updated_by=created_by,
    )
    db.add(alias)
    db.flush()
    return alias


def resolve_identifier(
    db: Session,
    *,
    external_id: str,
    entity_type: str,
    centre_id: str,
    namespace: str | None = None,
    identifier_type: IdentifierType | None = None,
    now: datetime | None = None,
) -> ExternalIdentifierAlias | None:
    """Resolve exact alias within requested centre and current validity window."""
    _validate_entity_type(entity_type)
    current = _aware(now or utc_now())
    filters = [
        ExternalIdentifierAlias.external_id == external_id,
        ExternalIdentifierAlias.entity_type == entity_type,
        or_(
            ExternalIdentifierAlias.site_scope == centre_id,
            ExternalIdentifierAlias.site_scope.is_(None),
        ),
        ExternalIdentifierAlias.valid_from <= current,
        or_(
            ExternalIdentifierAlias.valid_to.is_(None),
            ExternalIdentifierAlias.valid_to > current,
        ),
    ]
    if namespace is not None:
        filters.append(ExternalIdentifierAlias.namespace == namespace)
    if identifier_type is not None:
        filters.append(ExternalIdentifierAlias.identifier_type == identifier_type)
    aliases = db.exec(select(ExternalIdentifierAlias).where(*filters)).all()
    valid = [
        alias
        for alias in aliases
        if _entity_centre_id(db, entity_type, alias.entity_uuid) == centre_id
        and _entity_is_resolvable(db, entity_type, alias.entity_uuid)
    ]
    if len(valid) > 1:
        raise IdentifierAliasConflict("Multiple valid aliases resolved for identifier")
    return valid[0] if valid else None


def alias_to_http_error(exc: IdentifierError) -> HTTPException:
    if isinstance(exc, IdentifierLeaseConflict):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, IdentifierAliasConflict):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


def allocate_human_reference_for_request(
    db: Session,
    *,
    entity_type: str,
    entity_uuid: str,
    centre_id: str,
    writer_id: str,
    created_by: str | None = None,
) -> ExternalIdentifierAlias:
    """Allocate a request-owned alias with API-safe conflict responses."""
    try:
        lease = acquire_writer_lease(
            db,
            centre_id=centre_id,
            entity_type=entity_type,
            writer_id=writer_id,
        )
        return allocate_human_reference(
            db,
            entity_type=entity_type,
            entity_uuid=entity_uuid,
            centre_id=centre_id,
            lease=lease,
            created_by=created_by,
        )
    except IdentifierError as exc:
        raise alias_to_http_error(exc) from exc
