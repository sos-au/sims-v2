"""Plan 10 Package 4 — bounded audit explorer query + redacted export."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import or_, text
from sqlmodel import Session, col, select

from app.core.sql import full_name_expr
from app.core.time import as_utc, utc_now
from app.models.audit_log import PLAIN_LABEL_FIELDS, AuditLogRead
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.id_card import IdCard
from app.models.identifier_alias import ExternalIdentifierAlias, IdentifierType
from app.models.qr_credential import QrCredential
from app.models.rotation import RotationCycle
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar
from app.models.user import User
from app.models.waitlist import WaitlistEntry, WaitlistType
from app.services import audit_service
from app.services.audit_contract import redact_reason, redact_value
from app.services.audit_labels import (
    NO_REFERENCE,
    action_label,
    class_label,
    display_value,
    entity_label,
    field_label,
    reason_text,
    source_label,
)
from app.services.audit_registry import AUDIT_LIST_MAX_LIMIT
from app.services.display_time import (
    database_time_zone,
    export_datetime,
    file_stamp,
)
from app.services.filter_description import filter_text
from app.services.identifiers import current_human_references

CLASSIFICATION = "INTERNAL_AUDIT_EVIDENCE"
EXPORT_FORMATS = frozenset({"csv", "json"})
_UUID_RE = re.compile(
    r"(?i)(?<![0-9a-f])[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9a-f])"
)

CSV_COLUMNS = (
    "When",
    "Record type",
    "Record",
    "Action",
    "Kind of activity",
    "Source",
    "Field",
    "Old value",
    "New value",
    "Reason",
    "Correlation reference",
    "Subject version",
    "Redaction policy",
    "Centre",
    "Done by",
    "Schema version",
)


@dataclass(frozen=True)
class AuditQueryFilters:
    entity_type: str | None = None
    entity_id: str | None = None
    entity_ids: tuple[str, ...] = ()
    entity_reference: str | None = None
    entity_reference_not_found: bool = False
    centre_id: str | None = None
    centre_reference: str | None = None
    event_class: str | None = None
    action: str | None = None
    source: str | None = None
    correlation_id: str | None = None


@dataclass(frozen=True)
class AuditExportResult:
    body: bytes
    media_type: str
    filename: str
    generation_id: str
    generated_at: datetime
    checksum_sha256: str
    classification: str
    filter_scope: dict[str, Any]
    row_count: int
    matched_row_count: int
    truncated: bool
    manifest: dict[str, Any]


def freeze_filter_scope(
    filters: AuditQueryFilters,
    *,
    scoped_centres: set[str] | None,
    limit: int,
    offset: int = 0,
    snapshot_at: datetime | None = None,
    export_format: str | None = None,
    scoped_centre_references: set[str] | None = None,
) -> dict[str, Any]:
    if scoped_centre_references is None:
        centres: list[str] | None = None if scoped_centres is None else []
    else:
        centres = sorted(scoped_centre_references)
    entity_reference = filters.entity_reference
    first_id = filters.entity_id or (filters.entity_ids[0] if filters.entity_ids else None)
    if entity_reference is None and first_id:
        entity_reference = (
            "Reference unavailable" if _UUID_RE.search(first_id) else "[INTERNAL_REFERENCE]"
        )
    return {
        "entity_type": filters.entity_type,
        "entity_reference": _public_reference(entity_reference),
        "centre_reference": _public_reference(filters.centre_reference),
        "event_class": filters.event_class,
        "action": filters.action,
        "source": filters.source,
        "correlation_id": _public_reference(filters.correlation_id),
        "centre_references": centres,
        "limit": limit,
        "offset": offset,
        "snapshot_at": snapshot_at.isoformat() if snapshot_at else None,
        "format": export_format,
    }


def filter_scope_digest(filter_scope: dict[str, Any]) -> str:
    payload = json.dumps(filter_scope, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_where(
    filters: AuditQueryFilters,
    *,
    scoped: set[str] | None,
) -> tuple[str, dict[str, Any]]:
    where = ["1=1"]
    params: dict[str, Any] = {}
    if scoped is not None:
        ph = ",".join(f":c{i}" for i in range(len(scoped)))
        where.append(f"a.centre_id IN ({ph})")
        for i, cid in enumerate(sorted(scoped)):
            params[f"c{i}"] = cid
    if filters.entity_type:
        where.append("a.entity_type = :etype")
        params["etype"] = filters.entity_type
    if filters.entity_reference_not_found:
        where.append("1 = 0")
    elif filters.entity_id:
        where.append("a.entity_id = :eid")
        params["eid"] = filters.entity_id
    elif filters.entity_ids:
        names = [f":eid{i}" for i in range(len(filters.entity_ids))]
        where.append(f"a.entity_id IN ({','.join(names)})")
        params.update(zip((n[1:] for n in names), filters.entity_ids, strict=True))
    if filters.event_class:
        where.append("a.event_class = :eclass")
        params["eclass"] = filters.event_class
    if filters.action:
        where.append("a.action = :action")
        params["action"] = filters.action
    if filters.source:
        where.append("a.source = :source")
        params["source"] = filters.source
    if filters.correlation_id:
        where.append("a.correlation_id = :corr")
        params["corr"] = filters.correlation_id
    return " AND ".join(where), params


def _person_name(first_name: str | None, last_name: str | None) -> str:
    return f"{(first_name or '').strip()} {(last_name or '').strip()}".strip()


def _card_text(card_id: str | None, name: str) -> str | None:
    if card_id and name:
        return f"card {card_id} · {name}"
    if card_id:
        return f"card {card_id}"
    return name or None


def _qr_text(card_id: str | None, name: str) -> str | None:
    if name and card_id:
        return f"{name} (card {card_id})"
    return name or (f"card {card_id}" if card_id else None)


def _card_family_references(db: Session, rows: list[Any]) -> dict[tuple[str, str], str]:
    """Card and QR code references with the sevadar's name: one query per entity type."""
    found: dict[tuple[str, str], str] = {}
    for entity_type, model, text_for in (
        ("id_card", IdCard, _card_text),
        ("qr_credential", QrCredential, _qr_text),
    ):
        ids = list({row.entity_id for row in rows if row.entity_type == entity_type})
        if not ids:
            continue
        query = (
            select(model.id, Sevadar.card_id, Sangat.first_name, Sangat.last_name)
            .join(Sevadar, col(Sevadar.id) == col(model.sevadar_id))
            .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
            .where(col(model.id).in_(ids))
            .limit(len(ids))
        )
        for entity_id, card_id, first_name, last_name in db.exec(query).all():
            text_value = text_for(card_id, _person_name(first_name, last_name))
            if text_value:
                found[(entity_type, entity_id)] = text_value
    return found


