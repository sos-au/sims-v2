"""Migrate legacy certificate and document evidence into target records."""
from __future__ import annotations

import mimetypes
import sqlite3
from collections.abc import Iterator, Mapping
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from sqlmodel import Session

from app.legacy_migration.context import MigrationContext
from app.legacy_migration.media import MediaCopyError, copy_media_file
from app.legacy_migration.types import Disposition, MigrationIssue, RunStatus, SourceRef, StageResult
from app.legacy_migration.ledger import LedgerEntry, MediaLedgerEntry
from app.models.file import File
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


def _date(value: Any) -> date | None:
    if value is None or not str(value).strip():
        return None
    if isinstance(value, datetime):
        return value.date()
    return date.fromisoformat(str(value)[:10])


def _record(context: MigrationContext, ref: SourceRef, disposition: Disposition, *, target: str | None = None, reason: str = "") -> None:
    if context.ledger is None:
        return
    archive = (
        f"archive:{ref.source_table}:{ref.source_primary_key}"
        if disposition is Disposition.TRANSFORMED
        else None
    )
    context.ledger.add_entry(
        LedgerEntry(ref, disposition, target_ref=target, archive_ref=archive, reason=reason)
    )


def _centre_id(session: Session, sevadar_id: str) -> str:
    sevadar = session.get(Sevadar, sevadar_id)
    if sevadar is None:
        raise ValueError("target sevadar was not imported")
    sangat = session.get(Sangat, sevadar.sangat_id)
    if sangat is None:
        raise ValueError("target sangat was not imported")
    return sangat.centre_id
def _copy_file(context: MigrationContext, source_ref: SourceRef, relative: Any) -> tuple[str, str, int] | None:
    if relative is None or not str(relative).strip():
        return None
    path = PurePosixPath(str(relative).replace("\\", "/"))
    source_reference = f"{source_ref.source_table}:{source_ref.source_primary_key}:"
    source_reference += "document" if source_ref.source_table == _CERT_TABLE else "document_path"
    try:
        media = hash_media_file(Path(context.source_media_root), path)
    except Exception as error:
        raise MediaCopyError(f"cannot read evidence media: {error}") from error
    if context.media_ledger is not None:
        context.media_ledger.add_entry(
            MediaLedgerEntry("database", source_reference, path.as_posix(), media.sha256, media.size, "REVIEW")
        )
    destination = Path(context.media_staging_root) / "blobs"
    result = copy_media_file(
        Path(context.source_media_root),
        path,
        destination,
        destination_relative_path=f"{media.sha256[:2]}/{media.sha256}",
        expected_sha256=media.sha256,
        expected_size=media.size,
    )
    return result.destination.relative_to(Path(context.media_staging_root)).as_posix(), result.sha256, result.size


def _file(context: MigrationContext, source_ref: SourceRef, row: Mapping[str, Any], *, entity_type: str, entity_id: str, document_type: str, relative: Any) -> File | None:
    copied = _copy_file(context, source_ref, relative)
    if copied is None:
        return None
    storage_key, checksum, size = copied
    return File(
        id=str(context.target_id("file", f"{source_ref.source_table}:{source_ref.source_primary_key}")),
        entity_type=entity_type,
        entity_id=entity_id,
        document_type=document_type,
        storage_key=storage_key,
        original_filename=Path(str(relative)).name[:255],
        content_type=mimetypes.guess_type(str(relative))[0] or "application/octet-stream",
        size_bytes=size,
        checksum=checksum,
        created_by=row.get("created_by"),
        updated_by=row.get("updated_by"),
    )


