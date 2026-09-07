"""Migrate legacy evidence metadata and media references."""
from __future__ import annotations

import mimetypes
import sqlite3
from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from sqlmodel import Session

from app.legacy_migration.context import MigrationContext
from app.legacy_migration.ledger import LedgerEntry, MediaLedgerEntry
from app.legacy_migration.manifest import hash_media_file
from app.legacy_migration.media import MediaCopyError, copy_media_file
from app.legacy_migration.types import Disposition, MigrationIssue, RunStatus, SourceRef, StageResult, issue_id_for
from app.models.file import File
from app.models.family import Family
from app.models.sangat import Sangat
from app.models.sevadar import CertificateType, Sevadar, SevadarCertificate
from app.models.sevadar_document import SevadarDocument, SevadarDocumentType

_CERT_TYPE_TABLE = "sevamgmt_certificate"
_CERT_TABLE = "sevamgmt_sevadar_certificate"
_DOC_TYPE_TABLE = "sevamgmt_sevadardoc"
_DOC_TABLE = "sevamgmt_sevadar_document"


def _rows(source: sqlite3.Connection, table: str, order: str) -> Iterator[sqlite3.Row]:
    cursor = source.execute(f'SELECT * FROM "{table}" ORDER BY {order} ASC')
    while batch := cursor.fetchmany(256):
        yield from batch


def _source_date(value: Any) -> date | None:
    if value is None or not str(value).strip():
        return None
    if isinstance(value, datetime):
        return value.date()
    return date.fromisoformat(str(value)[:10])


def _record(context: MigrationContext, ref: SourceRef, disposition: Disposition, *, target: str | None = None, reason: str = "") -> None:
    if context.ledger is None:
        return
    archive = f"archive:{ref.source_table}:{ref.source_primary_key}" if disposition in {Disposition.REVIEW, Disposition.RETAIN, Disposition.SKIP, Disposition.TRANSFORMED, Disposition.ARCHIVED_EXCEPTION, Disposition.SECURITY_RETIRED} else None
    context.ledger.add_entry(LedgerEntry(ref, disposition, target_ref=target, archive_ref=archive, reason=reason))


def _centre_id(session: Session, sevadar_id: str) -> str:
    sevadar = session.get(Sevadar, sevadar_id)
    if sevadar is None:
        raise ValueError("target sevadar was not imported")
    sangat = session.get(Sangat, sevadar.sangat_id)
    if sangat is None:
        raise ValueError("target sangat was not imported")
    return sangat.centre_id
def _decision(decisions: tuple[Mapping[str, Any], ...], ref: SourceRef) -> Mapping[str, Any] | None:
    issue_id = issue_id_for("EVIDENCE_MEDIA_MISSING", ref.source_table, ref.source_primary_key, ref.source_row_hash)
    return next((item for item in decisions if item.get("issue_id") == issue_id or all(item.get(key) == getattr(ref, key) for key in ("source_table", "source_primary_key", "source_row_hash"))), None)


def _copy_media(context: MigrationContext, ref: SourceRef, value: Any, source_reference: str) -> tuple[str, str, int]:
    if value is None or not str(value).strip():
        raise MediaCopyError("non-null media path is blank")
    if context.source_media_root is None:
        raise MediaCopyError("source media root is not configured")
    path = PurePosixPath(str(value).replace("\\", "/"))
    media = hash_media_file(context.source_media_root, path)
    result = copy_media_file(context.source_media_root, path, context.media_staging_root / "blobs", destination_relative_path=f"{media.sha256[:2]}/{media.sha256}", expected_sha256=media.sha256, expected_size=media.size)
    if context.media_ledger is not None:
        context.media_ledger.add_entry(MediaLedgerEntry("database", source_reference, path.as_posix(), media.sha256, media.size, "MIGRATE"))
    return result.destination.relative_to(context.media_staging_root).as_posix(), media.sha256, media.size


def _file(context: MigrationContext, ref: SourceRef, row: Mapping[str, Any], sevadar_id: str, kind: str, value: Any) -> File:
    key = f"{ref.source_table}:{ref.source_primary_key}:{'document' if kind == 'certificate' else 'document_path'}"
    storage_key, checksum, size = _copy_media(context, ref, value, key)
    filename = Path(str(value)).name
    return File(id=str(context.target_id("file", f"{ref.source_table}:{ref.source_primary_key}")), entity_type="sevadar", entity_id=sevadar_id, document_type=kind, storage_key=f"media/{storage_key}", original_filename=filename[:255], content_type=mimetypes.guess_type(filename)[0] or "application/octet-stream", size_bytes=size, checksum=checksum, created_by=row.get("created_by"), updated_by=row.get("updated_by"))


