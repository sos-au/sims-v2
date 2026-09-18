"""Sevadar, QR credential, identifier and profile relationship migration."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from sqlmodel import Session, select

from app.legacy_migration.context import MigrationContext
from app.legacy_migration.ledger import LedgerEntry, MediaLedgerEntry
from app.legacy_migration.manifest import hash_media_file
from app.legacy_migration.mappings import MappingBundle, MappingError
from app.legacy_migration.media import (
    MediaCopyError,
    canonical_media_ledger_path,
    normalise_media_file,
    safe_media_path,
    validate_media_content,
    write_media_bytes,
)
from app.legacy_migration.source import SourceError
from app.legacy_migration.types import (
    DecisionDisposition,
    Disposition,
    MigrationIssue,
    RunStatus,
    SourceRef,
    StageResult,
    issue_id_for,
)
from app.models.file import File
from app.models.identifier_alias import ExternalIdentifierAlias, IdentifierType
from app.models.qr_credential import QrCredential, QrCredentialKind, QrCredentialStatus
from app.models.sangat import Sangat
from app.models.sevadar import (
    EmergencyContact,
    Language,
    Sevadar,
    SevadarLanguage,
)
from app.services.headshots import HEADSHOT_VARIANTS, headshot_variant_bytes
from app.services.identifiers import format_simsv1_card_id
from app.services.qr_credentials import digest_token

_SEVADAR_TABLE = "sevamgmt_sevadar"
_LANGUAGE_TABLE = "sevamgmt_sevadar_languages"
_ALIAS_NAMESPACE = "simsv1"
_PROFILE_PHOTO_ARCHIVE_RATIONALE = (
    "approved omission of unavailable or content-mismatched legacy sevadar "
    "profile photo; sevadar metadata retained without a file reference"
)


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
    if record and context.ledger is not None:
        already_recorded = next(
            context.ledger.iter_records(
                source_table=source_ref.source_table,
                source_primary_key=source_ref.source_primary_key,
            ),
            None,
        )
        if already_recorded is None:
            _record(context, source_ref, Disposition.QUARANTINED, reason=summary)
    return issue.issue_id


def _archive_ref(source_ref: SourceRef) -> str:
    return f"archive:{source_ref.source_table}:{source_ref.source_primary_key}"


def _mapped_fields(bundle: MappingBundle, row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        mapping.target_column: row[column]
        for column, mapping in bundle.fields[_SEVADAR_TABLE].items()
        if mapping.action == "migrate" and mapping.target_column is not None
    }


def _reviewed_field(
    bundle: MappingBundle, column: str, target_table: str, target_column: str
) -> Any:
    mapping = bundle.fields[_SEVADAR_TABLE][column]
    if (
        mapping.action != "transform"
        or mapping.target_table != target_table
        or mapping.target_column != target_column
    ):
        raise MappingError(
            f"legacy field {column} has no reviewed {target_table}.{target_column} mapping"
        )
    return mapping


def _card_identifier(database_centre_state: str, source_id: Any) -> str:
    if isinstance(source_id, bool) or not isinstance(source_id, int) or source_id < 0:
        raise MappingError("legacy sevadar ID must be a non-negative integer")
    identifier = format_simsv1_card_id(database_centre_state, source_id)
    if identifier is None:
        raise MappingError("database centre state is required for sevadar card IDs")
    return identifier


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


def _reviewed_datetime(bundle: MappingBundle, column: str, value: Any) -> datetime:
    _reviewed_field(
        bundle, column, "sevadar", "created_at" if column == "created_dttm" else "updated_at"
    )
    return _source_datetime(value)


def _token(row: Mapping[str, Any]) -> str | None:
    value = row.get("qr_code")
    if value is None:
        return None
    if not isinstance(value, str):
        raise MappingError("legacy QR token is not text")
    return value if value.strip() else None


def _record_photo_failure(
    context: MigrationContext,
    source_ref: SourceRef,
    value: Any,
    *,
    disposition: str = "REVIEW",
    ledger_sha256: str | None = None,
    ledger_size: int | None = None,
) -> None:
    media_ledger = getattr(context, "media_ledger", None)
    ledger_path = canonical_media_ledger_path(value)
    if media_ledger is None or ledger_path is None:
        return
    source_reference = f"{source_ref.source_table}:{source_ref.source_primary_key}:image"
    if any(entry.source_reference == source_reference for entry in media_ledger.entries):
        return
    media_hash = ledger_sha256 or source_ref.source_row_hash
    size = ledger_size if ledger_size is not None else 0
    root = getattr(context, "source_media_root", None)
    if ledger_sha256 is None and isinstance(value, str) and root is not None:
        try:
            media = hash_media_file(root, safe_media_path(value.strip()))
        except MediaCopyError, SourceError:
            pass
        else:
            media_hash = media.sha256
            size = media.size
    media_ledger.add_entry(
        MediaLedgerEntry(
            "database",
            source_reference,
            ledger_path,
            media_hash,
            size,
            disposition,
        )
    )


def _record_photo_reference(
    context: MigrationContext,
    source_ref: SourceRef,
    value: Any,
    media_hash: str,
    size: int,
    *,
    disposition: str,
    missing: bool,
    reason: str | None = None,
    stored_sha256: str | None = None,
    stored_size: int | None = None,
    stored_variants: list[dict[str, object]] | None = None,
) -> None:
    reference: dict[str, object] = {
        "source_table": source_ref.source_table,
        "source_primary_key": source_ref.source_primary_key,
        "source_row_hash": source_ref.source_row_hash,
        "relative_path": canonical_media_ledger_path(value) or "__unsafe__",
        "sha256": media_hash,
        "size": size,
        "disposition": disposition,
        "missing": missing,
    }
    if stored_sha256 is not None and stored_size is not None:
        reference.update(
            {
                "stored_sha256": stored_sha256,
                "stored_size": stored_size,
                "transformed": True,
                "stored_variants": stored_variants or [],
            }
        )
    if reason is not None:
        reference["reason"] = reason
    context.media_references.setdefault("sevadar_photo", []).append(reference)


def _photo_issue(
    context: MigrationContext,
    source_ref: SourceRef,
    value: Any,
    media_hash: str,
    size: int,
    *,
    issue_kind: str,
    missing: bool,
    record_ledger: bool,
    ledger_sha256: str | None = None,
    ledger_size: int | None = None,
) -> str | None:
    approved = _approved_photo_decision(context, source_ref, issue_kind)
    disposition = "MISSING_APPROVED" if approved else "REVIEW"
    if record_ledger:
        _record_photo_failure(
            context,
            source_ref,
            value,
            disposition=disposition,
            ledger_sha256=ledger_sha256,
            ledger_size=ledger_size,
        )
        _record_photo_reference(
            context,
            source_ref,
            value,
            media_hash,
            size,
            disposition=disposition,
            missing=missing,
            reason=_PROFILE_PHOTO_ARCHIVE_RATIONALE if approved else None,
        )
    return None if approved else "PHOTO_MEDIA_MISSING" if missing else "PHOTO_MEDIA_REVIEW"


def _write_photo_files(
    context: MigrationContext,
    source_ref: SourceRef,
    relative: PurePosixPath,
    normalised_data: bytes,
    session: Session,
) -> tuple[File, list[File], list[dict[str, object]]]:
    staging_root = context.media_staging_root
    blobs_root = staging_root / "blobs"
    written: list[Path] = []
    try:
        master_hash = hashlib.sha256(normalised_data).hexdigest()
        master_result = write_media_bytes(
            normalised_data,
            blobs_root,
            f"{master_hash[:2]}/{master_hash}",
            expected_sha256=master_hash,
            expected_size=len(normalised_data),
        )
        if not master_result.reused:
            written.append(master_result.destination)
        variant_rows: list[File] = []
        variant_metadata: list[dict[str, object]] = [
            {"variant": "master", "sha256": master_hash, "size": len(normalised_data)}
        ]
        for variant, size in HEADSHOT_VARIANTS.items():
            data = headshot_variant_bytes(normalised_data, variant)
            checksum = hashlib.sha256(data).hexdigest()
            result = write_media_bytes(
                data,
                blobs_root,
                f"{checksum[:2]}/{checksum}",
                expected_sha256=checksum,
                expected_size=len(data),
            )
            if not result.reused and result.destination not in written:
                written.append(result.destination)
            variant_metadata.append({"variant": variant, "sha256": checksum, "size": len(data)})
            variant_rows.append(
                File(
                    id=str(
                        context.target_id(
                            "file",
                            f"{source_ref.source_primary_key}:{variant}",
                        )
                    ),
                    entity_type="sevadar",
                    entity_id=str(context.target_id(_SEVADAR_TABLE, source_ref.source_primary_key)),
                    document_type=f"profile_photo_{variant}",
                    storage_key=result.destination.relative_to(staging_root).as_posix(),
                    original_filename=None,
                    content_type="image/jpeg",
                    size_bytes=len(data),
                    checksum=checksum,
                    created_by=None,
                    updated_by=None,
                    variant=variant,
                    source_file_id=str(context.target_id("file", source_ref.source_primary_key)),
                    image_width=size[0],
                    image_height=size[1],
                )
            )
    except Exception:
        for path in written:
            path.unlink(missing_ok=True)
        raise
    master = File(
        id=str(context.target_id("file", source_ref.source_primary_key)),
        entity_type="sevadar",
        entity_id=str(context.target_id(_SEVADAR_TABLE, source_ref.source_primary_key)),
        document_type="profile_photo",
        storage_key=master_result.destination.relative_to(staging_root).as_posix(),
        original_filename=relative.name[:255],
        content_type="image/jpeg",
        size_bytes=len(normalised_data),
        checksum=master_hash,
        created_by=None,
        updated_by=None,
        variant="master",
        image_width=HEADSHOT_VARIANTS["card_print"][0],
        image_height=HEADSHOT_VARIANTS["card_print"][1],
    )
    session.add(master)
    for row in variant_rows:
        session.add(row)
    return master, variant_rows, variant_metadata


def _photo_reference(
    context: MigrationContext,
    source_ref: SourceRef,
    value: Any,
    session: Session | None,
    *,
    record_ledger: bool = True,
) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        if record_ledger:
            _record_photo_failure(context, source_ref, value)
        return "PHOTO_MEDIA_MISSING"
    try:
        relative = safe_media_path(str(value).strip())
    except MediaCopyError:
        approved = _approved_photo_decision(context, source_ref, "PHOTO_MEDIA_INVALID")
        if not approved:
            raise
        return _photo_issue(
            context,
            source_ref,
            value,
            source_ref.source_row_hash,
            0,
            issue_kind="PHOTO_MEDIA_INVALID",
            missing=True,
            record_ledger=record_ledger,
        )
    root = getattr(context, "source_media_root", None)
    if root is None:
        return _photo_issue(
            context,
            source_ref,
            value,
            source_ref.source_row_hash,
            0,
            issue_kind="PHOTO_MEDIA_MISSING",
            missing=True,
            record_ledger=record_ledger,
        )
    try:
        media = hash_media_file(root, relative)
    except SourceError:
        return _photo_issue(
            context,
            source_ref,
            value,
            source_ref.source_row_hash,
            0,
            issue_kind="PHOTO_MEDIA_MISSING",
            missing=True,
            record_ledger=record_ledger,
        )
    media_hash = media.sha256
    size = media.size
    try:
        validate_media_content(root, relative)
        normalised = normalise_media_file(root, relative)
    except MediaCopyError:
        return _photo_issue(
            context,
            source_ref,
            value,
            media_hash,
            size,
            issue_kind="PHOTO_MEDIA_INVALID",
            missing=False,
            record_ledger=record_ledger,
        )
    stored_variants: list[dict[str, object]] = []
    master: File | None = None
    if session is not None:
        try:
            master, _, stored_variants = _write_photo_files(
                context,
                source_ref,
                relative,
                normalised.data,
                session,
            )
        except MediaCopyError:
            return _photo_issue(
                context,
                source_ref,
                value,
                media_hash,
                size,
                issue_kind="PHOTO_MEDIA_INVALID",
                missing=False,
                record_ledger=record_ledger,
                ledger_sha256=normalised.sha256,
                ledger_size=normalised.size,
            )
        sevadar = session.get(
            Sevadar,
            str(context.target_id(_SEVADAR_TABLE, source_ref.source_primary_key)),
        )
        if sevadar is not None and master is not None:
            sevadar.photo_file_id = master.id
    if record_ledger:
        _record_photo_failure(
            context,
            source_ref,
            value,
            disposition="MIGRATE",
            ledger_sha256=normalised.sha256,
            ledger_size=normalised.size,
        )
        _record_photo_reference(
            context,
            source_ref,
            value,
            media_hash,
            size,
            disposition="MIGRATE",
            missing=False,
            stored_sha256=normalised.sha256,
            stored_size=normalised.size,
            stored_variants=stored_variants,
        )
    return None


def _relationship(bundle: MappingBundle, value: Any) -> str | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str) or not value:
        raise MappingError("legacy contact relationship ID must be an exact text value")
    return bundle.code(
        "ContactRelationship",
        value,
        "emergency_contact",
        "relationship",
    )


def _incomplete_contact_note(row: Mapping[str, Any]) -> str | None:
    details: list[str] = []
    for slot, name_column, phone_column, relationship in (
        (
            "emergency",
            "emergency_contact_name",
            "emergency_contact_phone",
            row.get("contact_relationship_id"),
        ),
        ("parent_1", "parent_1_name", "parent_1_number", None),
        ("parent_2", "parent_2_name", "parent_2_number", None),
    ):
        name = row.get(name_column)
        phone = row.get(phone_column)
        phone_value = str(phone).strip() if phone is not None and str(phone).strip() else None
        relationship_value = (
            str(relationship).strip()
            if relationship is not None and str(relationship).strip()
            else None
        )
        if (name is None or not str(name).strip()) and (phone_value or relationship_value):
            details.append(
                f"{slot}: phone={phone_value or '<empty>'}, "
                f"relationship={relationship_value or '<empty>'}"
            )
    if not details:
        return None
    return "Legacy contact fields without a name retained in sevadar notes: " + "; ".join(details)


def _contacts(
    context: MigrationContext,
    bundle: MappingBundle,
    row: Mapping[str, Any],
    sevadar_id: str,
) -> list[EmergencyContact]:
    contacts: list[EmergencyContact] = []
    slots = (
        (
            "emergency",
            "emergency_contact_name",
            "emergency_contact_phone",
            row.get("contact_relationship_id"),
            True,
        ),
        ("parent_1", "parent_1_name", "parent_1_number", "PARENT", False),
        ("parent_2", "parent_2_name", "parent_2_number", "PARENT", False),
    )
    for slot, name_column, phone_column, relationship, primary in slots:
        name = row.get(name_column)
        if name is None or not str(name).strip():
            phone_present = row.get(phone_column) is not None and bool(
                str(row.get(phone_column)).strip()
            )
            relationship_present = (
                slot == "emergency" and relationship is not None and bool(str(relationship).strip())
            )
            if phone_present or relationship_present:
                continue
            continue
        _reviewed_field(bundle, name_column, "emergency_contact", "name")
        _reviewed_field(bundle, phone_column, "emergency_contact", "phone")
        if slot == "emergency":
            _reviewed_field(bundle, "contact_relationship_id", "emergency_contact", "relationship")
        try:
            relationship_value = _relationship(bundle, relationship)
        except MappingError:
            relationship_value = None
        contact_id = str(context.target_id("emergency_contact", f"{row['id']}:{slot}"))
        contacts.append(
            EmergencyContact(
                id=contact_id,
                sevadar_id=sevadar_id,
                name=str(name).strip(),
                phone=str(row.get(phone_column)).strip()
                if row.get(phone_column) is not None and str(row.get(phone_column)).strip()
                else None,
                relationship=relationship_value,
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
    database_centre_state: str,
) -> tuple[dict[Any, tuple[str, ...]], dict[Any, SourceRef]]:
    issues: dict[Any, list[str]] = {}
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
            _language_values(values.get("other_languages"))
        except MappingError as error:
            decision = _decision_for(context, source_ref)
            if (
                decision is not None
                and decision.get("resolution") == DecisionDisposition.ARCHIVE.value
            ):
                pass
            else:
                mark(source_id, f"LANGUAGE_MAPPING_INVALID::{error}")
        try:
            _photo_reference(context, source_ref, values.get("image"), None, record_ledger=False)
            card_id = _card_identifier(database_centre_state, source_id)
            previous = card_ids.setdefault(card_id, source_id)
            if previous != source_id:
                mark(source_id, "legacy displayed identifier collides")
                mark(previous, "legacy displayed identifier collides")
            if (
                session.exec(select(Sevadar).where(Sevadar.simsv1_card_id == card_id)).first()
                is not None
            ):
                mark(source_id, "legacy displayed identifier already exists")
            token = _token(values)
            if token is not None:
                digest = digest_token(token)
                previous = digests.setdefault(digest, source_id)
                if previous != source_id:
                    mark(source_id, "global QR digest collides")
                    mark(previous, "global QR digest collides")
                if (
                    session.exec(
                        select(QrCredential).where(QrCredential.token_digest == digest)
                    ).first()
                    is not None
                ):
                    mark(source_id, "global QR digest already exists")
            person_id = values.get("person_id")
            if person_id is None:
                mark(source_id, "source person ID is missing")
            else:
                sangat = session.get(Sangat, str(context.target_id("sangat_person", person_id)))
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
                    if (
                        session.exec(
                            select(ExternalIdentifierAlias).where(
                                ExternalIdentifierAlias.active_key == active_key
                            )
                        ).first()
                        is not None
                    ):
                        mark(source_id, "legacy identifier alias already exists")
        except (MappingError, TypeError, ValueError) as error:
            mark(source_id, str(error))

    refs: dict[Any, SourceRef] = {}
    if issues:
        for row in _rows(source, _SEVADAR_TABLE, '"id"'):
            source_id = row["id"]
            if source_id in issues:
                refs[source_id] = SourceRef.from_row(_SEVADAR_TABLE, source_id, dict(row))
    return {key: tuple(value) for key, value in issues.items()}, refs


_MAX_LANGUAGE_INPUT_LENGTH = 4096
_MAX_LANGUAGE_VALUES = 64
_LANGUAGE_SEPARATOR = re.compile(r"\s*(?:[,;/&]|\band\b)\s*", re.IGNORECASE)


def _language_values(value: Any) -> tuple[str, ...]:
    if value is None or not str(value).strip():
        return ()
    raw = str(value).strip()
    if len(raw) > _MAX_LANGUAGE_INPUT_LENGTH:
        raise MappingError("legacy language input exceeds the maximum length")
    try:
        decoded = json.loads(raw)
    except json.JSONDecodeError:
        decoded = None
    if isinstance(decoded, list):
        values = decoded
    else:
        values = (raw,)
    expanded: list[str] = []
    for item in values:
        expanded.extend(
            part.strip() for part in _LANGUAGE_SEPARATOR.split(str(item)) if part.strip()
        )
        if len(expanded) > _MAX_LANGUAGE_VALUES:
            raise MappingError("legacy language input has too many values")
    return tuple(expanded)


def _has_unmapped_languages(bundle: MappingBundle, value: Any) -> bool:
    for language in _language_values(value):
        try:
            bundle.code("Language", language.upper(), "language", "code")
        except MappingError:
            return True
    return False


def _decision_for(
    context: MigrationContext,
    source_ref: SourceRef,
    issue_kind: str = "LANGUAGE_MAPPING_INVALID",
) -> Mapping[str, Any] | None:
    issue_id = issue_id_for(
        issue_kind,
        source_ref.source_table,
        source_ref.source_primary_key,
        source_ref.source_row_hash,
    )
    for item in context.decisions:
        if item.get("issue_id") == issue_id:
            return item
    return None


def _approved_photo_decision(
    context: MigrationContext,
    source_ref: SourceRef,
    issue_kind: str,
) -> bool:
    issue_id = issue_id_for(
        issue_kind,
        source_ref.source_table,
        source_ref.source_primary_key,
        source_ref.source_row_hash,
    )
    return any(
        item.get("issue_id") == issue_id
        and item.get("resolution") == DecisionDisposition.ARCHIVE.value
        for item in context.decisions
    )


def _profile_photo_issue(
    media_root: Path,
    value: Any,
) -> tuple[str, str] | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str):
        return (
            "PHOTO_MEDIA_INVALID",
            "legacy sevadar profile photo path is not text",
        )
    try:
        relative = safe_media_path(value.strip())
        hash_media_file(media_root, relative)
        validate_media_content(media_root, relative)
        normalise_media_file(media_root, relative)
    except SourceError as error:
        return "PHOTO_MEDIA_MISSING", str(error)
    except MediaCopyError as error:
        return "PHOTO_MEDIA_INVALID", str(error)
    return None


def _language_name(source: sqlite3.Connection, source_value: str, language_code: str) -> str:
    row = source.execute(
        'SELECT "short_description", "long_description" '
        'FROM "configmgmt_codes" WHERE "field_value" = ?',
        (source_value,),
    ).fetchone()
    return str((row[1] or row[0]) if row else language_code).strip()


def _add_language_link(
    context: MigrationContext,
    source: sqlite3.Connection,
    session: Session,
    sevadar_id: str,
    source_id: Any,
    source_value: str,
    language_code: str,
    *,
    source_ref: SourceRef | None = None,
) -> None:
    language_id = str(context.target_id("language", language_code))
    if session.get(Language, language_id) is None:
        session.add(
            Language(
                id=language_id,
                code=language_code,
                name=_language_name(source, source_value, language_code),
            )
        )
    existing = session.exec(
        select(SevadarLanguage).where(
            SevadarLanguage.sevadar_id == sevadar_id,
            SevadarLanguage.language_id == language_id,
        )
    ).first()
    if existing is not None:
        if source_ref is not None:
            _record(
                context,
                source_ref,
                Disposition.TRANSFORMED,
                target=existing.id,
                archive=_archive_ref(source_ref),
                reason="duplicate language link deduplicated",
            )
        return
    link_id = str(context.target_id(_LANGUAGE_TABLE, source_id))
    session.add(SevadarLanguage(id=link_id, sevadar_id=sevadar_id, language_id=language_id))
    if source_ref is not None:
        _record(
            context,
            source_ref,
            Disposition.TRANSFORMED,
            target=link_id,
            archive=_archive_ref(source_ref),
            reason="reviewed language code mapping",
        )


def sevadars_decision_issues(
    source: sqlite3.Connection,
    bundle: MappingBundle | None = None,
    media_root: Path | None = None,
) -> tuple[MigrationIssue, ...]:
    """Return stable issues for language and profile photo exceptions."""
    mapping = bundle or MappingBundle.load(source_connection=source)
    issues: list[MigrationIssue] = []
    scanned_rows = 0
    for row in _rows(source, _SEVADAR_TABLE, '"id"'):
        values = dict(row)
        scanned_rows += 1
        if scanned_rows > _MAX_PREFLIGHT_ROWS:
            raise MappingError("sevadar decision issue row limit exceeded")
        source_ref = SourceRef.from_row(_SEVADAR_TABLE, values["id"], values)
        try:
            unmapped = _has_unmapped_languages(mapping, values.get("other_languages"))
        except MappingError:
            issues.append(
                MigrationIssue(
                    "LANGUAGE_MAPPING_INVALID",
                    source_ref,
                    "legacy free-text language exceeds migration input limits",
                )
            )
        else:
            if unmapped:
                issues.append(
                    MigrationIssue(
                        "LANGUAGE_MAPPING_INVALID",
                        source_ref,
                        "legacy free-text language requires a reviewed mapping",
                    )
                )
        if media_root is not None:
            photo_issue = _profile_photo_issue(media_root, values.get("image"))
            if photo_issue is not None:
                kind, summary = photo_issue
                issues.append(MigrationIssue(kind, source_ref, summary))
    for row in _rows(source, _LANGUAGE_TABLE, '"sevadar_id", "codes_id", "id"'):
        values = dict(row)
        scanned_rows += 1
        if scanned_rows > _MAX_PREFLIGHT_ROWS:
            raise MappingError("sevadar decision issue row limit exceeded")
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
    *,
    database_centre_state: str,
) -> StageResult:
    """Import sevadars after people, with collision-safe credential preflight."""
    if decisions:
        context.decisions = tuple(decisions)
    session: Session = context.target_session
    issue_ids: list[str] = []
    preflight: dict[Any, tuple[str, ...]]
    processed = 0
    imported: set[Any] = set()
    try:
        bundle = context.mapping_bundle or MappingBundle.load(source_connection=source)
        preflight, refs = _preflight(context, source, session, database_centre_state)
        session.rollback()
        if preflight:
            with session.begin():
                for source_id, source_ref in refs.items():
                    if source_id not in preflight:
                        continue
                    reasons = preflight[source_id]
                    language_reason = next(
                        (item for item in reasons if item.startswith("LANGUAGE_MAPPING_INVALID::")),
                        None,
                    )
                    kind = "LANGUAGE_MAPPING_INVALID" if language_reason else "SEVADAR_PREFLIGHT"
                    reason = "; ".join(
                        item.split("::", 1)[1]
                        if item.startswith("LANGUAGE_MAPPING_INVALID::")
                        else item
                        for item in reasons
                    )
                    issue_ids.append(_issue(context, kind, source_ref, reason))

                for row in _rows(source, _LANGUAGE_TABLE, '"sevadar_id", "codes_id", "id"'):
                    if row["sevadar_id"] not in preflight:
                        continue
                    ref = SourceRef.from_row(_LANGUAGE_TABLE, row["id"], dict(row))
                    _record(
                        context,
                        ref,
                        Disposition.QUARANTINED,
                        reason="parent sevadar preflight failed",
                    )

        with session.begin():
            for row in _rows(source, _SEVADAR_TABLE, '"id"'):
                values = dict(row)
                source_id = values["id"]
                source_ref = SourceRef.from_row(_SEVADAR_TABLE, source_id, values)
                if source_id in preflight:
                    try:
                        _photo_reference(context, source_ref, values.get("image"), None)
                    except MappingError, MediaCopyError, SourceError:
                        _record_photo_failure(context, source_ref, values.get("image"))
                    continue
                target_id = str(context.target_id(_SEVADAR_TABLE, source_id))
                sevadar: Sevadar | None = None
                row_migrated = False
                try:
                    person_id = values.get("person_id")
                    _reviewed_field(bundle, "person_id", "sevadar", "sangat_id")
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
                            "simsv1_card_id": _card_identifier(database_centre_state, source_id),
                            "status": bundle.code(
                                "Status",
                                str(values["status_id"]),
                                "sevadar",
                                "status",
                            ),
                        }
                    )
                    contact_note = _incomplete_contact_note(values)
                    if contact_note:
                        existing_comments = str(mapped.get("general_comments") or "").strip()
                        mapped["general_comments"] = (
                            f"{existing_comments}\n{contact_note}"
                            if existing_comments
                            else contact_note
                        )
                    contacts = _contacts(context, bundle, values, target_id)
                    created_at = _reviewed_datetime(bundle, "created_dttm", values["created_dttm"])
                    updated_at = (
                        _reviewed_datetime(bundle, "updated_dttm", values["updated_dttm"])
                        if values.get("updated_dttm") is not None
                        else created_at
                    )
                    sevadar = Sevadar(**mapped, created_at=created_at, updated_at=updated_at)
                    session.add(sevadar)
                    session.flush()
                    try:
                        _photo_reference(context, source_ref, values.get("image"), session)
                    except MediaCopyError, SourceError:
                        _record_photo_failure(context, source_ref, values.get("image"))
                        raise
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
                        provenance={
                            "source_table": _SEVADAR_TABLE,
                            "source_row_hash": source_ref.source_row_hash,
                        },
                        active_key=_alias_active_key(
                            context.source_system,
                            _ALIAS_NAMESPACE,
                            "sevadar",
                            alias_external_id,
                            sangat.centre_id,
                        ),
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
                except (MappingError, TypeError, ValueError) as error:
                    if sevadar is not None:
                        session.delete(sevadar)
                    issue_ids.append(
                        _issue(context, "SEVADAR_MAPPING_INVALID", source_ref, str(error))
                    )
                if not row_migrated:
                    continue
                unknown_language = False
                mapped_languages: set[str] = set()
                try:
                    language_values = _language_values(values.get("other_languages"))
                except MappingError as error:
                    decision = _decision_for(context, source_ref)
                    if (
                        decision is not None
                        and decision.get("resolution") == DecisionDisposition.ARCHIVE.value
                    ):
                        context.add_issue(
                            MigrationIssue(
                                "LANGUAGE_MAPPING_INVALID",
                                source_ref,
                                "legacy free-text language archived by reviewed decision",
                            )
                        )
                        language_values = ()
                    else:
                        issue_ids.append(
                            _issue(
                                context,
                                "LANGUAGE_MAPPING_INVALID",
                                source_ref,
                                str(error),
                                record=False,
                            )
                        )
                        language_values = ()
                if language_values:
                    _reviewed_field(bundle, "other_languages", "sevadar_language", "language_id")
                for language in language_values:
                    try:
                        language_code = bundle.code(
                            "Language", language.upper(), "language", "code"
                        )
                        if language_code in mapped_languages:
                            continue
                        _add_language_link(
                            context,
                            source,
                            session,
                            target_id,
                            f"{source_id}:other_language:{language_code}",
                            language.upper(),
                            language_code,
                        )
                        mapped_languages.add(language_code)
                    except MappingError, TypeError, ValueError:
                        unknown_language = True
                if unknown_language:
                    decision = _decision_for(context, source_ref)
                    if (
                        decision is not None
                        and decision.get("resolution") == DecisionDisposition.ARCHIVE.value
                    ):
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
                    issue_ids.append(
                        _issue(
                            context,
                            "SEVADAR_LANGUAGE_DEPENDENCY",
                            source_ref,
                            "parent sevadar was not imported",
                        )
                    )
                    continue
                decision = _decision_for(context, source_ref)
                try:
                    code = str(values["codes_id"])
                    language_code = bundle.code("Language", code, "language", "code")
                    _add_language_link(
                        context,
                        source,
                        session,
                        target_sevadar_id,
                        values["id"],
                        code,
                        language_code,
                        source_ref=source_ref,
                    )
                except (MappingError, TypeError, ValueError) as error:
                    if (
                        decision is not None
                        and decision.get("resolution") == DecisionDisposition.ARCHIVE.value
                    ):
                        context.add_issue(
                            MigrationIssue(
                                "LANGUAGE_MAPPING_INVALID",
                                source_ref,
                                "legacy language requires a reviewed mapping",
                            )
                        )
                        _record(
                            context,
                            source_ref,
                            Disposition.ARCHIVED_EXCEPTION,
                            archive=_archive_ref(source_ref),
                            reason="reviewed language archive exception",
                        )
                    else:
                        issue_ids.append(
                            _issue(context, "LANGUAGE_MAPPING_INVALID", source_ref, str(error))
                        )
        status = RunStatus.BLOCKED if issue_ids else RunStatus.SUCCEEDED
        return StageResult("sevadars", status, processed, tuple(issue_ids))
    except Exception as error:
        session.rollback()
        return StageResult("sevadars", RunStatus.FAILED, processed, tuple(issue_ids), str(error))


run_sevadars_stage = migrate_sevadars
migrate_sevadar = migrate_sevadars

__all__ = ["migrate_sevadars", "migrate_sevadar", "run_sevadars_stage", "sevadars_decision_issues"]
