"""Allocation and resolution of centre-scoped external identifiers."""

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum
from threading import Lock
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import and_, inspect, or_, text
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.identifier_alias import (
    ExternalIdentifierAlias,
    IdentifierNamespace,
    IdentifierType,
)
from app.services.people_search import _digits, _normalise_phone_sql

ENTITY_PREFIXES = {"sangat": "SGT", "family": "FAM", "sevadar": "SVD"}

SIMSV1_STATE_PREFIXES = {
    "NSW": "2",
    "VIC": "3",
    "QLD": "4",
    "SA": "5",
    "WA": "6",
    "TAS": "7",
    "ACT": "25",
    "NT": "0",
}


def format_simsv1_card_id(
    state: str | Enum | None,
    simsv1_sevadar_id: int | None,
) -> str | None:
    if state is None or simsv1_sevadar_id is None:
        return None
    state_value = state.value if isinstance(state, Enum) else state
    state_code = str(state_value).strip().upper()
    prefix = SIMSV1_STATE_PREFIXES.get(state_code)
    if prefix is None:
        return None
    return f"{prefix}{simsv1_sevadar_id}"


def parse_simsv1_card_id(value: str) -> tuple[str, int] | None:
    """Parse a canonical SIMS v1 card ID into its state and local number."""
    if not isinstance(value, str) or not value.isdigit():
        return None
    for state, prefix in sorted(SIMSV1_STATE_PREFIXES.items(), key=lambda item: -len(item[1])):
        if not value.startswith(prefix) or len(value) == len(prefix):
            continue
        return state, int(value[len(prefix) :])
    return None


HUMAN_REF_SOURCE = "sims"
MAX_REFERENCE_SEQUENCE = 999999
SEARCH_ENTITY_TYPES = tuple(ENTITY_PREFIXES)
SEARCH_WINDOW_SECONDS = 60
SEARCH_MAX_REQUESTS = 60
_search_attempts: dict[str, list[datetime]] = {}
_search_attempts_lock = Lock()


class IdentifierError(ValueError):
    """Base error for invalid identifier operations."""


class DatabaseCentreNotConfigured(IdentifierError):
    """The database-centre setting is absent or invalid."""

    def __init__(
        self,
        message: str,
        *,
        table_absent: bool,
        row_absent: bool = False,
    ) -> None:
        super().__init__(message)
        self.table_absent = table_absent
        self.row_absent = row_absent


class IdentifierLeaseConflict(IdentifierError):
    """Another writer currently owns a live namespace lease."""


class IdentifierAliasConflict(IdentifierError):
    """An alias collides with an existing active or overlapping alias."""


class IdentifierSearchRateLimit(IdentifierError):
    """Search request limit exceeded for one user and centre."""


def _database_centre_row(db: Session) -> DatabaseCentre:
    try:
        bind = db.connection()
        table_present = inspect(bind).has_table("database_centre")
    except OperationalError as exc:
        raise DatabaseCentreNotConfigured(
            "The database_centre table is not available",
            table_absent=True,
        ) from exc
    if not table_present:
        raise DatabaseCentreNotConfigured(
            "The database_centre table is not available",
            table_absent=True,
        )
    row = db.exec(select(DatabaseCentre)).first()
    if row is None:
        raise DatabaseCentreNotConfigured(
            "The database centre has not been configured",
            table_absent=False,
            row_absent=True,
        )
    return row


def database_centre_id(db: Session) -> str:
    """Return the centre UUID configured as this database's owner."""
    return _database_centre_row(db).centre_id


def database_centre_state(db: Session) -> str:
    """Return the configured database centre's validated state code."""
    centre = db.get(Centre, database_centre_id(db))
    if centre is None or centre.state is None:
        raise DatabaseCentreNotConfigured(
            "The database centre has no valid centre state",
            table_absent=False,
        )
    state = getattr(centre.state, "value", str(centre.state)).upper()
    if state not in SIMSV1_STATE_PREFIXES:
        raise DatabaseCentreNotConfigured(
            f"The database centre state {state!r} has no SIMS v1 prefix",
            table_absent=False,
        )
    return state