def _auxiliary_media(context: MigrationContext, source: sqlite3.Connection, issues: list[str], session: Session) -> None:
    for table, column, label, primary_key in (("sangat_person", "phonetree_form", "person_phonetree", "id"), ("sangat_family", "family_phonetree_form", "family_phonetree", "family_id")):
        for row in _rows(source, table, f'"{primary_key}"'):
            value = row[column]
            if value is None or not str(value).strip():
                continue
            source_id = row[primary_key]
            ref = SourceRef.from_row(table, source_id, dict(row))
            source_reference = f"{table}:{source_id}:{column}"
            try:
                destination, checksum, size = _copy_media(context, ref, value, source_reference)
                context.media_references.setdefault(label, []).append({"source_table": table, "source_primary_key": source_id, "relative_path": str(value).replace("\\", "/"), "sha256": checksum, "size": size, "destination": destination})
                if table == "sangat_family":
                    family_id = str(context.target_id(table, source_id))
                    file = File(
                        id=str(context.target_id("file", source_reference)),
                        entity_type="family",
                        entity_id=family_id,
                        document_type="phone_tree",
                        storage_key=f"media/{destination}",
                        original_filename=Path(str(value)).name[:255],
                        content_type=mimetypes.guess_type(str(value))[0] or "application/octet-stream",
                        size_bytes=size,
                        checksum=checksum,
                        created_by=row.get("created_by"),
                        updated_by=row.get("updated_by"),
                    )
                    session.add(file)
                    family = session.get(Family, family_id)
                    if family is not None:
                        family.phone_tree_file_id = file.id
            except (MediaCopyError, OSError, TypeError, ValueError) as error:
                issue = MigrationIssue("AUXILIARY_MEDIA_MISSING", ref, str(error))
                context.add_issue(issue)
                issues.append(issue.issue_id)
                if context.media_ledger is not None:
                    context.media_ledger.add_entry(MediaLedgerEntry("database", source_reference, str(value).replace("\\", "/"), ref.source_row_hash, 0, "REVIEW"))


def evidence_decision_issues(source: sqlite3.Connection, media_root: Path) -> tuple[MigrationIssue, ...]:
    issues: list[MigrationIssue] = []
    for table, column in (
        (_CERT_TABLE, "document"),
        (_DOC_TABLE, "document_path"),
        ("sangat_person", "phonetree_form"),
        ("sangat_family", "family_phonetree_form"),
    ):
        for row in _rows(source, table, '"id"'):
            value = row[column]
            if value is None or not str(value).strip():
                continue
            ref = SourceRef.from_row(table, row["id"], dict(row))
            try:
                hash_media_file(media_root, PurePosixPath(str(value).replace("\\", "/")))
            except Exception:
                issues.append(MigrationIssue("EVIDENCE_MEDIA_MISSING", ref, "evidence media requires an exact reviewed archive decision"))
    return tuple(issues)