def migrate_evidence(context: MigrationContext, source: sqlite3.Connection, decisions: tuple[Mapping[str, Any], ...] = ()) -> StageResult:
    """Import evidence metadata and copy referenced scans into run-owned blobs."""
    del decisions
    session: Session = context.target_session
    issue_ids: list[str] = []
    processed = 0
    cert_types = {row["id"]: dict(row) for row in _rows(source, _CERT_TYPE_TABLE, '"id"')}
    doc_types = {row["id"]: dict(row) for row in _rows(source, _DOC_TYPE_TABLE, '"id"')}
    target_cert_types: dict[tuple[Any, str], CertificateType] = {}
    target_doc_types: dict[tuple[Any, str], SevadarDocumentType] = {}
    for values in cert_types.values():
        _record(
            context,
            SourceRef.from_row(_CERT_TYPE_TABLE, values["id"], values),
            Disposition.TRANSFORMED,
            target=f"catalog:{_CERT_TYPE_TABLE}:{values['id']}",
            reason="catalog type projected with evidence",
        )
    for values in doc_types.values():
        _record(
            context,
            SourceRef.from_row(_DOC_TYPE_TABLE, values["id"], values),
            Disposition.TRANSFORMED,
            target=f"catalog:{_DOC_TYPE_TABLE}:{values['id']}",
            reason="catalog type projected with evidence",
        )
    try:
        with session.begin():
            for table, order, kind in ((_CERT_TABLE, '"id"', "certificate"), (_DOC_TABLE, '"id"', "document")):
                for row in _rows(source, table, order):
                    values = dict(row)
                    ref = SourceRef.from_row(table, values["id"], values)
                    target_sevadar_id = str(context.target_id("sevamgmt_sevadar", values["sevadar_id"]))
                    try:
                        centre_id = _centre_id(session, target_sevadar_id)
                        if kind == "certificate":
                            source_type = cert_types[values["cert_name_id"]]
                            type_key = (values["cert_name_id"], centre_id)
                            cert_type = target_cert_types.get(type_key)
                            if cert_type is None:
                                cert_type = CertificateType(
                                    id=str(context.target_id("certificate_type", f"{values['cert_name_id']}:{centre_id}")),
                                    centre_id=centre_id,
                                    name=str(source_type.get("name") or "Legacy certificate")[:100],
                                    requires_id_number=bool(source_type.get("requires_id")),
                                    requires_expiry=bool(source_type.get("requires_exp_dt")),
                                    show_on_report=bool(source_type.get("add_to_seva_report")),
                                    created_by=source_type.get("created_by"),
                                    updated_by=source_type.get("updated_by"),
                                )
                                session.add(cert_type)
                                target_cert_types[type_key] = cert_type
                            target_id = str(context.target_id(table, values["id"]))
                            target = SevadarCertificate(
                                id=target_id,
                                sevadar_id=target_sevadar_id,
                                certificate_type_id=cert_type.id,
                                expiry_date=_date(values.get("expiry_date")),
                                review_status="NOT_SIGHTED",
                                created_by=values.get("created_by"),
                                updated_by=values.get("updated_by"),
                            )
                            relative = values.get("document")
                            document_type = "certificate"
                        else:
                            source_type = doc_types[values["sevadardoc_name_id"]]
                            type_key = (values["sevadardoc_name_id"], centre_id)
                            doc_type = target_doc_types.get(type_key)
                            if doc_type is None:
                                doc_type = SevadarDocumentType(
                                    id=str(context.target_id("sevadar_document_type", f"{values['sevadardoc_name_id']}:{centre_id}")),
                                    centre_id=centre_id,
                                    name=str(source_type.get("doc_name") or "Legacy document")[:100],
                                    created_by=source_type.get("created_by"),
                                    updated_by=source_type.get("updated_by"),
                                )
                                session.add(doc_type)
                                target_doc_types[type_key] = doc_type
                            target_id = str(context.target_id(table, values["id"]))
                            target = SevadarDocument(
                                id=target_id,
                                sevadar_id=target_sevadar_id,
                                document_type_id=doc_type.id,
                                document_date=_date(values.get("doc_date")),
                                created_by=values.get("created_by"),
                                updated_by=values.get("updated_by"),
                            )
                            relative = values.get("document_path")
                            document_type = "document"
                        session.flush()
                        file = _file(context, ref, values, entity_type=f"sevadar_{kind}", entity_id=target_id, document_type=document_type, relative=relative)
                        if file is not None:
                            session.add(file)
                            target.file_id = file.id
                        session.add(target)
                        _record(context, ref, Disposition.TRANSFORMED, target=target_id)
                        processed += 1
                    except (KeyError, MediaCopyError, OSError, TypeError, ValueError) as error:
                        issue = MigrationIssue(f"{kind.upper()}_MIGRATION_INVALID", ref, str(error))
                        context.add_issue(issue)
                        issue_ids.append(issue.issue_id)
                        _record(context, ref, Disposition.QUARANTINED, reason=str(error))
        status = RunStatus.BLOCKED if issue_ids else RunStatus.SUCCEEDED
        return StageResult("evidence", status, processed, tuple(issue_ids))
    except Exception as error:
        session.rollback()
        return StageResult("evidence", RunStatus.FAILED, processed, tuple(issue_ids), str(error))


run_evidence_stage = migrate_evidence
__all__ = ["migrate_evidence", "run_evidence_stage"]