def _add_sevadar_names(
    db: Session, rows: list[Any], references: dict[tuple[str, str], str]
) -> None:
    ids = list({row.entity_id for row in rows if row.entity_type == "sevadar"})
    if not ids:
        return
    query = (
        select(Sevadar.id, Sangat.first_name, Sangat.last_name)
        .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
        .where(col(Sevadar.id).in_(ids))
        .limit(len(ids))
    )
    for sevadar_id, first_name, last_name in db.exec(query).all():
        name = _person_name(first_name, last_name)
        reference = references.get(("sevadar", sevadar_id))
        joined = " · ".join(part for part in (reference, name) if part)
        if joined:
            references[("sevadar", sevadar_id)] = joined


def entity_references_for_rows(db: Session, rows: list[Any]) -> dict[tuple[str, str], str]:
    """Human references for a page of rows, at most one query per entity type."""
    references = _legacy_entity_references(db, rows)
    _add_sevadar_names(db, rows, references)
    references.update(_card_family_references(db, rows))
    return references


def _legacy_entity_references(db: Session, rows: list[Any]) -> dict[tuple[str, str], str]:
    references: dict[tuple[str, str], str] = {}
    for entity_type in ("sangat", "family", "sevadar"):
        entity_ids = list({row.entity_id for row in rows if row.entity_type == entity_type})
        references.update(
            {
                (entity_type, entity_id): reference
                for entity_id, reference in current_human_references(
                    db,
                    entity_type=entity_type,
                    entity_uuids=entity_ids,
                ).items()
            }
        )

    missing_sevadar_ids = [
        row.entity_id
        for row in rows
        if row.entity_type == "sevadar" and (row.entity_type, row.entity_id) not in references
    ]
    if missing_sevadar_ids:
        placeholders = ", ".join(f":sid{index}" for index in range(len(missing_sevadar_ids)))
        simsv1_rows = db.execute(
            text(f"SELECT id, simsv1_sevadar_id FROM sevadar WHERE id IN ({placeholders})"),
            {f"sid{index}": value for index, value in enumerate(missing_sevadar_ids)},
        ).all()
        references.update(
            {("sevadar", row[0]): f"#{row[1]}" for row in simsv1_rows if row[1] is not None}
        )
    centre_ids = list({row.entity_id for row in rows if row.entity_type == "centre"})
    if centre_ids:
        references.update(
            {
                ("centre", row[0]): row[1]
                for row in db.exec(
                    select(Centre.id, Centre.name).where(Centre.id.in_(centre_ids))
                ).all()
            }
        )
    user_ids = list({row.entity_id for row in rows if row.entity_type == "user"})
    if user_ids:
        references.update(
            {
                ("user", row[0]): row[1]
                for row in db.exec(
                    select(User.id, User.username).where(User.id.in_(user_ids))
                ).all()
            }
        )
    return references