@dataclass(frozen=True)
class IdentifierLease:
    centre_id: str
    entity_type: str
    writer_id: str
    epoch: int
    lease_id: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class HumanReferenceEnsureRecord:
    entity_type: str
    entity_uuid: str
    external_id: str
    namespace: str
    sequence: int
    created: bool

    @property
    def classification(self) -> str:
        return "created" if self.created else "existing"


def parse_human_reference(
    ref: str,
    *,
    expected_entity_prefix: str,
    expected_centre_code: str,
) -> tuple[str, str, int]:
    """Parse and validate one database-centre human reference."""
    if not isinstance(ref, str):
        raise IdentifierError("Human reference must be text")
    parts = ref.strip().upper().split("-")
    if len(parts) != 3:
        raise IdentifierError("Human reference must contain three components")
    entity_prefix, centre_code, sequence = parts
    if entity_prefix != expected_entity_prefix.strip().upper():
        raise IdentifierError("Human reference entity prefix is invalid")
    if centre_code != expected_centre_code.strip().upper():
        raise IdentifierError("Human reference centre code is invalid")
    if not re.fullmatch(r"[A-Z0-9]{1,10}", centre_code):
        raise IdentifierError("Human reference centre code is invalid")
    if not re.fullmatch(r"\d{6}", sequence):
        raise IdentifierError("Human reference sequence is invalid")
    return entity_prefix, centre_code, int(sequence)


def utc_now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _validate_entity_type(entity_type: str) -> None:
    if entity_type not in ENTITY_PREFIXES:
        raise IdentifierError(f"Unsupported identifier entity type: {entity_type}")


def check_search_rate_limit(key: str, *, now: datetime | None = None) -> None:
    current = _aware(now or utc_now())
    window_start = current - timedelta(seconds=SEARCH_WINDOW_SECONDS)
    with _search_attempts_lock:
        attempts = [
            timestamp for timestamp in _search_attempts.get(key, []) if timestamp > window_start
        ]
        if len(attempts) >= SEARCH_MAX_REQUESTS:
            _search_attempts[key] = attempts
            raise IdentifierSearchRateLimit("Too many identifier searches")
        attempts.append(current)
        _search_attempts[key] = attempts
        if len(_search_attempts) > 10_000:
            oldest_key = min(_search_attempts, key=lambda item: _search_attempts[item][-1])
            _search_attempts.pop(oldest_key, None)


def _escaped_like(term: str, *, prefix: bool = False, contains: bool = True) -> str:
    if not prefix and not contains:
        return term
    escaped = term.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    if prefix:
        return f"{escaped}%"
    return f"%{escaped}%" if contains else escaped


def _escaped_glob(term: str, *, prefix: bool) -> str:
    escaped = term.replace("[", "[[]").replace("*", "[*]").replace("?", "[?]")
    return f"{escaped}*" if prefix else escaped


def _person_name_sql(dialect: str, alias: str = "m") -> str:
    if dialect == "mysql":
        full_name = (
            f"CONCAT(COALESCE({alias}.preferred_name, ''), ' ', "
            f"COALESCE({alias}.first_name, ''), ' ', COALESCE({alias}.last_name, ''))"
        )
    elif dialect == "sqlite":
        full_name = (
            f"CASE WHEN NULLIF(TRIM({alias}.preferred_name), '') IS NOT NULL "
            f"AND LOWER(TRIM({alias}.preferred_name)) <> "
            f"LOWER(TRIM(COALESCE({alias}.first_name, ''))) "
            f"THEN TRIM({alias}.preferred_name) || ' ' ELSE '' END || "
            f"COALESCE({alias}.first_name, '') || ' ' || COALESCE({alias}.last_name, '')"
        )
    else:
        full_name = (
            f"COALESCE({alias}.preferred_name, '') || ' ' || "
            f"COALESCE({alias}.first_name, '') || ' ' || COALESCE({alias}.last_name, '')"
        )
    return f"COALESCE(NULLIF(TRIM({full_name}), ''), 'Unnamed person')"


def _family_name_sql(dialect: str) -> str:
    if dialect == "mysql":
        return "'Family household'"
    return "'Family household'"