def migrate_evidence(context: MigrationContext, source: sqlite3.Connection, decisions: tuple[Mapping[str, Any], ...] = ()) -> StageResult:
    """Import certificate and document rows after people and sevadars."""
    session: Session = context.target_session
    issue_ids: list[str] = []
    processed = 0
    cert_types = {row["id"]: dict(row) for row in _rows(source, _CERT_TYPE_TABLE, '"id"')}
    doc_types = {row["id"]: dict(row) for row in _rows(source, _DOC_TYPE_TABLE, '"id"')}
    cert_targets: dict[tuple[Any, str], CertificateType] = {}
    latest_documents: dict[tuple[str, str], SevadarDocument] = {}
    doc_targets: dict[tuple[Any, str], SevadarDocumentType] = {}
    for values in cert_types.values():
        _record(context, SourceRef.from_row(_CERT_TYPE_TABLE, values["id"], values), Disposition.RETAIN, reason="catalogue metadata retained with evidence")
    for values in doc_types.values():
        _record(context, SourceRef.from_row(_DOC_TYPE_TABLE, values["id"], values), Disposition.RETAIN, reason="catalogue metadata retained with evidence")
    try:
        with session.begin():
            _auxiliary_media(context, source, issue_ids, session)
            for table, kind in ((_CERT_TABLE, "certificate"), (_DOC_TABLE, "document")):
                for row in _rows(source, table, '"id"'):
                    values = dict(row)
                    ref = SourceRef.from_row(table, values["id"], values)
                    relative = values.get("document") if kind == "certificate" else values.get("document_path")
                    target: SevadarCertificate | SevadarDocument | None = None
                    target_id: str | None = None
                    try:
                        sevadar_id = str(context.target_id("sevamgmt_sevadar", values["sevadar_id"]))
                        centre_id = _centre_id(session, sevadar_id)
                        if kind == "certificate":
                            source_type = cert_types[values["cert_name_id"]]
                            key = (values["cert_name_id"], centre_id)
                            target_type = cert_targets.get(key)
                            if target_type is None:
                                target_type = CertificateType(id=str(context.target_id("certificate_type", f"{key[0]}:{key[1]}")), centre_id=centre_id, name=str(source_type.get("name") or "Legacy certificate")[:100], created_by=source_type.get("created_by"), updated_by=source_type.get("updated_by"))
                                session.add(target_type)
                                cert_targets[key] = target_type
                            target_id = str(context.target_id(table, values["id"]))
                            target = SevadarCertificate(id=target_id, sevadar_id=sevadar_id, certificate_type_id=target_type.id, expiry_date=_source_date(values.get("expiry_date")), review_status="NOT_SIGHTED", created_by=values.get("created_by"), updated_by=values.get("updated_by"))
                        else:
                            source_type = doc_types[values["sevadardoc_name_id"]]
                            key = (values["sevadardoc_name_id"], centre_id)
                            target_type = doc_targets.get(key)
                            if target_type is None:
                                target_type = SevadarDocumentType(id=str(context.target_id("sevadar_document_type", f"{key[0]}:{key[1]}")), centre_id=centre_id, name="Legacy document", created_by=source_type.get("created_by"), updated_by=source_type.get("updated_by"))
                                session.add(target_type)
                                doc_targets[key] = target_type
                            target_id = str(context.target_id(table, values["id"]))
                            target = SevadarDocument(id=target_id, sevadar_id=sevadar_id, document_type_id=target_type.id, document_date=None, created_by=values.get("created_by"), updated_by=values.get("updated_by"))
                            previous = latest_documents.get((sevadar_id, target_type.id))
                            if previous is not None:
                                previous.superseded_at = datetime.now(UTC)
                                previous.superseded_by_id = target_id
                            latest_documents[(sevadar_id, target_type.id)] = target
                        session.flush()
                        file = _file(context, ref, values, sevadar_id, kind, relative) if relative is not None else None
                        if file is not None:
                            session.add(file)
                            target.file_id = file.id
                        session.add(target)
                        _record(context, ref, Disposition.TRANSFORMED, target=target_id)
                        processed += 1
                    except (KeyError, MediaCopyError, OSError, TypeError, ValueError) as error:
                        approved = _decision(decisions, ref)
                        is_approved = approved is not None and approved.get("resolution") == "ARCHIVE"
                        if relative is not None and context.media_ledger is not None:
                            key = f"{table}:{values['id']}:{'document' if kind == 'certificate' else 'document_path'}"
                            context.media_ledger.add_entry(MediaLedgerEntry("database", key, str(relative).replace("\\", "/"), ref.source_row_hash, 0, "MISSING_APPROVED" if is_approved else "REVIEW"))
                            if target is not None and target_id is not None:
                                session.add(target)
                            _record(context, ref, Disposition.RETAIN, reason="missing evidence approved")
                            continue
                        issue = MigrationIssue(f"{kind.upper()}_MIGRATION_INVALID", ref, str(error))
                        context.add_issue(issue)
                        issue_ids.append(issue.issue_id)
                        _record(context, ref, Disposition.QUARANTINED, reason=str(error))
        return StageResult("evidence", RunStatus.BLOCKED if issue_ids else RunStatus.SUCCEEDED, processed, tuple(issue_ids))
    except Exception as error:
        session.rollback()
        return StageResult("evidence", RunStatus.FAILED, processed, tuple(issue_ids), str(error))


run_evidence_stage = migrate_evidence
__all__ = ["evidence_decision_issues", "migrate_evidence", "run_evidence_stage"]