def centre_references_for_ids(db: Session, centre_ids: set[str]) -> set[str]:
    if not centre_ids:
        return set()
    return {
        row[1]
        for row in db.exec(select(Centre.id, Centre.name).where(Centre.id.in_(centre_ids))).all()
    }


def centre_reference_map_for_rows(db: Session, rows: list[Any]) -> dict[str, str]:
    centre_ids = {row.centre_id for row in rows if row.centre_id}
    if not centre_ids:
        return {}
    return {
        row[0]: row[1]
        for row in db.exec(select(Centre.id, Centre.name).where(Centre.id.in_(centre_ids))).all()
    }


ID_CARD_MATCH_LIMIT = 200


def id_card_ids_for_reference(
    db: Session,
    *,
    reference: str,
    centre_id: str | None = None,
    scoped_centre_ids: set[str] | None = None,
) -> tuple[str, ...]:
    """Return every card row (live and closed) of the sevadar holding this card ID."""
    query = (
        select(IdCard.id)
        .join(Sevadar, col(Sevadar.id) == col(IdCard.sevadar_id))
        .where(Sevadar.card_id == reference.strip())
    )
    scope = scoped_centre_ids if centre_id is None else {centre_id}
    if scope is not None:
        query = query.where(IdCard.centre_id.in_(scope))
    return tuple(db.exec(query.order_by(col(IdCard.id)).limit(ID_CARD_MATCH_LIMIT)).all())