def _search_aliases(
    db: Session,
    *,
    centre_id: str,
    scope_ids: tuple[str, ...],
    db_centre_id: str | None,
    term: str,
    entity_types: tuple[str, ...],
    prefix: bool,
    limit: int,
    now: datetime,
) -> list[dict[str, Any]]:
    type_placeholders = ", ".join(f":entity_type_{index}" for index, _ in enumerate(entity_types))
    scope_placeholders = ", ".join(f":scope_{index}" for index, _ in enumerate(scope_ids))
    dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
    params: dict[str, Any] = {
        "term": (
            _escaped_like(term, prefix=prefix, contains=prefix)
            if dialect == "mysql"
            else _escaped_glob(term, prefix=True)
            if prefix
            else term
        ),
        "now": now,
        "limit": limit,
    }
    params.update({f"entity_type_{index}": value for index, value in enumerate(entity_types)})
    params.update({f"scope_{index}": value for index, value in enumerate(scope_ids)})
    scope_clause = f"(a.site_scope IN ({scope_placeholders}) OR a.site_scope IS NULL)"
    if db_centre_id is not None and db_centre_id not in scope_ids:
        scope_clause = (
            f"({scope_clause} OR (a.identifier_type = 'human_ref' "
            "AND a.site_scope = :db_centre_id))"
        )
        params["db_centre_id"] = db_centre_id
    name_sql = _person_name_sql(dialect)
    family_sql = _family_name_sql(dialect)
    if dialect == "mysql":
        match_sql = "LIKE BINARY :term ESCAPE '!'" if prefix else "= BINARY :term"
    elif prefix:
        match_sql = "GLOB :term"
    else:
        match_sql = "= :term COLLATE BINARY"
    rows = db.execute(
        text(
            "SELECT DISTINCT a.entity_type, a.entity_uuid, a.external_id, a.identifier_type, "
            "a.source_system, a.namespace, "
            f"CASE WHEN a.entity_type = 'family' THEN {family_sql} "
            f"ELSE {name_sql} END "
            "AS display_name "
            "FROM external_identifier_alias a "
            "LEFT JOIN sevadar s ON a.entity_type = 'sevadar' AND s.id = a.entity_uuid "
            "LEFT JOIN sangat m ON (a.entity_type = 'sangat' AND m.id = a.entity_uuid) "
            "OR (a.entity_type = 'sevadar' AND m.id = s.sangat_id) "
            "LEFT JOIN family f ON a.entity_type = 'family' AND f.id = a.entity_uuid "
            f"WHERE {scope_clause} "
            "AND a.entity_type IN (" + type_placeholders + ") "
            "AND a.valid_from <= :now AND (a.valid_to IS NULL OR a.valid_to > :now) "
            f"AND a.external_id {match_sql} "
            "AND ((a.entity_type = 'sangat' AND m.centre_id = :entity_centre_id) "
            "OR (a.entity_type = 'family' AND f.centre_id = :entity_centre_id) "
            "OR (a.entity_type = 'sevadar' AND m.centre_id = :entity_centre_id)) "
            "ORDER BY a.entity_type, a.entity_uuid LIMIT :limit"
        ),
        {**params, "entity_centre_id": centre_id},
    ).all()
    return [
        {
            "entity_type": row.entity_type,
            "entity_uuid": row.entity_uuid,
            "centre_id": centre_id,
            "display_name": row.display_name,
            "matched_identifier": row.external_id,
            "identifier_type": str(row.identifier_type).lower(),
            "source_system": row.source_system,
            "namespace": row.namespace,
            "match_kind": "prefix" if prefix else "exact",
            "collision": False,
        }
        for row in rows
    ]


