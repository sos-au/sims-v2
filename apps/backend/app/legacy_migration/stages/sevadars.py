"""Sevadar, QR credential, identifier and profile relationship migration."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from app.legacy_migration.context import MigrationContext
from app.legacy_migration.ledger import LedgerEntry, MediaLedgerEntry
from app.legacy_migration.mappings import MappingBundle, MappingError
from app.legacy_migration.types import (
    DecisionDisposition,
    Disposition,
    MigrationIssue,
    RunStatus,
    SourceRef,
    StageResult,
)
from app.models.identifier_alias import ExternalIdentifierAlias, IdentifierType
from app.models.qr_credential import QrCredential, QrCredentialKind, QrCredentialStatus
from app.models.sangat import Sangat
from app.models.sevadar import (
    EmergencyContact,
    Language,
    Sevadar,
    SevadarLanguage,
)
from app.services.qr_credentials import digest_token


_SEVADAR_TABLE = "sevamgmt_sevadar"
_LANGUAGE_TABLE = "sevamgmt_sevadar_languages"
_ALIAS_NAMESPACE = "simsv1"


def _rows(source: sqlite3.Connection, table: str, order: str) -> Iterator[sqlite3.Row]:
    cursor = source.execute(f'SELECT * FROM "{table}" ORDER BY {order} ASC')
    while batch := cursor.fetchmany(256):
        yield from batch


def _record(
    context: MigrationContext,
    source_ref: SourceRef,
    disposition: Disposition,
    *,
    target: str | None = None,
    archive: str | None = None,
    reason: str = "",
) -> None:
    if context.ledger is not None:
        context.ledger.add_entry(
            LedgerEntry(
                source_ref,
                disposition,
                target_ref=target,
                archive_ref=archive,
                reason=reason,
            )
        )


def _issue(
    context: MigrationContext,
    kind: str,
    source_ref: SourceRef,
    summary: str,
    *,
    record: bool = True,
) -> str:
    issue = MigrationIssue(kind, source_ref, summary)
    context.add_issue(issue)
    if record:
        _record(context, source_ref, Disposition.QUARANTINED, reason=summary)
    return issue.issue_id


def _archive_ref(source_ref: SourceRef) -> str:
    return f"archive:{source_ref.source_table}:{source_ref.source_primary_key}"


def _mapped_fields(
    bundle: MappingBundle, row: Mapping[str, Any]
) -> dict[str, Any]:
    return {
        mapping.target_column: row[column]
        for column, mapping in bundle.fields[_SEVADAR_TABLE].items()
        if mapping.action == "migrate" and mapping.target_column is not None
    }


def _card_identifier(source_id: Any) -> str:
    if isinstance(source_id, bool) or not isinstance(source_id, int) or source_id < 0:
        raise MappingError("legacy sevadar ID must be a non-negative integer")
    return f"3{source_id:04d}"


def _alias_active_key(
    source_system: str,
    namespace: str,
    entity_type: str,
    external_id: str,
    site_scope: str,
) -> str:
    payload = json.dumps(
        [source_system, namespace, entity_type, external_id, site_scope],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(payload).hexdigest()


def _source_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        raise MappingError("legacy sevadar creation date is invalid")
    return parsed.replace(tzinfo=parsed.tzinfo or UTC).astimezone(UTC)


def _token(row: Mapping[str, Any]) -> str | None:
    value = row.get("qr_code")
    if value is None:
        return None
    if not isinstance(value, str):
        raise MappingError("legacy QR token is not text")
    return value if value.strip() else None


def _photo_reference(
    context: MigrationContext, source_ref: SourceRef, value: Any
) -> str | None:
    if value is None or not str(value).strip():
        return None
    relative = Path(str(value))
    if relative.is_absolute() or ".." in relative.parts or "." in relative.parts:
        raise MappingError("photo reference must be relative and normalised")
    root = getattr(context, "source_media_root", None)
    path = root / relative if root is not None else None
    if path is not None and path.is_file():
        digest = hashlib.sha256()
        size = 0
        with path.open("rb") as stream:
            while chunk := stream.read(1_048_576):
                digest.update(chunk)
                size += len(chunk)
        media_hash = digest.hexdigest()
        disposition = "MIGRATE"
        missing = False
    else:
        media_hash = source_ref.source_row_hash
        size = 0
        disposition = "REVIEW"
        missing = True
    media_ledger = getattr(context, "media_ledger", None)
    if media_ledger is not None:
        media_ledger.add_entry(
            MediaLedgerEntry(
                "database",
                f"{source_ref.source_table}:{source_ref.source_primary_key}:image",
                relative.as_posix(),
                media_hash,
                size,
                disposition,
            )
        )
    context.media_references.setdefault("sevadar_photo", []).append(
        {
            "source_table": source_ref.source_table,
            "source_primary_key": source_ref.source_primary_key,
            "source_row_hash": source_ref.source_row_hash,
            "relative_path": relative.as_posix(),
            "sha256": media_hash,
            "size": size,
            "disposition": disposition,
            "missing": missing,
        }
    )
    return "PHOTO_MEDIA_MISSING" if missing else None


def _relationship(
    source: sqlite3.Connection, bundle: MappingBundle, value: Any
) -> str | None:
    if value is None or not str(value).strip():
        return None
    candidates = [str(value).strip()]
    row = source.execute(
        'SELECT "field_value", "short_description", "long_description" '
        'FROM "configmgmt_codes" WHERE "field_value" = ?',
        (str(value).strip(),),
    ).fetchone()
    if row is not None:
        candidates.extend(str(item).strip() for item in row if item)
    for candidate in candidates:
        source_value = candidate.upper().replace("-", "_").replace(" ", "_")
        try:
            return bundle.code(
                "ContactRelationship",
                source_value,
                "emergency_contact",
                "relationship",
            )
        except MappingError:
            continue
    raise MappingError("legacy contact relationship has no reviewed target mapping")


def _contacts(
    context: MigrationContext,
    source: sqlite3.Connection,
    bundle: MappingBundle,
    row: Mapping[str, Any],
    sevadar_id: str,
) -> list[EmergencyContact]:
    contacts: list[EmergencyContact] = []
    slots = (
        ("emergency", row.get("emergency_contact_name"), row.get("emergency_contact_phone"), row.get("contact_relationship_id"), False),
        ("parent_1", row.get("parent_1_name"), row.get("parent_1_number"), "PARENT", True),
        ("parent_2", row.get("parent_2_name"), row.get("parent_2_number"), "PARENT", False),
    )
    for slot, name, phone, relationship, primary in slots:
        if name is None or not str(name).strip():
            continue
        contact_id = str(context.target_id("emergency_contact", f"{row['id']}:{slot}"))
        contacts.append(
            EmergencyContact(
                id=contact_id,
                sevadar_id=sevadar_id,
                name=str(name).strip(),
                phone=str(phone).strip() if phone is not None and str(phone).strip() else None,
                relationship=_relationship(source, bundle, relationship),
                is_primary=primary,
                created_by=row.get("created_by"),
                updated_by=row.get("updated_by"),
            )
        )
    return contacts


_MAX_PREFLIGHT_ROWS = 100_000


def _preflight(
    context: MigrationContext,
    source: sqlite3.Connection,
    session: Session,
) -> tuple[dict[Any, tuple[str, ...]], dict[Any, SourceRef], dict[Any, str]]:
    issues: dict[Any, list[str]] = {}
    photo_issues: dict[Any, str] = {}
    card_ids: dict[str, Any] = {}
    digests: dict[str, Any] = {}
    row_count = 0

    def mark(source_id: Any, reason: str) -> None:
        issues.setdefault(source_id, []).append(reason)

    for row in _rows(source, _SEVADAR_TABLE, '"id"'):
        row_count += 1
        if row_count > _MAX_PREFLIGHT_ROWS:
            raise MappingError("sevadar preflight row limit exceeded")
        values = dict(row)
        source_id = values["id"]
        source_ref = SourceRef.from_row(_SEVADAR_TABLE, source_id, values)
        try:
            photo_issue = _photo_reference(context, source_ref, values.get("image"))
            if photo_issue:
                photo_issues[source_id] = photo_issue
            card_id = _card_identifier(source_id)
            previous = card_ids.setdefault(card_id, source_id)
            if previous != source_id:
                mark(source_id, "legacy displayed identifier collides")
                mark(previous, "legacy displayed identifier collides")
            if session.exec(
                select(Sevadar).where(Sevadar.simsv1_card_id == card_id)
            ).first() is not None:
                mark(source_id, "legacy displayed identifier already exists")
            token = _token(values)
            if token is not None:
                digest = digest_token(token)
                previous = digests.setdefault(digest, source_id)
                if previous != source_id:
                    mark(source_id, "global QR digest collides")
                    mark(previous, "global QR digest collides")
                if session.exec(
                    select(QrCredential).where(QrCredential.token_digest == digest)
                ).first() is not None:
                    mark(source_id, "global QR digest already exists")
            person_id = values.get("person_id")
            if person_id is None:
                mark(source_id, "source person ID is missing")
            else:
                sangat = session.get(
                    Sangat, str(context.target_id("sangat_person", person_id))
                )
                if sangat is None:
                    mark(source_id, "source person is not present in the target person map")
                else:
                    active_key = _alias_active_key(
                        context.source_system,
                        _ALIAS_NAMESPACE,
                        "sevadar",
                        str(source_id),
                        sangat.centre_id,
                    )
                    if session.exec(
                        select(ExternalIdentifierAlias).where(
                            ExternalIdentifierAlias.active_key == active_key
                        )
                    ).first() is not None:
                        mark(source_id, "legacy identifier alias already exists")
        except (MappingError, TypeError, ValueError) as error:
            mark(source_id, str(error))

    refs: dict[Any, SourceRef] = {}
    if issues:
        for row in _rows(source, _SEVADAR_TABLE, '"id"'):
            source_id = row["id"]
            if source_id in issues:
                refs[source_id] = SourceRef.from_row(
                    _SEVADAR_TABLE, source_id, dict(row)
                )
    return {key: tuple(value) for key, value in issues.items()}, refs, photo_issues


def _language_values(value: Any) -> tuple[str, ...]:
    if value is None or not str(value).strip():
        return ()
    raw = str(value).strip()
    try:
        decoded = json.loads(raw)
    except json.JSONDecodeError:
        decoded = None
    if isinstance(decoded, list):
        values = decoded
    else:
        values = raw.replace(";", ",").split(",")
    return tuple(str(item).strip() for item in values if str(item).strip())


def _has_unmapped_languages(bundle: MappingBundle, value: Any) -> bool:
    for language in _language_values(value):
        try:
            bundle.code("Language", language.upper(), "language", "code")
        except MappingError:
            return True
    return False


def _decision_for(
    context: MigrationContext, source_ref: SourceRef
) -> Mapping[str, Any] | None:
    return next(
        (
            item
            for item in context.decisions
            if item.get("issue_id") == source_ref.issue_id
            or (
                item.get("source_table") == source_ref.source_table
                and item.get("source_primary_key") == source_ref.source_primary_key
            )
        ),
        None,
    )


def sevadars_decision_issues(
    source: sqlite3.Connection, bundle: MappingBundle | None = None
) -> tuple[MigrationIssue, ...]:
    """Return stable issues for language values that require review."""
    mapping = bundle or MappingBundle.load(source_connection=source)
    issues: list[MigrationIssue] = []
    for row in _rows(source, _SEVADAR_TABLE, '"id"'):
        values = dict(row)
        if _has_unmapped_languages(mapping, values.get("other_languages")):
            source_ref = SourceRef.from_row(_SEVADAR_TABLE, values["id"], values)
            issues.append(
                MigrationIssue(
                    "LANGUAGE_MAPPING_INVALID",
                    source_ref,
                    "legacy free-text language requires a reviewed mapping",
                )
            )
    for row in _rows(source, _LANGUAGE_TABLE, '"sevadar_id", "codes_id", "id"'):
        values = dict(row)
        try:
            mapping.code("Language", str(values["codes_id"]), "language", "code")
        except MappingError:
            source_ref = SourceRef.from_row(_LANGUAGE_TABLE, values["id"], values)
            issues.append(
                MigrationIssue(
                    "LANGUAGE_MAPPING_INVALID",
                    source_ref,
                    "legacy language requires a reviewed mapping",
                )
            )
    return tuple(issues)


def migrate_sevadars(
    context: MigrationContext,
    source: sqlite3.Connection,
    decisions: tuple[Mapping[str, Any], ...] = (),
) -> StageResult:
    """Import sevadars after people, with collision-safe credential preflight."""
    if decisions:
        context.decisions = tuple(decisions)
    session: Session = context.target_session
    issue_ids: list[str] = []
    processed = 0
    imported: set[Any] = set()
    try:
        bundle = context.mapping_bundle or MappingBundle.load(source_connection=source)
        preflight, refs, photo_issues = _preflight(context, source, session)
        session.rollback()
        if preflight:
            with session.begin():
                for source_id, source_ref in refs.items():
                    if source_id not in preflight:
                        continue
                    reason = "; ".join(preflight[source_id])
                    issue_ids.append(_issue(context, "SEVADAR_PREFLIGHT", source_ref, reason))

                for row in _rows(source, _LANGUAGE_TABLE, '"sevadar_id", "codes_id", "id"'):
                    if row["sevadar_id"] not in preflight:
                        continue
                    ref = SourceRef.from_row(_LANGUAGE_TABLE, row["id"], dict(row))
                    _record(context, ref, Disposition.QUARANTINED, reason="parent sevadar preflight failed")

        with session.begin():
            for row in _rows(source, _SEVADAR_TABLE, '"id"'):
                values = dict(row)
                source_id = values["id"]
                if source_id in preflight:
                    continue
                source_ref = SourceRef.from_row(_SEVADAR_TABLE, source_id, values)
                target_id = str(context.target_id(_SEVADAR_TABLE, source_id))
                row_migrated = False
                try:
                    person_id = values.get("person_id")
                    sangat_id = str(context.target_id("sangat_person", person_id))
                    sangat = session.get(Sangat, sangat_id)
                    if sangat is None:
                        raise MappingError("source person is not present in the target person map")
                    mapped = _mapped_fields(bundle, values)
                    mapped.update(
                        {
                            "id": target_id,
                            "sangat_id": sangat_id,
                            "simsv1_sevadar_id": source_id,
                            "simsv1_card_id": _card_identifier(source_id),
                            "status": bundle.code(
                                "Status",
                                str(values["status_id"]),
                                "sevadar",
                                "status",
                            ),
                        }
                    )
                    contacts = _contacts(context, source, bundle, values, target_id)
                    created_at = _source_datetime(values["created_dttm"])
                    sevadar = Sevadar(**mapped, created_at=created_at, updated_at=created_at)
                    session.add(sevadar)
                    session.flush()
                    for contact in contacts:
                        session.add(contact)
                    alias_external_id = str(source_id)
                    alias = ExternalIdentifierAlias(
                        id=str(context.target_id("external_identifier_alias", source_id)),
                        source_system=context.source_system,
                        namespace=_ALIAS_NAMESPACE,
                        identifier_type=IdentifierType.LEGACY,
                        entity_type="sevadar",
                        external_id=alias_external_id,
                        site_scope=sangat.centre_id,
                        entity_uuid=target_id,
                        valid_from=created_at,
                        source_row=source_ref.source_row_hash,
                        confidence="exact",
                        provenance={"source_table": _SEVADAR_TABLE, "source_row_hash": source_ref.source_row_hash},
                        active_key=_alias_active_key(context.source_system, _ALIAS_NAMESPACE, "sevadar", alias_external_id, sangat.centre_id),
                        created_by=values.get("created_by"),
                        updated_by=values.get("updated_by"),
                    )
                    session.add(alias)
                    token = _token(values)
                    if token is not None:
                        session.add(
                            QrCredential(
                                id=str(context.target_id("qr_credential", source_id)),
                                sevadar_id=target_id,
                                centre_id=sangat.centre_id,
                                token_digest=digest_token(token),
                                kind=QrCredentialKind.LEGACY,
                                status=QrCredentialStatus.ACTIVE,
                                issued_at=created_at,
                                created_by=values.get("created_by"),
                                updated_by=values.get("updated_by"),
                            )
                        )
                    row_migrated = True
                    photo_issue = photo_issues.get(source_id)
                    if photo_issue:
                        issue_ids.append(_issue(context, photo_issue, source_ref, "photo reference is not present in source media", record=False))
                except (MappingError, TypeError, ValueError) as error:
                    issue_ids.append(_issue(context, "SEVADAR_MAPPING_INVALID", source_ref, str(error)))
                if not row_migrated:
                    continue
                if _has_unmapped_languages(bundle, values.get("other_languages")):
                    decision = _decision_for(context, source_ref)
                    if decision is not None and decision.get("resolution") == DecisionDisposition.ARCHIVE.value:
                        context.add_issue(
                            MigrationIssue(
                                "LANGUAGE_MAPPING_INVALID",
                                source_ref,
                                "legacy free-text language archived by reviewed decision",
                            )
                        )
                    else:
                        issue_ids.append(
                            _issue(
                                context,
                                "LANGUAGE_MAPPING_INVALID",
                                source_ref,
                                "legacy free-text language requires a reviewed mapping",
                                record=False,
                            )
                        )
                imported.add(source_id)
                _record(
                    context,
                    source_ref,
                    Disposition.TRANSFORMED,
                    target=target_id,
                    archive=_archive_ref(source_ref),
                    reason="legacy sevadar projection preserves archived fields",
                )
                processed += 1

            for row in _rows(source, _LANGUAGE_TABLE, '"sevadar_id", "codes_id", "id"'):
                values = dict(row)
                source_ref = SourceRef.from_row(_LANGUAGE_TABLE, values["id"], values)
                parent_id = values["sevadar_id"]
                if parent_id in preflight:
                    continue
                target_sevadar_id = str(context.target_id(_SEVADAR_TABLE, parent_id))
                if parent_id not in imported:
                    issue_ids.append(_issue(context, "SEVADAR_LANGUAGE_DEPENDENCY", source_ref, "parent sevadar was not imported"))
                    continue
                decision = _decision_for(context, source_ref)
                try:
                    code = str(values["codes_id"])
                    language_code = bundle.code("Language", code, "language", "code")
                    language_source = source.execute(
                        'SELECT "short_description", "long_description" FROM "configmgmt_codes" WHERE "field_value" = ?',
                        (code,),
                    ).fetchone()
                    language_name = str((language_source[1] or language_source[0]) if language_source else language_code).strip()
                    language_id = str(context.target_id("language", language_code))
                    if session.get(Language, language_id) is None:
                        session.add(Language(id=language_id, code=language_code, name=language_name))
                    link_id = str(context.target_id(_LANGUAGE_TABLE, values["id"]))
                    session.add(SevadarLanguage(id=link_id, sevadar_id=target_sevadar_id, language_id=language_id))
                    _record(context, source_ref, Disposition.TRANSFORMED, target=link_id, archive=_archive_ref(source_ref), reason="reviewed language code mapping")
                    processed += 1
                except (MappingError, TypeError, ValueError) as error:
                    if decision is not None and decision.get("resolution") == DecisionDisposition.ARCHIVE.value:
                        context.add_issue(MigrationIssue("LANGUAGE_MAPPING_INVALID", source_ref, "legacy language requires a reviewed mapping"))
                        _record(context, source_ref, Disposition.ARCHIVED_EXCEPTION, archive=_archive_ref(source_ref), reason="reviewed language archive exception")
                    else:
                        issue_ids.append(_issue(context, "LANGUAGE_MAPPING_INVALID", source_ref, "legacy language requires a reviewed mapping"))
        status = RunStatus.BLOCKED if issue_ids else RunStatus.SUCCEEDED
        return StageResult("sevadars", status, processed, tuple(issue_ids))
    except Exception as error:
        session.rollback()
        return StageResult("sevadars", RunStatus.FAILED, processed, tuple(issue_ids), str(error))


run_sevadars_stage = migrate_sevadars
migrate_sevadar = migrate_sevadars

__all__ = ["migrate_sevadars", "migrate_sevadar", "run_sevadars_stage", "sevadars_decision_issues"]