def entity_id_for_reference(
    db: Session,
    *,
    entity_type: str | None,
    reference: str,
    centre_id: str | None = None,
    scoped_centre_ids: set[str] | None = None,
) -> str | None:
    """Resolve one human reference to internal ID for bounded audit filtering."""
    cleaned = reference.strip()
    if not cleaned:
        return None
    if entity_type in {None, "sangat", "family", "sevadar"}:
        now = utc_now()
        alias_query = (
            select(ExternalIdentifierAlias.entity_uuid)
            .distinct()
            .where(
                ExternalIdentifierAlias.external_id == cleaned,
                ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
                ExternalIdentifierAlias.valid_from <= now,
                or_(
                    ExternalIdentifierAlias.valid_to.is_(None),
                    ExternalIdentifierAlias.valid_to > now,
                ),
            )
            .limit(2)
        )
        if entity_type:
            alias_query = alias_query.where(ExternalIdentifierAlias.entity_type == entity_type)
        alias_scope = scoped_centre_ids if centre_id is None else {centre_id}
        if alias_scope is not None:
            alias_query = alias_query.where(
                or_(
                    ExternalIdentifierAlias.site_scope.in_(alias_scope),
                    ExternalIdentifierAlias.site_scope.is_(None),
                )
            )
        aliases = {value for value in db.exec(alias_query).all() if value}
        if len(aliases) == 1:
            return aliases.pop()
    if entity_type in {None, "sevadar"} and cleaned.startswith("#"):
        try:
            simsv1_id = int(cleaned[1:])
        except ValueError:
            simsv1_id = None
        if simsv1_id is not None:
            simsv1_query = (
                select(Sevadar.id)
                .join(Sangat, Sangat.id == Sevadar.sangat_id)
                .where(Sevadar.simsv1_sevadar_id == simsv1_id)
            )
            simsv1_scope = scoped_centre_ids if centre_id is None else {centre_id}
            if simsv1_scope is not None:
                simsv1_query = simsv1_query.where(Sangat.centre_id.in_(simsv1_scope))
            sevadars = db.exec(simsv1_query.limit(2)).all()
            if len(sevadars) == 1:
                return sevadars[0]
    if entity_type == "waitlist_entry":
        sangat_reference, separator, waitlist_type_code = cleaned.partition("/")
        if not separator or not waitlist_type_code:
            return None
        sangat_alias_query = (
            select(ExternalIdentifierAlias.entity_uuid)
            .distinct()
            .where(
                ExternalIdentifierAlias.external_id == sangat_reference,
                ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
                ExternalIdentifierAlias.entity_type == "sangat",
                ExternalIdentifierAlias.valid_from <= utc_now(),
                or_(
                    ExternalIdentifierAlias.valid_to.is_(None),
                    ExternalIdentifierAlias.valid_to > utc_now(),
                ),
            )
            .limit(2)
        )
        alias_scope = scoped_centre_ids if centre_id is None else {centre_id}
        if alias_scope is not None:
            sangat_alias_query = sangat_alias_query.where(
                or_(
                    ExternalIdentifierAlias.site_scope.in_(alias_scope),
                    ExternalIdentifierAlias.site_scope.is_(None),
                )
            )
        sangat_ids = db.exec(sangat_alias_query).all()
        if len(sangat_ids) == 1:
            waitlist_query = select(WaitlistEntry.id).where(
                WaitlistEntry.sangat_id == sangat_ids[0]
            )
            waitlist_query = waitlist_query.join(
                WaitlistType, WaitlistType.id == WaitlistEntry.waitlist_type_id
            ).where(WaitlistType.code == waitlist_type_code)
            waitlist_scope = scoped_centre_ids if centre_id is None else {centre_id}
            if waitlist_scope is not None:
                waitlist_query = waitlist_query.where(WaitlistEntry.centre_id.in_(waitlist_scope))
            waitlist_ids = db.exec(waitlist_query.limit(2)).all()
            if len(waitlist_ids) == 1:
                return waitlist_ids[0]
    if entity_type in {None, "centre"}:
        centre_scope = scoped_centre_ids
        if centre_scope is None and centre_id is not None:
            centre_scope = {centre_id}

        def _unique_centre_match(column: Any) -> str | None:
            query = select(Centre.id).where(column == cleaned)
            if centre_scope is not None:
                query = query.where(Centre.id.in_(centre_scope))
            matches = db.exec(query.limit(2)).all()
            return matches[0] if len(matches) == 1 else None

        centre = _unique_centre_match(Centre.code)
        if centre:
            return centre
        centre = _unique_centre_match(Centre.name)
        if centre:
            return centre
    if entity_type in {None, "user"}:
        user = db.exec(select(User.id).where(User.username == cleaned)).first()
        if user:
            return user
    if entity_type in {None, "id_card"}:
        card_query = (
            select(IdCard.id)
            .join(Sevadar, col(Sevadar.id) == col(IdCard.sevadar_id))
            .where(Sevadar.card_id == cleaned)
        )
        card_scope = scoped_centre_ids if centre_id is None else {centre_id}
        if card_scope is not None:
            card_query = card_query.where(IdCard.centre_id.in_(card_scope))
        card_ids = db.exec(card_query.limit(2)).all()
        if len(card_ids) == 1:
            return card_ids[0]
    if entity_type in {None, "rotation_cycle"}:
        cycle_query = select(RotationCycle.id).where(RotationCycle.name == cleaned)
        cycle_scope = scoped_centre_ids if centre_id is None else {centre_id}
        if cycle_scope is not None:
            cycle_query = cycle_query.where(RotationCycle.centre_id.in_(cycle_scope))
        cycle_ids = db.exec(cycle_query.limit(2)).all()
        if len(cycle_ids) == 1:
            return cycle_ids[0]
    return None