def _has_alias_collision(
    db: Session,
    *,
    centre_id: str,
    scope_ids: tuple[str, ...],
    db_centre_id: str | None,
    term: str,
    entity_types: tuple[str, ...],
    now: datetime,
) -> bool:
    type_placeholders = ", ".join(f":entity_type_{index}" for index, _ in enumerate(entity_types))
    scope_placeholders = ", ".join(f":scope_{index}" for index, _ in enumerate(scope_ids))
    params: dict[str, Any] = {
        "term": term,
        "now": now,
        "centre_id": centre_id,
    }
    params.update({f"entity_type_{index}": value for index, value in enumerate(entity_types)})
    params.update({f"scope_{index}": value for index, value in enumerate(scope_ids)})
    scope_clause = f"(a.site_scope IN ({scope_placeholders}) OR a.site_scope IS NULL)"
    if db_centre_id is not None and db_centre_id not in scope_ids:
        scope_clause = (
            f"({scope_clause} OR (a.identifier_type = 'human_ref' "
            "AND a.site_scope = :db_centre_id))"
        )
        params["db_centre_id"] = db_centre_id
    owners = db.execute(
        text(
            "SELECT DISTINCT a.entity_type, a.entity_uuid "
            "FROM external_identifier_alias a "
            f"WHERE {scope_clause} "
            "AND a.entity_type IN (" + type_placeholders + ") "
            "AND a.valid_from <= :now AND (a.valid_to IS NULL OR a.valid_to > :now) "
            + (
                "AND BINARY a.external_id = BINARY :term "
                if (db.bind is not None and db.bind.dialect.name == "mysql")
                else "AND a.external_id = :term COLLATE BINARY "
            )
            + "AND ((a.entity_type = 'sangat' AND EXISTS (SELECT 1 FROM sangat m "
            "WHERE m.id = a.entity_uuid AND m.centre_id = :centre_id) "
            "OR (a.entity_type = 'family' AND EXISTS (SELECT 1 FROM family f "
            "WHERE f.id = a.entity_uuid AND f.centre_id = :centre_id)) "
            "OR (a.entity_type = 'sevadar' AND EXISTS (SELECT 1 FROM sevadar s "
            "JOIN sangat m ON m.id = s.sangat_id WHERE s.id = a.entity_uuid "
            "AND m.centre_id = :centre_id AND s.status = 'Active'))))"
            " LIMIT 2"
        ),
        params,
    ).all()
    return len(owners) > 1


def _search_people(
    db: Session,
    *,
    centre_id: str,
    entity_type: str,
    condition: str,
    pattern: str,
    limit: int,
    match_kind: str,
) -> list[dict[str, Any]]:
    dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
    name_sql = _person_name_sql(dialect)
    if entity_type == "sangat":
        source = "FROM sangat m WHERE m.centre_id = :centre_id AND m.status = 'ACTIVE' "
        entity_id = "m.id"
    else:
        source = (
            "FROM sevadar s JOIN sangat m ON m.id = s.sangat_id "
            "WHERE m.centre_id = :centre_id AND s.status = 'Active' "
        )
        entity_id = "s.id"
    rows = db.execute(
        text(
            f"SELECT '{entity_type}' AS entity_type, {entity_id} AS entity_uuid, "
            f"{name_sql} AS display_name {source} AND {condition} "
            "ORDER BY display_name LIMIT :limit"
        ),
        {"centre_id": centre_id, "pattern": pattern, "limit": limit},
    ).all()
    return [
        {
            "entity_type": row.entity_type,
            "entity_uuid": row.entity_uuid,
            "centre_id": centre_id,
            "display_name": row.display_name,
            "matched_identifier": None,
            "identifier_type": None,
            "source_system": None,
            "namespace": None,
            "match_kind": match_kind,
            "collision": False,
        }
        for row in rows
    ]


def _search_names(
    db: Session,
    *,
    centre_id: str,
    term: str,
    entity_types: tuple[str, ...],
    include_phone: bool,
    limit: int,
) -> list[dict[str, Any]]:
    pattern = _escaped_like(term)
    dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
    name_sql = _person_name_sql(dialect)
    name_condition = f"LOWER({name_sql}) LIKE LOWER(:pattern) ESCAPE '!'"
    phone_digits = _digits(term)
    phone_pattern = _escaped_like(phone_digits)
    phone_condition = (
        f"({_normalise_phone_sql('m.mobile')} LIKE :pattern ESCAPE '!' OR "
        f"{_normalise_phone_sql('m.alt_phone')} LIKE :pattern ESCAPE '!')"
    )
    rows: list[dict[str, Any]] = []
    for entity_type in ("sangat", "sevadar"):
        if entity_type not in entity_types:
            continue
        rows.extend(
            _search_people(
                db,
                centre_id=centre_id,
                entity_type=entity_type,
                condition=name_condition,
                pattern=pattern,
                limit=limit,
                match_kind="name",
            )
        )
    if include_phone and phone_digits:
        for entity_type in ("sangat", "sevadar"):
            if entity_type not in entity_types:
                continue
            rows.extend(
                _search_people(
                    db,
                    centre_id=centre_id,
                    entity_type=entity_type,
                    condition=phone_condition,
                    pattern=phone_pattern,
                    limit=limit,
                    match_kind="phone",
                )
            )
    return rows