def row_to_read(
    row: Any,
    *,
    entity_reference: str | None = None,
    centre_reference: str | None = None,
) -> AuditLogRead:
    old_value = _redact_internal_uuid(redact_value(row.field, row.old_value))
    new_value = _redact_internal_uuid(redact_value(row.field, row.new_value))
    if entity_reference is None and _UUID_RE.search(row.entity_id or ""):
        entity_reference = "Reference unavailable"
    if centre_reference is None and _UUID_RE.search(row.centre_id or ""):
        centre_reference = "Reference unavailable"
    return AuditLogRead(
        entity_type=row.entity_type,
        entity_reference=_public_reference(entity_reference),
        action=row.action,
        event_class=row.event_class,
        source=row.source,
        schema_version=row.schema_version,
        field=row.field,
        old_value=old_value,
        new_value=new_value,
        correlation_id=_public_reference(row.correlation_id),
        reason=_redact_internal_uuid(redact_reason(row.reason)),
        subject_version=row.subject_version,
        redaction_policy=row.redaction_policy,
        centre_reference=_public_reference(centre_reference),
        actor_name=(row.actor_name or None),
        created_at=row.created_at,
    )


def row_to_plain(
    row: Any,
    *,
    zone: ZoneInfo,
    entity_reference: str | None = None,
    centre_reference: str | None = None,
) -> AuditLogRead:
    """The row as the screen and the CSV show it: codes plus plain words."""
    item = row_to_read(row, entity_reference=entity_reference, centre_reference=centre_reference)
    return item.model_copy(
        update={
            "entity_reference": entity_reference or NO_REFERENCE,
            "action_label": action_label(item.action),
            "entity_label": entity_label(item.entity_type),
            "class_label": class_label(item.event_class),
            "source_label": source_label(item.source),
            "field_label": field_label(item.field),
            "old_display": display_value(item.entity_type, item.field, item.old_value, zone),
            "new_display": display_value(item.entity_type, item.field, item.new_value, zone),
            "reason_display": reason_text(item.reason),
        }
    )


def _redact_internal_uuid(value: str | None) -> str | None:
    if value is None:
        return None
    return _UUID_RE.sub("[INTERNAL_REFERENCE]", value)


def _public_reference(value: str | None) -> str | None:
    if value is None:
        return None
    return "Reference unavailable" if _UUID_RE.search(value) else value


def select_sql(db: Session) -> str:
    return (
        "SELECT a.id, a.entity_type, a.entity_id, a.action, a.event_class, a.source, "
        "a.schema_version, a.field, a.old_value, a.new_value, a.correlation_id, a.reason, "
        "a.subject_version, a.redaction_policy, a.centre_id, a.created_at, "
        "CASE WHEN a.created_by = 'system' THEN 'System' "
        f"ELSE COALESCE(NULLIF({full_name_expr('u.first_name', 'u.last_name', db)}, ''), "
        "u.username) "
        "END AS actor_name "
        "FROM audit_log a LEFT JOIN user u ON u.id = a.created_by"
    )


def query_audit_rows(
    db: Session,
    *,
    filters: AuditQueryFilters,
    scoped: set[str] | None,
    limit: int,
    offset: int = 0,
    snapshot_at: datetime | None = None,
) -> tuple[int, list[Any]]:
    if limit < 1 or limit > AUDIT_LIST_MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {AUDIT_LIST_MAX_LIMIT}")
    if offset < 0 or offset > 100_000:
        raise ValueError("offset must be between 0 and 100000")
    where_sql, params = build_where(filters, scoped=scoped)
    snapshot_at = _database_snapshot_at(db, snapshot_at or utc_now())
    snapshot_where = f"{where_sql} AND a.created_at <= :snapshot_at"
    snapshot_bind = snapshot_at.replace(tzinfo=None)
    query_params = {**params, "snapshot_at": snapshot_bind}
    total = db.execute(
        text(f"SELECT COUNT(*) FROM audit_log a WHERE {snapshot_where}"), query_params
    ).scalar()
    rows = db.execute(
        text(
            f"{select_sql(db)} WHERE {snapshot_where} "
            "ORDER BY a.created_at DESC, a.id DESC LIMIT :lim OFFSET :off"
        ),
        {**query_params, "lim": limit, "off": offset},
    ).all()
    return int(total or 0), list(rows)