def search_identifiers(
    db: Session,
    *,
    centre_id: str,
    term: str,
    entity_types: tuple[str, ...],
    include_phone: bool,
    limit: int,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Search identifiers and names within one authorised centre boundary."""
    if not entity_types:
        return [], False
    for entity_type in entity_types:
        _validate_entity_type(entity_type)
    cleaned = term.strip()
    current = _aware(now or utc_now())
    scope_ids = (centre_id,)
    try:
        db_centre_id = database_centre_id(db)
    except DatabaseCentreNotConfigured:
        db_centre_id = None
    stage_limit = limit + 1
    if _has_alias_collision(
        db,
        centre_id=centre_id,
        scope_ids=scope_ids,
        db_centre_id=db_centre_id,
        term=cleaned,
        entity_types=entity_types,
        now=current,
    ):
        return [
            {
                "entity_type": "ambiguous",
                "entity_uuid": None,
                "centre_id": centre_id,
                "display_name": None,
                "matched_identifier": cleaned,
                "identifier_type": None,
                "source_system": None,
                "namespace": None,
                "match_kind": "collision",
                "collision": True,
            }
        ], False

    exact = _search_aliases(
        db,
        centre_id=centre_id,
        scope_ids=scope_ids,
        db_centre_id=db_centre_id,
        term=cleaned,
        entity_types=entity_types,
        prefix=False,
        limit=stage_limit,
        now=current,
    )
    prefix = _search_aliases(
        db,
        centre_id=centre_id,
        scope_ids=scope_ids,
        db_centre_id=db_centre_id,
        term=cleaned,
        entity_types=entity_types,
        prefix=True,
        limit=stage_limit,
        now=current,
    )
    names = _search_names(
        db,
        centre_id=centre_id,
        term=cleaned,
        entity_types=entity_types,
        include_phone=include_phone,
        limit=stage_limit,
    )
    combined = exact + prefix + names
    results: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in combined:
        key = (item["entity_type"], item["entity_uuid"])
        if key in seen:
            continue
        seen.add(key)
        results.append(item)
    references: dict[tuple[str, str], str] = {}
    for entity_type in entity_types:
        entity_uuids = [
            item["entity_uuid"]
            for item in results
            if item["entity_type"] == entity_type and item["entity_uuid"]
        ]
        if not entity_uuids:
            continue
        references.update(
            {
                (entity_type, entity_uuid): reference
                for entity_uuid, reference in current_human_references(
                    db,
                    entity_type=entity_type,
                    entity_uuids=entity_uuids,
                ).items()
            }
        )
    for item in results:
        item["human_ref"] = references.get((item["entity_type"], item["entity_uuid"]))
    return results[:limit], len(results) > limit or len(exact) > limit or len(prefix) > limit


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
        "sangat": "SELECT centre_id FROM sangat WHERE id = :entity_uuid",
        "family": "SELECT centre_id FROM family WHERE id = :entity_uuid",
        "sevadar": (
            "SELECT m.centre_id FROM sevadar s JOIN sangat m ON m.id = s.sangat_id "
            "WHERE s.id = :entity_uuid"
        ),
    }
    statement = statements.get(entity_type)
    if statement is None:
        raise IdentifierError(f"Unsupported identifier entity type: {entity_type}")
    row = db.execute(text(statement), {"entity_uuid": entity_uuid}).first()
    return row[0] if row else None


def _entity_is_resolvable(db: Session, entity_type: str, entity_uuid: str) -> bool:
    statements = {
        "sangat": ("SELECT 1 FROM sangat WHERE id = :entity_uuid AND status = 'ACTIVE'"),
        "family": "SELECT 1 FROM family WHERE id = :entity_uuid",
        "sevadar": ("SELECT 1 FROM sevadar WHERE id = :entity_uuid AND status = 'Active'"),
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
    centre = db.execute(
        text("SELECT id, code FROM centre WHERE id = :centre_id"),
        {"centre_id": centre_id},
    ).first()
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


def release_writer_lease(
    db: Session,
    lease: IdentifierLease,
) -> None:
    """Release exactly the lease that was acquired; stale writers cannot clear it."""
    namespace = db.exec(
        select(IdentifierNamespace)
        .where(
            IdentifierNamespace.centre_id == lease.centre_id,
            IdentifierNamespace.entity_type == lease.entity_type,
        )
        .with_for_update()
    ).first()
    if (
        namespace is None
        or namespace.writer_id != lease.writer_id
        or namespace.writer_epoch != lease.epoch
        or namespace.lease_id != lease.lease_id
    ):
        raise IdentifierLeaseConflict("Identifier writer lease has been fenced")
    namespace.writer_id = None
    namespace.writer_epoch = 0
    namespace.lease_id = None
    namespace.lease_expires_at = None
    db.add(namespace)
    db.flush()


def _lease_params(
    namespace: IdentifierNamespace, lease: IdentifierLease, now: datetime
) -> dict[str, Any]:
    return {
        "namespace_id": namespace.id,
        "writer_epoch": lease.epoch,
        "lease_id": lease.lease_id,
        "now": now,
    }


def _current_next_sequence(db: Session, namespace: IdentifierNamespace) -> int:
    # Raw UPDATEs bypass the ORM, so the loaded namespace row can be stale.
    return db.exec(
        select(IdentifierNamespace.next_sequence).where(IdentifierNamespace.id == namespace.id)
    ).one()


def _take_counter_sequence(
    db: Session, namespace: IdentifierNamespace, lease: IdentifierLease, now: datetime
) -> int:
    updated = db.execute(
        text(
            "UPDATE identifier_namespace SET next_sequence = next_sequence + 1 "
            "WHERE id = :namespace_id AND writer_epoch = :writer_epoch "
            "AND lease_id = :lease_id AND lease_expires_at > :now "
            "AND next_sequence <= :max_sequence"
        ),
        {**_lease_params(namespace, lease, now), "max_sequence": MAX_REFERENCE_SEQUENCE},
    )
    if updated.rowcount != 1:
        raise IdentifierError("Human reference sequence exhausted or lease fenced")
    return _current_next_sequence(db, namespace) - 1


def _check_explicit_sequence(db: Session, namespace: IdentifierNamespace, sequence: int) -> None:
    next_sequence = _current_next_sequence(db, namespace)
    if not 1 <= sequence < next_sequence:
        raise IdentifierError(
            f"Human reference sequence {sequence} must be at least 1 and below the "
            f"counter ({next_sequence}). Raise the counter first."
        )


def _raise_sequence_floor(db: Session, lease: IdentifierLease, *, floor: int) -> None:
    """Raise the namespace counter to at least ``floor``; never lower it."""
    current = _aware(utc_now())
    namespace = _validate_lease(db, lease, now=current)
    db.execute(
        text(
            "UPDATE identifier_namespace SET next_sequence = :floor "
            "WHERE id = :namespace_id AND writer_epoch = :writer_epoch "
            "AND lease_id = :lease_id AND lease_expires_at > :now "
            "AND next_sequence < :floor"
        ),
        {**_lease_params(namespace, lease, current), "floor": floor},
    )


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
    sequence: int | None = None,
) -> ExternalIdentifierAlias:
    """Allocate one immutable centre-namespaced human reference.

    An explicit ``sequence`` must sit below the counter, so the counter never hands it
    out again.
    """
    _validate_entity_type(entity_type)
    if lease.centre_id != centre_id or lease.entity_type != entity_type:
        raise IdentifierLeaseConflict("Lease scope does not match identifier allocation")
    current = _aware(now or utc_now())
    namespace = _validate_lease(db, lease, now=current)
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
    if sequence is None:
        sequence = _take_counter_sequence(db, namespace, lease, current)
    else:
        _check_explicit_sequence(db, namespace, sequence)
    external_id = f"{namespace.prefix}-{sequence:06d}"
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


_ENSURE_QUERIES = {
    "sangat": "SELECT id FROM sangat ORDER BY id",
    "family": "SELECT id FROM family ORDER BY id",
    "sevadar": (
        "SELECT s.id FROM sevadar s JOIN sangat m ON m.id = s.sangat_id "
        "ORDER BY CASE WHEN s.simsv1_sevadar_id IS NULL THEN 1 ELSE 0 END, "
        "s.simsv1_sevadar_id, s.id"
    ),
}


def _sevadar_v1_numbers(db: Session) -> dict[str, int]:
    """Return each sevadar's SIMS v1 number, refusing any that cannot be a sequence."""
    rows = db.execute(
        text(
            "SELECT s.id, s.simsv1_sevadar_id FROM sevadar s JOIN sangat m ON m.id = s.sangat_id "
            "WHERE s.simsv1_sevadar_id IS NOT NULL"
        )
    ).all()
    numbers: dict[str, int] = {}
    for entity_uuid, value in rows:
        if not isinstance(value, int) or not 1 <= value <= MAX_REFERENCE_SEQUENCE:
            raise IdentifierError(
                "Human references cannot be allocated because SIMS v1 sevadar number "
                f"{value!r} is not a whole number from 1 to {MAX_REFERENCE_SEQUENCE}. "
                "Correct that v1 number, then run again."
            )
        numbers[str(entity_uuid)] = value
    return numbers


def _check_first_sequence(value: int) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 1 <= value <= MAX_REFERENCE_SEQUENCE
    ):
        raise IdentifierError(
            "Human references cannot be allocated because the first sangat and family "
            f"reference number {value!r} is not a whole number from 1 to "
            f"{MAX_REFERENCE_SEQUENCE}."
        )