def _database_snapshot_at(db: Session, value: datetime) -> datetime:
    snapshot_at = as_utc(value)
    if db.get_bind().dialect.name == "mysql" and snapshot_at.microsecond:
        return snapshot_at.replace(microsecond=0) - timedelta(seconds=1)
    return snapshot_at


def is_investigative_list(filters: AuditQueryFilters) -> bool:
    """Selective access evidence: entity-targeted or correlation lookups only."""
    return bool(
        filters.entity_id
        or filters.entity_ids
        or filters.entity_reference
        or filters.correlation_id
    )


def record_list_access(
    db: Session,
    *,
    actor_id: str,
    filters: AuditQueryFilters,
    scoped: set[str] | None,
    total: int,
    limit: int,
    offset: int,
    snapshot_at: datetime,
) -> None:
    if not is_investigative_list(filters):
        return
    scope = freeze_filter_scope(
        filters,
        scoped_centres=scoped,
        limit=limit,
        offset=offset,
        snapshot_at=snapshot_at,
        scoped_centre_references=(
            centre_references_for_ids(db, scoped) if scoped is not None else None
        ),
    )
    digest = filter_scope_digest(scope)
    audit_service.record_registered(
        db,
        action="audit.log.list",
        entity_type="audit_log_query",
        entity_id=new_uuid(),
        actor_id=actor_id,
        centre_id=filters.centre_id,
        field="filter_digest",
        old_value=digest,
        new_value=str(total),
        correlation_id=filters.correlation_id,
    )
    db.commit()


def _csv_row(item: AuditLogRead, zone: ZoneInfo) -> list[object]:
    def value(stored: str | None) -> str:
        return display_value(item.entity_type, item.field, stored, zone, export=True)

    return [
        export_datetime(item.created_at, zone),
        item.entity_label or "",
        item.entity_reference or "",
        item.action_label or "",
        item.class_label or "",
        item.source_label or "",
        item.field_label or "",
        value(item.old_value),
        value(item.new_value),
        item.reason_display or "",
        item.correlation_id or "",
        item.subject_version if item.subject_version is not None else "",
        item.redaction_policy,
        item.centre_reference or "",
        item.actor_name or "",
        item.schema_version,
    ]


def render_csv(
    items: list[AuditLogRead],
    *,
    manifest: dict[str, Any],
    generated_label: str,
    filter_text: str,
    zone: ZoneInfo,
) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["# SIMS audit evidence export"])
    writer.writerow(["# Generated", generated_label])
    writer.writerow(["# Classification", manifest["classification"]])
    writer.writerow(["# Filters", filter_text])
    writer.writerow(["# Rows in file", manifest["row_count"]])
    writer.writerow(["# Rows matching the filters", manifest["matched_row_count"]])
    writer.writerow(["# Cut off at the row limit", "Yes" if manifest["truncated"] else "No"])
    writer.writerow([])
    writer.writerow(list(CSV_COLUMNS))
    for item in items:
        writer.writerow([csv_neutralise(cell) for cell in _csv_row(item, zone)])
    return buf.getvalue().encode("utf-8")


def csv_neutralise(value: object) -> str:
    """Prefix formula-like cells so spreadsheet apps treat them as text."""
    text_value = "" if value is None else str(value)
    first_visible = next(
        (
            character
            for character in text_value
            if not character.isspace() and unicodedata.category(character) not in {"Cc", "Cf"}
        ),
        "",
    )
    if first_visible in {"=", "+", "-", "@"}:
        return "'" + text_value
    return text_value