def _counter_floor(entity_type: str, v1_numbers: dict[str, int], first_sequence: int) -> int:
    """Return the lowest counter value an entity type needs before references are given."""
    if entity_type == "sevadar":
        return max(v1_numbers.values()) + 1 if v1_numbers else 1
    return first_sequence


def _ensure_reference(
    db: Session,
    *,
    entity_type: str,
    entity_uuid: str,
    lease: IdentifierLease,
    centre_code: str,
    v1_number: int | None,
    created_by: str | None,
) -> HumanReferenceEnsureRecord:
    existing = db.exec(
        select(ExternalIdentifierAlias).where(
            ExternalIdentifierAlias.entity_type == entity_type,
            ExternalIdentifierAlias.entity_uuid == entity_uuid,
            ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
            ExternalIdentifierAlias.valid_to.is_(None),
        )
    ).first()
    entity_prefix = ENTITY_PREFIXES[entity_type]
    try:
        alias = allocate_human_reference(
            db,
            entity_type=entity_type,
            entity_uuid=entity_uuid,
            centre_id=lease.centre_id,
            lease=lease,
            created_by=created_by,
            sequence=v1_number,
        )
    except IdentifierAliasConflict as exc:
        if v1_number is None:
            raise
        raise IdentifierAliasConflict(
            f"Human reference for SIMS v1 sevadar number {v1_number} cannot be allocated "
            f"because another record already holds {entity_prefix}-{centre_code}-"
            f"{v1_number:06d}. Resolve the clash, then run again."
        ) from exc
    _, _, sequence = parse_human_reference(
        alias.external_id,
        expected_entity_prefix=entity_prefix,
        expected_centre_code=centre_code,
    )
    return HumanReferenceEnsureRecord(
        entity_type=entity_type,
        entity_uuid=entity_uuid,
        external_id=alias.external_id,
        namespace=alias.namespace,
        sequence=sequence,
        created=existing is None,
    )


def ensure_human_references(
    db: Session,
    *,
    writer_id: str,
    created_by: str | None = None,
    lease_seconds: int = 30,
    first_sangat_family_sequence: int = 1,
) -> tuple[HumanReferenceEnsureRecord, ...]:
    """Ensure deterministic references in the configured database-centre namespace.

    A sevadar with a SIMS v1 number gets that number as its sequence. The sevadar
    counter first rises past the highest v1 number, so references made in v2 follow
    it. The sangat and family counters first rise to ``first_sangat_family_sequence``.
    No counter is ever lowered, and existing references never change.
    """
    _check_first_sequence(first_sangat_family_sequence)
    configured_centre_id = database_centre_id(db)
    configured_centre = db.get(Centre, configured_centre_id)
    if configured_centre is None:
        raise DatabaseCentreNotConfigured(
            "The configured database centre does not exist",
            table_absent=False,
        )
    centre_code = str(configured_centre.code).upper()
    v1_numbers = _sevadar_v1_numbers(db)
    results: list[HumanReferenceEnsureRecord] = []
    for entity_type, query in _ENSURE_QUERIES.items():
        lease = acquire_writer_lease(
            db,
            centre_id=configured_centre_id,
            entity_type=entity_type,
            writer_id=writer_id,
            lease_seconds=lease_seconds,
        )
        try:
            floor = _counter_floor(entity_type, v1_numbers, first_sangat_family_sequence)
            if floor > 1:
                _raise_sequence_floor(db, lease, floor=floor)
            for row in db.execute(text(query)).all():
                entity_uuid = str(row[0])
                v1_number = v1_numbers.get(entity_uuid) if entity_type == "sevadar" else None
                results.append(
                    _ensure_reference(
                        db,
                        entity_type=entity_type,
                        entity_uuid=entity_uuid,
                        lease=lease,
                        centre_code=centre_code,
                        v1_number=v1_number,
                        created_by=created_by,
                    )
                )
        finally:
            release_writer_lease(db, lease)
    return tuple(results)