def _export_items(
    rows: list[Any],
    export_format: str,
    zone: ZoneInfo,
    entity_references: dict[tuple[str, str], str],
    centre_references: dict[str, str],
) -> list[AuditLogRead]:
    """CSV rows carry plain words; JSON rows stay machine data (codes only)."""
    items: list[AuditLogRead] = []
    for row in rows:
        reference = entity_references.get((row.entity_type, row.entity_id))
        centre = centre_references.get(row.centre_id)
        if export_format == "csv":
            items.append(
                row_to_plain(row, zone=zone, entity_reference=reference, centre_reference=centre)
            )
        else:
            items.append(row_to_read(row, entity_reference=reference, centre_reference=centre))
    return items


def render_json(items: list[AuditLogRead], *, manifest: dict[str, Any]) -> bytes:
    payload = {
        "manifest": manifest,
        "items": [item.model_dump(mode="json", exclude=PLAIN_LABEL_FIELDS) for item in items],
    }
    return (json.dumps(payload, sort_keys=True, indent=2) + "\n").encode("utf-8")


def export_audit_evidence(
    db: Session,
    *,
    actor_id: str,
    filters: AuditQueryFilters,
    scoped: set[str] | None,
    export_format: str,
    limit: int = AUDIT_LIST_MAX_LIMIT,
) -> AuditExportResult:
    if export_format not in EXPORT_FORMATS:
        raise ValueError(f"Unsupported export format: {export_format}")
    if limit < 1 or limit > AUDIT_LIST_MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {AUDIT_LIST_MAX_LIMIT}")

    generation_id = f"AUD-{new_uuid().replace('-', '')[:12].upper()}"
    generated_at = _database_snapshot_at(db, utc_now())
    filter_scope = freeze_filter_scope(
        filters,
        scoped_centres=scoped,
        limit=limit,
        snapshot_at=generated_at,
        export_format=export_format,
        scoped_centre_references=(
            centre_references_for_ids(db, scoped) if scoped is not None else None
        ),
    )
    total, rows = query_audit_rows(
        db,
        filters=filters,
        scoped=scoped,
        limit=limit,
        offset=0,
        snapshot_at=generated_at,
    )
    entity_references = entity_references_for_rows(db, rows)
    centre_references = centre_reference_map_for_rows(db, rows)
    zone = database_time_zone(db)
    items = _export_items(rows, export_format, zone, entity_references, centre_references)
    draft_manifest = {
        "generated_at": generated_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "classification": CLASSIFICATION,
        "filter_scope": filter_scope,
        "row_count": len(items),
        "matched_row_count": total,
        "truncated": total > len(items),
        "format": export_format,
        "redaction": "read-time redact_value/redact_reason",
    }
    if export_format == "csv":
        body = render_csv(
            items,
            manifest=draft_manifest,
            generated_label=export_datetime(generated_at, zone),
            filter_text=filter_text(db, filter_scope),
            zone=zone,
        )
        media_type = "text/csv; charset=utf-8"
        filename = f"audit_evidence_{file_stamp(db, generated_at)}.csv"
    else:
        body = render_json(items, manifest=draft_manifest)
        media_type = "application/json; charset=utf-8"
        filename = f"audit_evidence_{file_stamp(db, generated_at)}.json"

    checksum = hashlib.sha256(body).hexdigest()
    manifest = {
        **draft_manifest,
        "checksum_sha256": checksum,
        "filter_scope_digest": filter_scope_digest(filter_scope),
    }

    audit_service.record_registered(
        db,
        action="audit.log.export",
        entity_type="audit_log_export",
        entity_id=generation_id,
        actor_id=actor_id,
        centre_id=filters.centre_id,
        field="checksum",
        old_value=filter_scope_digest(filter_scope),
        new_value=checksum,
        reason="audit_evidence_export",
    )
    db.commit()

    return AuditExportResult(
        body=body,
        media_type=media_type,
        filename=filename,
        generation_id=generation_id,
        generated_at=generated_at,
        checksum_sha256=checksum,
        classification=CLASSIFICATION,
        filter_scope=filter_scope,
        row_count=len(items),
        matched_row_count=total,
        truncated=total > len(items),
        manifest=manifest,
    )