def current_human_references(
    db: Session,
    *,
    entity_type: str,
    entity_uuids: list[str],
) -> dict[str, str]:
    """Return current human references without exposing internal IDs."""
    _validate_entity_type(entity_type)
    unique_ids = list(dict.fromkeys(entity_uuids))
    if not unique_ids:
        return {}
    now = utc_now()
    aliases = db.exec(
        select(ExternalIdentifierAlias).where(
            ExternalIdentifierAlias.entity_type == entity_type,
            ExternalIdentifierAlias.entity_uuid.in_(unique_ids),
            ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
            ExternalIdentifierAlias.valid_from <= now,
            or_(
                ExternalIdentifierAlias.valid_to.is_(None),
                ExternalIdentifierAlias.valid_to > now,
            ),
        )
    ).all()
    return {alias.entity_uuid: alias.external_id for alias in aliases}


def display_reference(
    human_reference: str | None,
    simsv1_sevadar_id: int | str | None = None,
) -> str:
    if human_reference:
        return human_reference
    if simsv1_sevadar_id is not None:
        return f"#{simsv1_sevadar_id}"
    return "Unavailable"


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
    try:
        db_centre_id = database_centre_id(db)
    except DatabaseCentreNotConfigured:
        db_centre_id = None
    scope_filter = or_(
        ExternalIdentifierAlias.site_scope == centre_id,
        ExternalIdentifierAlias.site_scope.is_(None),
    )
    if db_centre_id is not None and db_centre_id != centre_id:
        scope_filter = or_(
            scope_filter,
            and_(
                ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
                ExternalIdentifierAlias.site_scope == db_centre_id,
            ),
        )
    filters = [
        ExternalIdentifierAlias.external_id == external_id,
        ExternalIdentifierAlias.entity_type == entity_type,
        scope_filter,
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
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))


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

    try:
        allocation_centre_id = database_centre_id(db)
    except DatabaseCentreNotConfigured as exc:
        if exc.table_absent:
            allocation_centre_id = centre_id
        else:
            raise

    try:
        lease = acquire_writer_lease(
            db,
            centre_id=allocation_centre_id,
            entity_type=entity_type,
            writer_id=writer_id,
        )
        try:
            return allocate_human_reference(
                db,
                entity_type=entity_type,
                entity_uuid=entity_uuid,
                centre_id=allocation_centre_id,
                lease=lease,
                created_by=created_by,
            )
        finally:
            release_writer_lease(db, lease)
    except DatabaseCentreNotConfigured:
        raise
    except IdentifierError as exc:
        raise alias_to_http_error(exc) from exc
